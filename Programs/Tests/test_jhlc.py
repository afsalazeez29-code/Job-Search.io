from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
import sqlite3
from copy import deepcopy
from datetime import timedelta

import pytest
from openpyxl import Workbook
from pypdf import PdfReader

from Programs.Processing.fresh_jobhunt import now, TITLE_KEYWORDS
from Programs.Review.job_review_core import save
from Programs.Lifecycle.jhlc import run, migrate, export_pending
from Programs.Lifecycle.jhlc_collection import process_source, scan
from Programs.Lifecycle.jhlc_model import identity, classify, listing, listing_fingerprint, fingerprint, order, normalized_details
from Programs.Database.jhlc_storage import Store
from Programs.Reports.jhlc_pdf import render_pdf, validate


DESCRIPTION = ('Required React, JavaScript, TypeScript, HTML and CSS.\n'
               'Build web applications and maintain frontend interfaces.\n'
               'Freshers accepted. Café résumé — accurate source text.\n')


def raw(portal='technopark', jid='123', **changes):
    item = {'job_title': 'React Developer', 'posted_date': '2026-11-19', 'date_posted': '19-11-2026',
            'closing_date': '2099-12-31', 'application_deadline': '31 Dec 2099', 'job_id': jid, 'id': jid,
            'company': {'company': 'Example'}, 'company_name': 'Example',
            'job_details_url': f'https://infopark.in/company-jobs/details/1/{jid}'}
    item.update(changes)
    return item


def detail(job):
    return {'job_description': DESCRIPTION, 'description_status': 'FULL_DESCRIPTION_RETRIEVED',
            'application_url': 'https://example.org/apply'}


def report(complete=True):
    return dict(collection_status='COMPLETE' if complete else 'PARTIAL', pages_scanned=1, errors=[], warnings=[])


def full_job(portal='technopark', jid='123'):
    j = listing(portal, raw(portal, jid)); j.update(detail(j))
    classify(j); j['detail_checked_at'] = now().isoformat()
    j['listing_fingerprint'] = listing_fingerprint(j)
    return j


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path/'test.sqlite3')
    yield s
    s.close()


def step(store, records, complete=True, fetch=detail, portal='technopark', days=0):
    stamp = (now()+timedelta(days=days)).isoformat()
    run_id = str(store.db.execute('SELECT COUNT(*) FROM collection_runs').fetchone()[0])
    store.start(run_id, stamp, 'incremental')
    return process_source(store, portal, records, report(complete), run_id, stamp, fetch)


def baseline(root):
    for portal in ('technopark', 'infopark'):
        r = raw(portal)
        j = {'source_park': portal, 'source_record_id': '123', 'company_name': 'Example',
             'original_job_title': 'React Developer', 'full_job_description': DESCRIPTION,
             'description_status': 'FULL_DESCRIPTION_RETRIEVED', 'posting_date': r['posted_date'] if portal=='technopark' else r['date_posted'],
             'application_deadline': r['closing_date'] if portal=='technopark' else r['application_deadline'],
             'official_detail_url': listing(portal, r)['official_source_url'], 'category': 'POTENTIAL MATCH',
             'original_source_record': r, 'last_verified_at': now().isoformat(), 'vacancy_status': 'OPEN_CONFIRMED'}
        save(data_path(root, portal, f'{portal}_enriched_jobs.json'), [j])
        path = data_path(root, 'matched_jobs', portal, f'{portal}_all_matched_jobs.xlsx'); path.parent.mkdir(parents=True)
        w = Workbook(); w.active.append(['source_park', 'source_record_id', 'category', 'review_status', 'match_explanation'])
        w.active.append([portal, '123', 'POTENTIAL MATCH', 'PENDING', 'Saved matching evidence'])
        w.save(path); w.close()
    save(data_path(root, 'review', 'job_review_decisions.json'), {'technopark:123': {'review_status': 'REJECTED'}})


def collector(portal, *args):
    return [raw(portal)], report()


def forbidden(*args):
    raise AssertionError('Unexpected network/detail operation')


def test_first_run_migrates_without_network_and_next_run_skips_details(tmp_path):
    baseline(tmp_path)
    paths = [p for base in [data_path(tmp_path),tmp_path/'Techno-Park',tmp_path/'Info-Park'] for p in base.rglob('*.*') if p.is_file()]
    before = {p: p.read_bytes() for p in paths}
    # Prompt 38 requires a listing scan even on category initialization; details remain cached.
    first = run(tmp_path, collector=collector, fetch=forbidden)
    assert first['status']=='COMPLETE' and first['pdf']['total_jobs']==2
    assert first['priority']=={'PRIORITY': 2}
    second = run(tmp_path, collector=collector, fetch=forbidden)
    assert second['status']=='COMPLETE' and not second['pdf']['generated']
    assert sum(p['existing_jobs'] for p in second['sources'].values())==2
    assert all(p.read_bytes()==content for p,content in before.items())
    assert len(list((data_path(tmp_path, 'reports', 'pdf')).rglob('*.pdf')))==1


def test_migration_idempotence(store, tmp_path):
    baseline(tmp_path); at=now().isoformat(); store.start('m1', at, 'initialization')
    migrate(store, tmp_path, 'm1', at)
    counts=lambda:[store.db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ['jobs','job_versions','classification_history','job_events']]
    before=counts(); assert migrate(store,tmp_path,'m1',at)[0]['already_initialized']
    assert counts()==before==[2,2,2,2]


def test_new_existing_whitespace_and_material_update(store):
    assert step(store,[raw()])['new_jobs']==1
    original=store.get('technopark:123')
    assert step(store,[raw(job_title='React   Developer',collected_at='different')],fetch=forbidden)['existing_jobs']==1
    assert step(store,[raw(job_title='Senior React Developer')])['updated_jobs']==1
    assert store.db.execute('SELECT COUNT(*) FROM job_versions').fetchone()[0]==2
    assert store.get('technopark:123')['first_seen_at']==original['first_seen_at']
    assert store.get('technopark:123')['last_seen_at']>=original['last_seen_at']


def test_ttl_description_update_and_whitespace_only_refresh(store):
    step(store,[raw()])
    unchanged=lambda j:{**detail(j),'job_description':DESCRIPTION.replace(' ', '  ')}
    assert step(store,[raw()],fetch=unchanged,days=8)['existing_jobs']==1
    changed=lambda j:{**detail(j),'job_description':DESCRIPTION+'\nRequired 5 years experience.'}
    assert step(store,[raw()],fetch=changed,days=16)['updated_jobs']==1


def test_partial_scan_does_not_inactivate_then_reappearance_is_not_repost(store):
    step(store,[raw()]); last=store.get('technopark:123')['last_seen_at']
    assert step(store,[],complete=False)['inactive_jobs']==0
    assert store.get('technopark:123')['active']==1
    assert step(store,[])['inactive_jobs']==1
    assert store.get('technopark:123')['last_seen_at']==last
    assert step(store,[raw()])['reposted_jobs']==0
    step(store,[])
    assert step(store,[raw(posted_date='2026-11-25')])['reposted_jobs']==1


def test_same_id_different_parks_and_duplicates(store):
    r=step(store,[raw(),raw()]); assert r['new_jobs']==1 and r['duplicates']==1
    assert step(store,[raw('infopark')],portal='infopark')['new_jobs']==1
    assert store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==2


def test_infopark_slug_listing_reuses_unique_legacy_numeric_identity(store):
    step(store,[raw('infopark','123')],portal='infopark')
    current=raw('infopark','react-developer',job_details_url='https://infopark.in/jobs/example/react-developer')
    result=step(store,[current],portal='infopark')
    assert result['legacy_identity_matches']==1
    assert result['new_jobs']==0 and result['updated_jobs']==1
    assert store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==1
    saved=store.get('infopark:123')
    payload=json.loads(saved['payload'])
    assert saved['active']==1 and payload['job_id']=='123'
    assert payload['observed_source_job_id']=='react-developer'


def test_infopark_slug_identity_match_skips_ambiguous_company_title(store):
    step(store,[raw('infopark','123')],portal='infopark')
    current=[
        raw('infopark','react-developer-a',job_details_url='https://infopark.in/jobs/example/react-developer-a'),
        raw('infopark','react-developer-b',job_details_url='https://infopark.in/jobs/example/react-developer-b'),
    ]
    result=step(store,current,portal='infopark')
    assert result['legacy_identity_matches']==0
    assert result['new_jobs']==2
    assert store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==3


def test_conflicting_duplicate_prevents_inactivation(store):
    step(store,[raw()])
    r=step(store,[raw(jid='200'),raw(jid='200',job_title='Different')])
    assert r['collection_status']=='PARTIAL' and r['invalid_records']
    assert store.get('technopark:123')['active']==1 and store.get('technopark:200') is None


@pytest.mark.parametrize('bad',[True,'12/34','not an id'])
def test_ambiguous_id_rejected(bad):
    with pytest.raises(ValueError):identity('technopark',bad)


def test_identity_fallback_and_precision():
    assert identity('technopark','00123')[0]=='technopark:123'
    assert identity('technopark','12345678901234567890')[1]=='12345678901234567890'
    assert identity('infopark',None,'https://infopark.in/company-jobs/details/1/9?utm_source=x#y')[0].endswith('/1/9')
    for url in ['https://infopark.in/companies-job','https://evil.example/job/2']:
        with pytest.raises(ValueError):identity('infopark',None,url)


def test_missing_optional_fields_and_invalid_identity(store):
    r=step(store,[raw(closing_date=None,posted_date=None)])
    assert r['new_jobs']==1
    r=step(store,[raw(id=None,job_details_url=None)])
    assert r['invalid_records'] and r['collection_status']=='PARTIAL'


def test_detail_failure_retains_old_description_and_retries(store):
    step(store,[raw()]); previous=store.get('technopark:123')['payload']
    r=step(store,[raw(job_title='Changed Developer')],fetch=forbidden)
    assert r['detail_status']=='PARTIAL' and r['existing_jobs']==1
    assert json.loads(store.get('technopark:123')['payload'])['job_description']==json.loads(previous)['job_description']
    assert step(store,[raw(job_title='Changed Developer')])['updated_jobs']==1


def test_failed_new_detail_recovers_positive_later(store):
    r=step(store,[raw()],fetch=forbidden)
    # A clear developer title now remains POTENTIAL with an explicit information gap.
    assert r['detail_failures'] and len(store.pending())==1
    assert step(store,[raw()])['updated_jobs']==1 and len(store.pending())==2


def test_transaction_rolls_back_partial_source(store,monkeypatch):
    original=store.record
    def fail(j,*args,**kwargs):
        if j['job_id']=='124':raise RuntimeError('interrupted source commit')
        return original(j,*args,**kwargs)
    monkeypatch.setattr(store,'record',fail)
    with pytest.raises(RuntimeError):step(store,[raw(),raw(jid='124')])
    assert store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
    assert store.db.execute('SELECT COUNT(*) FROM job_events').fetchone()[0]==0


def test_interrupted_run_status_and_database_unique_constraint(store):
    step(store,[raw()]); store.start('after-interruption',now().isoformat(),'incremental')
    assert store.db.execute("SELECT status FROM collection_runs WHERE run_id='0'").fetchone()[0]=='INTERRUPTED'
    with pytest.raises(sqlite3.IntegrityError),store.db:
        store.db.execute('INSERT INTO jobs SELECT * FROM jobs LIMIT 1')


@pytest.mark.parametrize('title,description,expected',[('React Developer',DESCRIPTION,'Strong'),
 ('Senior React Developer',DESCRIPTION+' Required 3 years experience.','Potential'),
 ('Python Developer','Develop Python applications. Required Django expertise.','Potential'),
 ('Sales Executive','Sell React and Node.js software.','Excluded'),
 ('Digital specialist',DESCRIPTION,'Strong')])
def test_classification_reuses_dictionary_profile_and_duties(title,description,expected):
    j=full_job();j.update(job_title=title,job_description=description)
    classify(j);assert j['match_category']==expected
    assert j['priority_category']=={'Strong':'PRIORITY','Potential':'PRIORITY','Related':'NON_PRIORITY','Excluded':'EXCLUDED'}[expected]
    assert len(TITLE_KEYWORDS)>=150


def test_pdf_unicode_events_full_text_order_and_validation(tmp_path):
    jobs=[]
    for index,(cat,event) in enumerate([('Related','REPOSTED'),('Potential','UPDATED'),('Strong','NEW')]):
        j=full_job(jid=str(index+1));j.update(match_category=cat,event_type=event,priority_category='NON_PRIORITY' if cat=='Related' else 'PRIORITY')
        j['job_description']=(DESCRIPTION+'\n𝖠𝖢𝖤 🛠️ ⭐ \uf0b7 \uf0a7 non‑breaking\n')*35;jobs.append(j)
    jobs.sort(key=order);meta={'run_id':'pdf-test','started_at':now().isoformat(),'run_type':'incremental'}
    path=tmp_path/'result.pdf';v=render_pdf(path,jobs,meta)
    assert v['passed'] and v['page_count']>4 and len(v['job_start_pages'])==3
    assert 'UPDATED PRIORITY' in ''.join(p.extract_text() for p in PdfReader(path).pages)
    with pytest.raises(ValueError,match='Description'):
        validate(path,[{**jobs[0],'job_description':'UNEXPORTED REQUIREMENT'},*jobs[1:]],v['job_start_pages'],meta)
    with pytest.raises(ValueError,match='Empty'):render_pdf(tmp_path/'empty.pdf',[],meta)


def test_pdf_removes_scraped_bom_from_display_without_mutating_source(tmp_path):
    job=full_job();job.update(event_type='UPDATED',job_description=DESCRIPTION+'\ufeffAdditional requirements.')
    meta={'run_id':'bom-test','started_at':now().isoformat(),'run_type':'incremental'}
    path=tmp_path/'bom.pdf';result=render_pdf(path,[job],meta)
    text=''.join(page.extract_text() or '' for page in PdfReader(path).pages)
    assert result['passed'] and '\ufeff' not in text
    assert '\ufeff' in job['job_description']


def test_pdf_failure_recovery_and_no_duplicate_export(tmp_path):
    baseline(tmp_path)
    failed=run(tmp_path,collector=collector,renderer=forbidden)
    # Category failures are isolated; source collection can succeed while the run is PARTIAL.
    assert failed['status']=='PARTIAL' and not list((data_path(tmp_path, 'reports', 'pdf')).rglob('*.pdf'))
    recovered=run(tmp_path,collector=collector)
    assert recovered['recovered_pdfs']['STRONG']['generated'] and recovered['pdf']['total_jobs']==2
    unchanged=run(tmp_path,collector=collector,fetch=forbidden)
    assert not unchanged['pdf']['generated']


def test_single_source_failure_other_source_new_export(tmp_path):
    baseline(tmp_path);run(tmp_path,collector=collector)
    def partial(portal,*args):
        if portal=='technopark':raise RuntimeError('listing unavailable')
        return [raw(portal),raw(portal,jid='200')],report()
    result=run(tmp_path,collector=partial,fetch=detail)
    assert result['status']=='PARTIAL' and result['sources']['technopark']['collection_status']=='FAILED'
    assert result['pdf']['total_jobs']==1
    assert set(result['pdfs']['STRONG']['validation']['job_start_pages'])=={'infopark:200'}


def test_published_pdf_reconciles_after_interrupted_commit(store,tmp_path):
    step(store,[raw()]);store.set_meta('initialized','0');store.db.commit()
    summary={'run_id':'0','started_at':now().isoformat(),'run_type':'initialization'}
    first=export_pending(store,tmp_path,summary)
    with store.db:
        store.db.execute("UPDATE pdf_exports SET status='PREPARED'")
        store.db.execute("UPDATE job_events SET export_state='PENDING',export_batch=NULL")
    second=export_pending(store,tmp_path,summary,renderer=forbidden)
    assert second['output_path']==first['output_path'] and not store.pending()


def test_scan_adapter_rejects_malformed_infopark_success(tmp_path,monkeypatch):
    import Programs.Lifecycle.jhlc_collection as jhlc_collection
    class Fake:
        def __init__(self,*args,**kwargs):pass
        def collect_all_pages(self,*args,**kwargs):
            return dict(records=[],complete_collection_success=True,malformed_row_count=1,records_missing_required_fields=0,
                        pages_successful=[1],pagination={'pages_expected':1},duplicate_count=0,failed_pages=[],validation_warnings=['malformed row'])
    monkeypatch.setattr(jhlc_collection,'InfoparkCollector',Fake)
    assert scan('infopark',tmp_path,'test')[1]['collection_status']=='PARTIAL'


def test_explicit_location_and_contact_normalization_is_not_source_update():
    j=full_job();j['job_description']+='\nLocation: Trivandrum\nSend your CV to careers@example.org'
    normalized=normalized_details(j)
    assert normalized['location']=='Trivandrum' and normalized['contact_information']==['careers@example.org']
    assert normalized['job_description']==j['job_description']
    assert fingerprint(j)==fingerprint(normalized)

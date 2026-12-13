import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import pytest
from openpyxl import load_workbook
from Programs.paths import data_path,portal_root
from Programs.Lifecycle.batch_runner import reserve_batch,run_batch
from Programs.Collectors.Technopark.discovery import parse_crawl,detail_listing,discover,SEARCH,CRAWL
from Programs.Collectors.Technopark.technopark_job_collector import API_ENDPOINT
from Programs.Tests.test_jhlc import raw,detail,report,collector,baseline
from Programs.Tests.test_technopark_job_collector import job,Response as ApiResponse
from Programs.Reports.batch_reports import export_dataset,export_workbook,render_batch_pdf
from Programs.Reports.jhlc_pdf import validate
from Programs.Lifecycle.jhlc_categories import export_categories,reclassify_all,prepare_initial
from Programs.Tests.test_three_category import initialize_store
from Programs.Processing.fresh_jobhunt import now


def test_batch_numbers_survive_registry_and_folder_history(tmp_path):
    at=datetime(2026,12,13,10,tzinfo=ZoneInfo('Asia/Kolkata'))
    first,paths=reserve_batch(tmp_path,at)
    assert first['name']=='Batch1-13-12-2026'
    original=(paths['technopark']/'Documents/PDF/keep.pdf');original.write_bytes(b'original')
    (tmp_path/'Info-Park/Previous-Batches/Batch7-01-12-2026').mkdir(parents=True)
    second,other=reserve_batch(tmp_path,at)
    assert second['number']==8 and second['name']==other['infopark'].name==other['technopark'].name
    assert original.read_bytes()==b'original'
    registry=json.loads((tmp_path/'_Internal/State/batches.json').read_text())
    assert registry['batches'][0]['status']=='FAILED'


def test_batches_separate_portals_and_do_not_repeat_unchanged_jobs(tmp_path):
    first=run_batch(tmp_path,collector=collector,fetch=detail,delay=0)
    assert first['status']=='COMPLETE' and first['number']==1
    for portal in ('technopark','infopark'):
        folder=portal_root(tmp_path,portal)/first['name']
        pdfs=list((folder/'Documents/PDF').glob('*.pdf'));assert len(pdfs)==1
        payload=json.loads(next((folder/'Data/JSON').glob('*_ALL.json')).read_text())
        assert {j['source_park'] for j in payload['jobs']}=={portal}
        w=load_workbook(next((folder/'Documents/Excel').glob('*_ALL.xlsx')),read_only=True)
        assert w['Jobs'].max_row==2;w.close()
    db=data_path(tmp_path,'jhlc','jhlc_state.sqlite3')
    c=sqlite3.connect(db);before=c.execute('select count(*) from category_export_items').fetchone()[0];c.close()
    second=run_batch(tmp_path,collector=collector,fetch=detail,delay=0)
    assert second['number']==2 and second['status']=='COMPLETE'
    assert not list((tmp_path/'Techno-Park'/second['name']/'Documents/PDF').glob('*.pdf'))
    c=sqlite3.connect(db);assert c.execute('select count(*) from category_export_items').fetchone()[0]==before==2;c.close()


def test_failed_source_keeps_history_and_other_portal_completes(tmp_path):
    run_batch(tmp_path,collector=collector,fetch=detail,delay=0)
    def partial(portal,*args):
        if portal=='technopark':raise RuntimeError('DNS unavailable')
        return [raw(portal,'124')],report()
    result=run_batch(tmp_path,collector=partial,fetch=detail,delay=0)
    assert result['status']=='PARTIAL'
    assert result['results']['technopark']['status']=='FAILED'
    assert result['results']['technopark']['metrics']['collected']==0
    assert result['results']['infopark']['metrics']['new']==1
    c=sqlite3.connect(data_path(tmp_path,'jhlc','jhlc_state.sqlite3'))
    assert c.execute("select active from jobs where key='technopark:123'").fetchone()[0]==1;c.close()
    folder=portal_root(tmp_path,'technopark')/result['name']
    assert (folder/'Data/JSON/Last-Known-Jobs.json').exists()
    assert not (folder/'Data/JSON/Current-Jobs.json').exists()


def test_both_sources_fail_batch_is_failed_not_complete(tmp_path):
    def failed(*args):raise RuntimeError('offline')
    result=run_batch(tmp_path,collector=failed,fetch=detail,delay=0)
    assert result['status']=='FAILED'
    assert all(p['metrics']['new']==0 for p in result['results'].values())


def test_portal_export_recovery_keeps_successful_sibling(tmp_path):
    s=initialize_store(tmp_path);reclassify_all(s,'init',now().isoformat());prepare_initial(s,'init')
    paths={p:portal_root(tmp_path,p)/'Batch1-13-12-2026' for p in ('technopark','infopark')}
    meta={'run_id':'init','started_at':now().isoformat(),'run_type':'initial'}
    def broken(path,jobs,meta):
        if meta['source_park']=='infopark':raise RuntimeError('Excel/PDF failed')
        return render_batch_pdf(path,jobs,meta)
    first=export_categories(s,tmp_path,meta,broken,validate,paths)
    assert first['technopark:STRONG']['generated'] and first['infopark:STRONG']['validation_status']=='FAILED'
    before=Path(first['technopark:STRONG']['path']).read_bytes()
    recovered=export_categories(s,tmp_path,meta,render_batch_pdf,validate,paths)
    assert recovered['infopark:STRONG']['generated']
    assert Path(first['technopark:STRONG']['path']).read_bytes()==before
    assert s.db.execute('select count(*) from category_export_items').fetchone()[0]==2;s.close()


def test_crawl_identity_duplicates_and_pagination():
    html='<a href="/job-details/00123?job=Example">React Developer</a><a href="/job-details/123">React Developer</a><a href="https://wrong.test/job-details/9">Bad</a><div class="pagination"><a href="?page=2">Next</a></div>'
    records,pages,dupes,conflicts=parse_crawl(html)
    assert [j['id'] for j in records]==['123'] and dupes==1 and not conflicts
    assert pages==[CRAWL+'?page=2']
    with pytest.raises(ValueError):parse_crawl('<h1>Access denied</h1>')
    with pytest.raises(ValueError):parse_crawl(html.replace('?page=2','https://evil.test/?page=2'))


def test_crawl_only_detail_extracts_source_labels():
    d=detail_listing('<h1>Developer</h1><a href="/company-details/7">Example Ltd</a><h2>Job Summary</h2><span>Closing Date</span><b>30,Dec 2026</b><span>Job Published</span><b>09,Dec 2026</b>',{'id':'7'})
    assert d['company']['company']=='Example Ltd' and d['closing_date']=='30,Dec 2026'


class HtmlResponse:
    def __init__(self,text):self.text=text;self.status_code=200
    def raise_for_status(self):pass


class MixedSession:
    def __init__(self,crawl_fail=False,conflict=False):self.crawl_fail=crawl_fail;self.conflict=conflict;self.calls=[]
    def close(self):pass
    def get(self,url,**kwargs):
        self.calls.append(url)
        if url==SEARCH:return HtmlResponse('<html><body>Search jobs</body></html>')
        if url.startswith(API_ENDPOINT):return ApiResponse({'current_page':1,'last_page':1,'next_page_url':None,'total':1,'per_page':20,'data':[job(1,'Developer')]})
        if url==CRAWL:
            if self.crawl_fail:raise RuntimeError('crawl unavailable')
            title='Different title' if self.conflict else 'Developer'
            return HtmlResponse(f'<a href="/job-details/1?job=x">{title}</a><a href="/job-details/2">Developer Two</a>')
        if url.endswith('/job-details/2'):return HtmlResponse('<h1>Developer Two</h1><a href="/company-details/1">Example</a><p>Closing Date</p><p>30,Dec 2099</p>')
        raise AssertionError(url)


def test_discovery_unions_api_and_crawl_without_duplicate_jobs(tmp_path):
    session=MixedSession();records,summary=discover(tmp_path,'test',0,session)
    assert {str(j['id']) for j in records}=={'1','2'}
    assert summary['collection_status']=='COMPLETE' and summary['cross_source_duplicates']==1
    assert summary['crawl_only_ids']==['2']
    assert SEARCH in session.calls and CRAWL in session.calls


@pytest.mark.parametrize('failure,conflict',[(True,False),(False,True)])
def test_incomplete_or_conflicting_discovery_is_partial(tmp_path,failure,conflict):
    records,summary=discover(tmp_path,'test',0,MixedSession(failure,conflict))
    assert records and summary['collection_status']=='PARTIAL'


def test_workbook_and_csv_treat_scraped_formulas_as_text(tmp_path):
    jobs=[{'key':'technopark:1','source_park':'technopark','job_title':'=HYPERLINK("bad")','job_description':'x'*40000}]
    paths=export_dataset(tmp_path,'test',jobs,{'status':'COMPLETE'})
    p=export_workbook(tmp_path,'test',jobs,{'status':'COMPLETE'})
    w=load_workbook(p);assert w['Jobs'].cell(2,5).data_type=='s';assert len(w['Jobs'].cell(2,20).value)==32767;w.close()
    assert len(json.loads(paths[0].read_text())['jobs'][0]['job_description'])==40000


def test_local_profile_remains_outside_source_tree():
    source_root=Path(__file__).resolve().parents[1]
    profile=source_root.parent/'Packages'/'candidate_profile.json'
    assert source_root not in profile.parents

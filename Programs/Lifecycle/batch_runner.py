"""Durable combined batch reservation, lifecycle execution, and portal summaries."""
import argparse
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from Programs.paths import ROOT,PORTAL_FOLDERS,portal_root,data_path
from Programs.Processing.fresh_jobhunt import now,date_status
from Programs.Database.jhlc_storage import process_lock
from Programs.Lifecycle.jhlc import run
from Programs.Lifecycle.jhlc_categories import export_categories
from Programs.Classification.jhlc_classifier import eligible,CATEGORIES
from Programs.Review.job_review_core import load,save
from Programs.Reports.batch_reports import render_batch_pdf,export_dataset,export_workbook


def reserve_batch(root,at=None):
    """Caller holds the batch process lock; registry plus both trees prevent number reuse."""
    at=at or now();registry_path=Path(root)/'_Internal/State/batches.json'
    registry=load(registry_path,{'batches':[]})
    maximum=max((b['number'] for b in registry['batches']),default=0)
    for portal in PORTAL_FOLDERS:
        base=portal_root(root,portal)
        for p in base.rglob('Batch*') if base.exists() else []:
            match=re.fullmatch(r'Batch(\d+)-\d{2}-\d{2}-\d{4}',p.name)
            if p.is_dir() and match:maximum=max(maximum,int(match[1]))
    for prior in registry['batches']:
        if prior['status']=='RUNNING':
            prior.update(status='FAILED',error='Previous process ended before batch completion')
            for portal in PORTAL_FOLDERS:
                folder=portal_root(root,portal)/prior['name']
                if folder.exists():
                    save(folder/'Logs/batch-summary.json',prior)
                    (folder/'Batch-Summary.md').write_text('# '+prior['name']+'\n\nStatus: FAILED. Previous execution was interrupted.\n',encoding='utf8')
    batch={'number':maximum+1,'date':at.date().isoformat(),'name':f'Batch{maximum+1}-{at:%d-%m-%Y}',
           'started_at':at.isoformat(),'status':'RUNNING'}
    registry['batches'].append(batch);save(registry_path,registry)
    paths={}
    for portal in PORTAL_FOLDERS:
        folder=portal_root(root,portal)/batch['name'];folder.mkdir(parents=True,exist_ok=False)
        for sub in ['Documents/PDF','Documents/Excel','Data/JSON','Data/CSV','Logs']:(folder/sub).mkdir(parents=True)
        save(folder/'Logs/batch-summary.json',dict(batch,portal=portal))
        (folder/'Batch-Summary.md').write_text('# '+batch['name']+'\n\nStatus: RUNNING\n',encoding='utf8')
        paths[portal]=folder
    return batch,paths


def portal_snapshot(root,portal,summary):
    db=data_path(root,'jhlc','jhlc_state.sqlite3')
    if not db.exists():return [],[]
    connection=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
    try:rows=connection.execute('SELECT payload,active FROM jobs WHERE source_park=?',(portal,)).fetchall()
    finally:connection.close()
    all_jobs=[];current=[]
    for payload,active in rows:
        j=json.loads(payload);j['listed_active']=bool(active)
        # Derived availability is labelled separately from the saved observation.
        j['availability_checked_at']=now().isoformat()
        j['vacancy_status'],_=date_status(j.get('posted_date'),j.get('application_deadline'),now().date(),closed=j.get('vacancy_status')=='CLOSED')
        all_jobs.append(j)
        if active:current.append(j)
    return all_jobs,current


def write_portal(root,portal,folder,batch,summary):
    report=summary.get('sources',{}).get(portal,{'collection_status':'FAILED','errors':summary.get('errors',[])})
    status=report['collection_status']
    if status not in ('COMPLETE','PARTIAL','FAILED'):status='PARTIAL'
    if report.get('detail_status')=='PARTIAL' and status=='COMPLETE':status='PARTIAL'
    own_pdfs={k:v for k,v in {**summary.get('recovered_pdfs',{}),**summary.get('pdfs',{})}.items() if k.startswith(portal+':')}
    if any(p.get('error') for p in own_pdfs.values()) and status=='COMPLETE':status='PARTIAL'
    all_jobs,current=portal_snapshot(root,portal,summary)
    observed=[j for j in all_jobs if j.get('last_seen_at')==summary.get('started_at')]
    label='Current' if report['collection_status']=='COMPLETE' else 'Last-Known'
    opportunities=[j for j in current if eligible(j,j['listed_active'])]
    metadata={**batch,'portal':portal,'status':status,'snapshot':label,'run_id':summary.get('run_id'),
              'note':'Saved observations are not newly collected jobs. Incremental reports use the durable export ledger.'}
    export_dataset(folder,label+'-Jobs',current,metadata)
    export_dataset(folder,'Observed-Jobs',observed,metadata)
    export_workbook(folder,label+'-Opportunities',opportunities,metadata)
    counts=Counter(j.get('category','EXCLUDED') for j in observed)
    metrics={'collected':report.get('listings_discovered',0),'unique':report.get('unique_listings',0),
        'duplicates':report.get('duplicates',0)+report.get('collector_duplicates',0),
        'new':report.get('new_jobs',0),'existing':report.get('existing_jobs',0),'updated':report.get('updated_jobs',0),
        'reposted':report.get('reposted_jobs',0),'newly_inactive':report.get('inactive_jobs',0),
        'legacy_identity_matches':report.get('legacy_identity_matches',0),
        'expired_observed':sum(j['vacancy_status']=='EXPIRED' for j in observed),
        'closed_observed':sum(j['vacancy_status']=='CLOSED' for j in observed),
        'historical_inactive':sum(not j['listed_active'] for j in all_jobs)}
    documents=[p.relative_to(folder).as_posix() for p in sorted((folder/'Documents').rglob('*')) if p.is_file()]
    result={**metadata,'completed_at':now().isoformat(),'metrics':metrics,
            'observed_categories':{c:counts[c] for c in CATEGORIES},'last_known_category_counts':dict(Counter(j.get('category','EXCLUDED') for j in current)),
            'source_coverage':report,'documents':documents,'pdf_results':own_pdfs,
            'errors':report.get('errors',[])+[p['error'] for p in own_pdfs.values() if p.get('error')],
            'warnings':report.get('warnings',[])+[str(x) for x in report.get('detail_failures',[])]}
    save(folder/'Logs/batch-summary.json',result)
    lines=['# '+PORTAL_FOLDERS[portal]+' — '+batch['name'],'',f'**Status: {status}**',
        '',f"Execution date: {batch['date']} (Asia/Kolkata). Run: {summary.get('run_id','not started')}.",
        '',f'Dataset label: **{label}**. Last-known records are not counted as newly collected vacancies.','',
        '| Metric | Count |','|---|---:|']
    lines += [f'| {k.replace("_"," ")} | {v} |' for k,v in metrics.items()]
    lines += ['', '## Categories in this execution', '', '| Category | Observed jobs |','|---|---:|']
    lines += [f'| {c} | {counts[c]} |' for c in CATEGORIES]
    lines += ['', '## Documents', '']+[f'- [{p}]({p})' for p in documents]
    if not any(p.endswith('.pdf') for p in documents):lines+=['','No new opportunity PDF was published in this batch. See coverage and export results below.']
    lines += ['', '## Coverage, failures, and warnings', '', 'Full structured coverage: [batch-summary.json](Logs/batch-summary.json).','']
    lines += ['- '+str(x) for x in result['errors']+result['warnings']] or ['- None recorded.']
    (folder/'Batch-Summary.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    return result


def run_batch(root=ROOT,recheck_days=7,delay=0.5,**run_options):
    root=Path(root).resolve()
    with process_lock(root/'_Internal/State/batch.lock'):
        batch,paths=reserve_batch(root)
        def exporter(store,project,summary,renderer,validator):
            return export_categories(store,project,summary,renderer,validator,portal_batches=paths)
        try:
            summary=run(root,recheck_days=recheck_days,delay=delay,renderer=render_batch_pdf,exporter=exporter,
                        scan_paths={p:folder/'Data/Raw' for p,folder in paths.items()},**run_options)
        except (Exception,KeyboardInterrupt) as exc:
            summary={'status':'FAILED','sources':{},'errors':[str(exc) or 'Interrupted'],'started_at':batch['started_at']}
        portals={}
        for portal,folder in paths.items():
            try:portals[portal]=write_portal(root,portal,folder,batch,summary)
            except Exception as exc:
                portals[portal]={'status':'FAILED','errors':[str(exc)]}
                save(folder/'Logs/batch-summary.json',{**batch,**portals[portal]})
                (folder/'Batch-Summary.md').write_text('# '+batch['name']+'\n\nStatus: FAILED\n\n'+str(exc)+'\n',encoding='utf8')
        statuses=[p['status'] for p in portals.values()]
        batch.update(status='FAILED' if summary.get('status')=='FAILED' or all(s=='FAILED' for s in statuses) else 'COMPLETE' if all(s=='COMPLETE' for s in statuses) else 'PARTIAL',
            completed_at=now().isoformat(),run_id=summary.get('run_id'),portals={p:r['status'] for p,r in portals.items()})
        registry_path=root/'_Internal/State/batches.json';registry=load(registry_path)
        registry['batches']=[batch if b['number']==batch['number'] else b for b in registry['batches']];save(registry_path,registry)
        save(root/'_Internal/State/latest-batch.json',batch)
        print('\n'+batch['name']+': '+batch['status'])
        for portal,folder in paths.items():print(portal+': '+portals[portal]['status']+' | '+str(folder/'Batch-Summary.md'))
        return {**batch,'results':portals}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run'])
    parser.add_argument('--recheck-days',type=int,default=7)
    parser.add_argument('--delay',type=float,default=0.5)
    args=parser.parse_args()
    if args.recheck_days<1 or args.delay<0:parser.error('recheck-days must be positive; delay must be nonnegative')
    return 0 if run_batch(recheck_days=args.recheck_days,delay=args.delay)['status']=='COMPLETE' else 2

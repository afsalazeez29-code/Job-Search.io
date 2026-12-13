"""Additive category migration, classification history and transactional report ledger."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from Programs.Processing.fresh_jobhunt import now
from Programs.Review.job_review_core import load, save
from Programs.Database.jhlc_storage import encoded
from Programs.Lifecycle.jhlc_model import normalized_details
import Programs.Classification.jhlc_classifier as classifier

NAMES = {'STRONG':'STRONG_DEVELOPMENT_JOBS','POTENTIAL':'POTENTIAL_DEVELOPMENT_JOBS','RELATED':'RELATED_IT_JOBS'}


def backup_before_upgrade(root):
    receipt=data_path(root, 'jhlc', 'three_category_backup.json')
    if receipt.exists():
        prior=load(receipt)
        if all(Path(p).is_file() and hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in prior['backup_hashes'].items()):
            return prior
        raise ValueError('Existing upgrade backup is missing or changed; refusing migration')
    folder=data_path(root, 'jhlc', 'backups', 'pre_three_category_'+now().strftime('%Y%m%d_%H%M%S%f'))
    folder.mkdir(parents=True)
    db=data_path(root, 'jhlc', 'jhlc_state.sqlite3');manifest={'created_at':now().isoformat(),'backup_folder':str(folder),'original_hashes':{},'backup_hashes':{}}
    if db.exists():
        source=sqlite3.connect(db);target=sqlite3.connect(folder/'jhlc_state.sqlite3')
        try:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Backup integrity failed')
            schema='\n'.join(r[0]+';' for r in source.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))
            (folder/'schema.sql').write_text(schema,encoding='utf8')
        finally:source.close();target.close()
    paths=set(root.glob('*.md'))|set((root/'Programs').rglob('*.py'))|set((root/'Packages').glob('*.json'))|set((root/'Packages').glob('*.txt'))
    for sub in ['technopark','infopark','matched_jobs/technopark','matched_jobs/infopark','review','reports/pdf','run_metadata']:
        paths.update((data_path(root, sub)).rglob('*.json'))
        paths.update((data_path(root, sub)).rglob('*.xlsx'))
        paths.update((data_path(root, sub)).rglob('*.pdf'))
    with ZipFile(folder/'important_files.zip','w',ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            if '__pycache__' in path.parts or not path.is_file():continue
            manifest['original_hashes'][str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
            archive.write(path,path.relative_to(root).as_posix())
    for path in folder.iterdir():
        manifest['backup_hashes'][str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
    save(receipt,manifest)
    return manifest


def ensure_schema(store):
    statements=[
    '''CREATE TABLE IF NOT EXISTS category_history (
      id INTEGER PRIMARY KEY,job_key TEXT NOT NULL REFERENCES jobs(key),version_id INTEGER NOT NULL REFERENCES job_versions(id),
      run_id TEXT NOT NULL REFERENCES collection_runs(run_id),classified_at TEXT NOT NULL,
      rule_version TEXT NOT NULL,profile_version TEXT NOT NULL,previous_category TEXT,
      category TEXT NOT NULL CHECK(category IN ('STRONG','POTENTIAL','RELATED','EXCLUDED')),
      evidence TEXT NOT NULL,payload TEXT NOT NULL,
      UNIQUE(job_key,version_id,rule_version,profile_version))''',
    '''CREATE TABLE IF NOT EXISTS category_events (
      id INTEGER PRIMARY KEY,job_key TEXT NOT NULL REFERENCES jobs(key),version_id INTEGER NOT NULL REFERENCES job_versions(id),
      assignment_id INTEGER NOT NULL REFERENCES category_history(id),run_id TEXT NOT NULL REFERENCES collection_runs(run_id),
      event_type TEXT NOT NULL,category TEXT NOT NULL CHECK(category IN ('STRONG','POTENTIAL','RELATED')),
      payload TEXT NOT NULL,state TEXT NOT NULL,batch_id TEXT,
      UNIQUE(job_key,version_id,assignment_id,event_type))''',
    '''CREATE TABLE IF NOT EXISTS category_exports (
      batch_id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES collection_runs(run_id),
      category TEXT NOT NULL CHECK(category IN ('STRONG','POTENTIAL','RELATED')),report_type TEXT NOT NULL,
      path TEXT NOT NULL UNIQUE,status TEXT NOT NULL,manifest TEXT NOT NULL,validation TEXT,exported_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS category_export_items (
      event_id INTEGER PRIMARY KEY REFERENCES category_events(id),batch_id TEXT NOT NULL REFERENCES category_exports(batch_id),
      job_key TEXT NOT NULL,version_id INTEGER NOT NULL,category TEXT NOT NULL,event_type TEXT NOT NULL,exported_at TEXT NOT NULL)''',
    'CREATE INDEX IF NOT EXISTS category_pending ON category_events(state)',
    ]
    with store.db:
        for statement in statements:store.db.execute(statement)
        store.set_meta('three_category_schema','1')


def assignment(store,job,previous,run_id,at,event='EXISTING',queue=True):
    version=store.db.execute('SELECT MAX(id) FROM job_versions WHERE job_key=?',(job['key'],)).fetchone()[0]
    existing=store.db.execute('SELECT id FROM category_history WHERE job_key=? AND version_id=? AND rule_version=? AND profile_version=?',
        (job['key'],version,job['classification_rule_version'],job['resume_profile_version'])).fetchone()
    if existing:return existing['id'],False
    old=(previous or {}).get('category') or (previous or {}).get('match_category','').upper() or None
    evidence=dict(job['classification_evidence'],previous_classification_evidence=(previous or {}).get('classification_reason') or (previous or {}).get('matching_evidence'))
    cursor=store.db.execute('''INSERT INTO category_history(job_key,version_id,run_id,classified_at,rule_version,profile_version,previous_category,category,evidence,payload)
      VALUES (?,?,?,?,?,?,?,?,?,?)''',(job['key'],version,run_id,at,job['classification_rule_version'],job['resume_profile_version'],old,job['category'],encoded(evidence),encoded(job)))
    changed=old is not None and old!=job['category']
    if queue and store.meta('category_initial_prepared'):
        # A newer assignment supersedes only unassigned events. Prepared PDF manifests are immutable.
        pending=store.db.execute("SELECT event_type FROM category_events WHERE job_key=? AND state='PENDING' ORDER BY id DESC LIMIT 1",(job['key'],)).fetchone()
        store.db.execute("UPDATE category_events SET state='SUPERSEDED' WHERE job_key=? AND state='PENDING'",(job['key'],))
        row=store.get(job['key'])
        if classifier.eligible(job,bool(row['active'])) and (event in ('NEW','UPDATED','REPOSTED') or changed or pending):
            kind='INITIAL' if pending and pending['event_type']=='INITIAL' else 'CATEGORY_CHANGED' if changed and event!='REPOSTED' else event if event!='EXISTING' else pending['event_type']
            enqueue(store,job,version,cursor.lastrowid,run_id,kind)
    return cursor.lastrowid,changed


def enqueue(store,job,version,assignment_id,run_id,event):
    job=dict(job,event_type=event)
    store.db.execute('''INSERT OR IGNORE INTO category_events(job_key,version_id,assignment_id,run_id,event_type,category,payload,state)
      VALUES (?,?,?,?,?,?,?,'PENDING')''',(job['key'],version,assignment_id,run_id,event,job['category'],encoded(job)))


def reclassify_all(store,run_id,at):
    prepared=[];audit={'evaluated':0,'reclassified':0,'already_current':0,'category_changes':0,'information_gaps':[]}
    for row in store.db.execute('SELECT * FROM jobs ORDER BY key').fetchall():
        old=json.loads(row['payload']);audit['evaluated']+=1
        if old.get('classification_rule_version')==classifier.RULE_VERSION and old.get('resume_profile_version')==classifier.PROFILE_VERSION:
            audit['already_current']+=1;continue
        j=normalized_details(classifier.classify_job(old))
        prepared.append((old,j))
        if j['information_gaps']:audit['information_gaps'].append({'key':j['key'],'category':j['category'],'gaps':j['information_gaps']})
    with store.db:
        for old,j in prepared:
            store.db.execute('UPDATE jobs SET payload=? WHERE key=?',(encoded(j),j['key']))
            _,changed=assignment(store,j,old,run_id,at,queue=True)
            audit['category_changes']+=changed;audit['reclassified']+=1
        store.set_meta('category_rule_version',classifier.RULE_VERSION)
        store.set_meta('category_profile_version',classifier.PROFILE_VERSION)
    audit['rule_version']=classifier.RULE_VERSION;audit['profile_version']=classifier.PROFILE_VERSION
    audit['counts']=dict(Counter(json.loads(r[0])['category'] for r in store.db.execute('SELECT payload FROM jobs')))
    return audit


def prepare_initial(store,run_id):
    if store.meta('category_initial_prepared'):return
    with store.db:
        for row in store.db.execute('SELECT * FROM jobs').fetchall():
            j=json.loads(row['payload'])
            if not classifier.eligible(j,bool(row['active'])):continue
            history=store.db.execute('SELECT * FROM category_history WHERE job_key=? ORDER BY id DESC LIMIT 1',(j['key'],)).fetchone()
            enqueue(store,j,history['version_id'],history['id'],run_id,'INITIAL')
        store.set_meta('category_initial_prepared',run_id)


def retire_stale_prepared(store):
    """A rule update cannot publish an obsolete unfinished snapshot. Preserve it as history."""
    stale=[]
    for row in store.db.execute("SELECT * FROM category_exports WHERE status='PREPARED'"):
        jobs=json.loads(row['manifest'])['jobs']
        if any(j.get('classification_rule_version')!=classifier.RULE_VERSION or j.get('resume_profile_version')!=classifier.PROFILE_VERSION for j in jobs):stale.append(dict(row))
    if not stale:return []
    restart_initial=not store.meta('category_initial_complete')
    with store.db:
        for row in stale:
            store.db.execute("UPDATE category_exports SET status='SUPERSEDED' WHERE batch_id=?",(row['batch_id'],))
            state='SUPERSEDED' if restart_initial else 'PENDING'
            store.db.execute('UPDATE category_events SET state=?,batch_id=NULL WHERE batch_id=? AND state=\'ASSIGNED\'',(state,row['batch_id']))
        if restart_initial:
            store.db.execute("DELETE FROM metadata WHERE key='category_initial_prepared'")
    return [r['batch_id'] for r in stale]


def export_categories(store,root,summary,renderer,validator,portal_batches=None):
    """Prepare all category manifests atomically; successful siblings survive another category failure."""
    results={};prepared=store.db.execute("SELECT * FROM category_exports WHERE status='PREPARED' ORDER BY rowid").fetchall()
    if not prepared:
        events=store.db.execute("SELECT * FROM category_events WHERE state='PENDING' ORDER BY id").fetchall()
        latest={}
        for event in events:latest[event['job_key']]=event
        initial=not store.meta('category_initial_complete')
        group={(c,p):[] for c in NAMES for p in (portal_batches if portal_batches else [None])}
        with store.db:
            for event in events:
                row=store.get(event['job_key']);current=json.loads(row['payload'])
                if event['id']!=latest[event['job_key']]['id'] or not classifier.eligible(current,bool(row['active'])) or current['category']!=event['category']:
                    store.db.execute("UPDATE category_events SET state='SUPERSEDED' WHERE id=?",(event['id'],));continue
                group[(event['category'],current['source_park'] if portal_batches else None)].append(event)
            for (category,portal),items in group.items():
                if not items:continue
                batch=summary['run_id']+'_'+(portal+'_' if portal else '')+category
                directory=data_path(root, 'reports', 'pdf', 'initial' if initial else 'incremental')
                if not initial:directory=directory/now().date().isoformat()/summary['run_id']
                elif (directory/(NAMES[category]+'_ALL.pdf')).exists() or store.db.execute('SELECT 1 FROM category_exports WHERE path=?',(str(directory/(NAMES[category]+'_ALL.pdf')),)).fetchone():directory=directory/summary['run_id']
                path=directory/(NAMES[category]+('_ALL.pdf' if initial else '_NEW.pdf'))
                if portal:
                    path=portal_batches[portal]/'Documents/PDF'/(NAMES[category]+('_ALL.pdf' if initial else '_NEW.pdf'))
                jobs=sorted([json.loads(e['payload']) for e in items],key=classifier.report_order)
                meta={k:summary[k] for k in ('run_id','started_at','run_type')}
                meta.update(category=category,report_type='INITIAL' if initial else 'INCREMENTAL',source_coverage=summary.get('sources',{}))
                if portal:
                    meta.update(source_park=portal,batch_folder=str(portal_batches[portal]))
                    meta['source_coverage']={portal:summary.get('sources',{}).get(portal,{})}
                manifest={'jobs':jobs,'event_ids':[e['id'] for e in items],'meta':meta}
                store.db.execute('INSERT INTO category_exports VALUES (?,?,?,?,?,?,?,NULL,NULL)',
                    (batch,summary['run_id'],category,meta['report_type'],str(path),'PREPARED',encoded(manifest)))
                store.db.executemany("UPDATE category_events SET state='ASSIGNED',batch_id=? WHERE id=?",[(batch,e['id']) for e in items])
        prepared=store.db.execute("SELECT * FROM category_exports WHERE status='PREPARED' ORDER BY rowid").fetchall()
    for row in prepared:
        category=row['category'];manifest=json.loads(row['manifest']);path=Path(row['path']);temp=path.with_suffix('.pending.pdf')
        result_key=(manifest['meta']['source_park']+':' if manifest['meta'].get('source_park') else '')+category
        try:
            prior=json.loads(row['validation']) if row['validation'] else None
            if path.exists() and prior:
                result=validator(path,manifest['jobs'],prior['job_start_pages'],manifest['meta'])
            else:
                result=renderer(temp,manifest['jobs'],manifest['meta'])
                result.update(validator(temp,manifest['jobs'],result['job_start_pages'],manifest['meta']))
                with store.db:store.db.execute('UPDATE category_exports SET validation=? WHERE batch_id=?',(encoded(result),row['batch_id']))
                temp.replace(path)
            at=now().isoformat()
            with store.db:
                store.db.execute("UPDATE category_exports SET status='EXPORTED',validation=?,exported_at=? WHERE batch_id=?",(encoded(result),at,row['batch_id']))
                for event_id in manifest['event_ids']:
                    e=store.db.execute('SELECT * FROM category_events WHERE id=?',(event_id,)).fetchone()
                    store.db.execute('INSERT OR IGNORE INTO category_export_items VALUES (?,?,?,?,?,?,?)',
                        (event_id,row['batch_id'],e['job_key'],e['version_id'],category,e['event_type'],at))
                    store.db.execute("UPDATE category_events SET state='EXPORTED' WHERE id=?",(event_id,))
            results[result_key]={'generated':True,'path':str(path),'total_jobs':len(manifest['jobs']),'report_type':row['report_type'],
                'page_count':result['page_count'],'validation_status':'PASSED','validation':result,
                'events':dict(Counter(j['event_type'] for j in manifest['jobs']))}
        except Exception as exc:
            results[result_key]={'generated':False,'path':str(path),'validation_status':'FAILED','error':str(exc)}
    if not store.db.execute("SELECT 1 FROM category_exports WHERE status='PREPARED' LIMIT 1").fetchone():
        with store.db:store.set_meta('category_initial_complete',summary['run_id'])
    for c in NAMES:
        for p in (portal_batches if portal_batches else [None]):
            results.setdefault((p+':' if p else '')+c,{'generated':False,'path':None,'total_jobs':0,'validation_status':'NOT_GENERATED'})
    ledger=[dict(r) for r in store.db.execute('SELECT batch_id,category,report_type,path,status,exported_at FROM category_exports ORDER BY rowid')]
    save(data_path(root, 'reports', 'pdf', 'manifests', 'pdf_export_history.json'),ledger)
    return results

"""One-command JobHunt Lifecycle: migrate once, then incrementally scan and export."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from Programs.Processing.fresh_jobhunt import now
from Programs.Review.job_review_core import ROOT, read_jobs, load, save
from Programs.Lifecycle.jhlc_model import PORTALS, from_enriched, listing, listing_fingerprint, priority, order
from Programs.Database.jhlc_storage import Store, process_lock, encoded
from Programs.Lifecycle.jhlc_collection import scan, process_source, DetailClient
from Programs.Reports.jhlc_pdf import render_pdf, validate
from Programs.Lifecycle.jhlc_categories import backup_before_upgrade, ensure_schema, reclassify_all, prepare_initial, export_categories, retire_stale_prepared, NAMES
from Programs.Classification.jhlc_classifier import eligible, CATEGORIES as FINAL_CATEGORIES


def migrate(store, root, run_id, at):
    if store.meta('initialized'):
        return {'already_initialized': True}, {}
    inputs = [data_path(root, p, f'{p}_enriched_jobs.json') for p in PORTALS]
    inputs += [data_path(root, 'matched_jobs', p, f'{p}_all_matched_jobs.xlsx') for p in PORTALS]
    if not any(p.exists() for p in inputs):
        with store.db:
            store.set_meta('initialized', run_id)
        return {'imported_records': 0, 'mode': 'EMPTY_NEW_INSTALLATION'}, {}
    if not all(p.exists() for p in inputs):
        raise ValueError('Partial legacy baseline found; restore all baseline inputs before migration')
    positives, audit = read_jobs(root)
    if audit['invalid_records'] or audit['duplicate_count']:
        raise ValueError('Baseline identity conflicts: ' + encoded(audit))
    positive_by_key = {j['key']: j for j in positives}
    imported = []; seen = set(); sources = {}; hashes = {}
    for portal in PORTALS:
        path = data_path(root, portal, f'{portal}_enriched_jobs.json')
        records = load(path)
        hashes[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        workbook = data_path(root, 'matched_jobs', portal, f'{portal}_all_matched_jobs.xlsx')
        hashes[str(workbook)] = hashlib.sha256(workbook.read_bytes()).hexdigest()
        for record in records:
            j = from_enriched(record)
            if j['source_park'] != portal or j['key'] in seen:
                raise ValueError('Conflicting baseline identity: ' + j['key'])
            seen.add(j['key'])
            if j['key'] in positive_by_key:
                # Matching workbook category/evidence wins; source description remains unabridged.
                j.update(positive_by_key[j['key']]); priority(j)
            try:
                j['listing_fingerprint'] = listing_fingerprint(listing(portal, record['original_source_record']))
            except (ValueError, KeyError):
                j['listing_fingerprint'] = listing_fingerprint(j)
            imported.append(j)
        sources[portal] = dict(collection_status='MIGRATED', pages_scanned=0, listings_discovered=len(records),
                               migrated_jobs=len(records), new_jobs=len(records), existing_jobs=0,
                               updated_jobs=0, reposted_jobs=0, inactive_jobs=0, errors=[])
    missing = set(positive_by_key)-seen
    if missing:
        raise ValueError('Positive matches missing from baseline: ' + repr(missing))
    combined = data_path(root, 'run_metadata', 'combined_summary.json')
    audit.update(combined_audit=load(combined, {}), source_sha256=hashes, imported_records=len(imported),
                 positive_counts=dict(Counter(j['match_category'] for j in positives)),
                 identity_conflicts=[], unresolved_records=[])
    with store.db:
        for j in imported:
            store.record(j, run_id, at, migration=True)
        store.set_meta('initialized', run_id)
        store.set_meta('migration_audit', encoded(audit))
    return audit, sources


def export_pending(store, root, summary, renderer=render_pdf):
    existing = store.db.execute("SELECT * FROM pdf_exports WHERE status='PREPARED' ORDER BY rowid LIMIT 1").fetchone()
    if existing:
        batch = dict(existing); manifest = json.loads(batch['manifest'])
    else:
        events = store.pending()
        if not events:
            if not store.meta('initial_pdf_exported'):
                with store.db:
                    store.set_meta('initial_pdf_exported', 'NO_INITIAL_POSITIVES')
            return dict(generated=False, output_path=None, total_jobs=0, page_count=0, validation_status='NOT_GENERATED')
        # Coalesce pending versions of the same identity; retain all contributing event IDs in the batch audit.
        latest = {}
        for event in events:
            j = json.loads(event['payload']); j['event_type'] = event['event_type']; latest[j['key']] = j
        jobs = sorted(latest.values(), key=order)
        initial = not store.meta('initial_pdf_exported')
        name = 'initial_job_opportunities.pdf' if initial else 'new_developer_jobs_' + summary['run_id'] + '.pdf'
        path = data_path(root, 'reports', 'pdf', name)
        meta = {k: summary[k] for k in ('run_id', 'started_at', 'run_type')}
        manifest = dict(jobs=jobs, event_ids=[e['id'] for e in events], meta=meta, initial=initial)
        batch = dict(batch_id=summary['run_id'], run_id=summary['run_id'], path=str(path), validation=None)
        with store.db:
            store.db.execute('INSERT INTO pdf_exports VALUES (?,?,?,?,?,NULL)',
                             (batch['batch_id'], batch['run_id'], batch['path'], 'PREPARED', encoded(manifest)))
    path = Path(batch['path']); temp = path.with_suffix('.pending.pdf')
    previous_validation = json.loads(batch['validation']) if batch.get('validation') else None
    if path.exists() and previous_validation:
        result = validate(path, manifest['jobs'], previous_validation['job_start_pages'], manifest['meta'])
    else:
        result = renderer(temp, manifest['jobs'], manifest['meta'])
        # A renderer returning a success flag is insufficient; independently reopen the real artifact.
        result.update(validate(temp, manifest['jobs'], result['job_start_pages'], manifest['meta']))
        with store.db:
            store.db.execute('UPDATE pdf_exports SET validation=? WHERE batch_id=?', (encoded(result), batch['batch_id']))
        temp.replace(path)
    with store.db:
        store.db.execute("UPDATE pdf_exports SET status='EXPORTED',validation=? WHERE batch_id=?", (encoded(result), batch['batch_id']))
        store.db.executemany("UPDATE job_events SET export_state='EXPORTED',export_batch=? WHERE id=?",
                             [(batch['batch_id'], event_id) for event_id in manifest['event_ids']])
        if manifest['initial']:
            store.set_meta('initial_pdf_exported', batch['batch_id'])
    return dict(generated=True, output_path=str(path), total_jobs=len(manifest['jobs']), page_count=result['page_count'],
                priority_counts=dict(Counter(j['priority_category'] for j in manifest['jobs'])),
                category_counts=dict(Counter(j['match_category'] for j in manifest['jobs'])),
                event_counts=dict(Counter(j['event_type'] for j in manifest['jobs'])),
                validation_status='PASSED', validation=result,
                exported_jobs=[dict(key=j['key'], event_type=j['event_type'], match_category=j['match_category']) for j in manifest['jobs']])


def run(root=ROOT, collector=scan, fetch=None, renderer=render_pdf, recheck_days=7, delay=0.5, exporter=export_categories, scan_paths=None):
    root = Path(root).resolve(); at = now().isoformat(); run_id = now().strftime('%Y-%m-%d_%H%M%S%f')
    folder = data_path(root, 'jhlc'); logs = data_path(root, 'reports', 'logs')
    summary = dict(run_id=run_id, started_at=at, run_type='incremental', sources={}, classification={}, priority={},
                   errors=[], warnings=[], pdf=dict(generated=False, output_path=None, total_jobs=0, page_count=0,
                                                   validation_status='NOT_GENERATED'), pdfs={}, status='RUNNING')
    client = None; store = None
    try:
        with process_lock(folder / 'run.lock'):
            summary['backup']=backup_before_upgrade(root)
            store = Store(folder / 'jhlc_state.sqlite3')
            ensure_schema(store)
            summary['superseded_prepared_reports']=retire_stale_prepared(store)
            initial=not store.meta('category_initial_prepared')
            summary['run_type']='category_initialization' if initial else 'incremental'
            store.start(run_id, at, summary['run_type'])
            if not store.meta('initialized'):
                baseline_id=run_id+'_baseline'
                with store.db:
                    store.db.execute('INSERT INTO collection_runs VALUES (?,?,NULL,?,?,NULL)',(baseline_id,at,'baseline_import','RUNNING'))
                audit, baseline_sources = migrate(store, root, baseline_id, at)
                store.finish(dict(run_id=baseline_id,started_at=at,completed_at=now().isoformat(),run_type='baseline_import',status='COMPLETE',sources=baseline_sources,migration=audit))
                summary['baseline_migration'] = audit
                save(folder / 'migration_audit.json', audit)
            # Finish immutable prepared reports before current observations can change their categories.
            if store.db.execute("SELECT 1 FROM category_exports WHERE status='PREPARED' LIMIT 1").fetchone():
                summary['recovered_pdfs']=exporter(store,root,summary,renderer,validate)
            summary['migration']=reclassify_all(store,run_id,at)
            save(folder/'classification_audits'/f'{run_id}.json',summary['migration'])
            if fetch is None:
                client = DetailClient(delay); fetch = client
            for portal in PORTALS:
                print(f'{portal}: scanning official listings...', flush=True)
                try:
                    stage = scan_paths[portal] if scan_paths else folder / 'scans' / run_id
                    records, report = collector(portal, stage, run_id, delay)
                    save(stage / f'{portal}_listings.json', records)
                    report = process_source(store, portal, records, report, run_id, at, fetch, recheck_days)
                    summary['sources'][portal] = report
                    summary['errors'].extend(f'{portal}: {e}' for e in report.get('errors', []))
                    summary['warnings'].extend(f'{portal}: {e}' for e in report.get('warnings', []))
                    for failure in report.get('detail_failures',[]):
                        summary['warnings'].append(f'{portal}: detail {failure["key"]}: {failure["error"]}')
                except Exception as exc:
                    summary['sources'][portal] = dict(collection_status='FAILED', errors=[str(exc)])
                    summary['errors'].append(portal + ': ' + str(exc))
            rows=store.db.execute('SELECT * FROM jobs').fetchall()
            jobs = [json.loads(row['payload']) for row in rows]
            counts=Counter(j['category'] for j in jobs)
            summary['classification'] = {c:counts[c] for c in FINAL_CATEGORIES}
            counts=Counter(j['category'] for j,row in zip(jobs,rows) if eligible(j,bool(row['active'])))
            summary['eligible_classification']={c:counts[c] for c in NAMES}
            summary['priority'] = dict(Counter(j['priority_category'] for j in jobs))
            summary['classification_scope'] = 'All persisted jobs, including historical and inactive records'
            summary['stored_jobs'] = len(jobs)
            summary['active_listed_jobs'] = store.db.execute('SELECT COUNT(*) FROM jobs WHERE active=1').fetchone()[0]
            summary['category_changes']=store.db.execute('SELECT COUNT(*) FROM category_history WHERE run_id=? AND previous_category IS NOT NULL AND previous_category!=category',(run_id,)).fetchone()[0]
            summary['classification_gaps']=[{'key':j['key'],'category':j['category'],'gaps':j['information_gaps']} for j in jobs if j.get('information_gaps')]
            prepare_initial(store,run_id)
            summary['pdfs'] = exporter(store, root, summary, renderer,validate)
            for category,result in summary['pdfs'].items():
                if result.get('error'):summary['errors'].append(category+' PDF: '+result['error'])
            all_reports=list(summary.get('recovered_pdfs',{}).values())+list(summary['pdfs'].values())
            successful=[r for r in all_reports if r.get('generated')]
            summary['pdf']={'generated':bool(successful),'output_path':None,'output_paths':[r['path'] for r in successful],
                'total_jobs':sum(r['total_jobs'] for r in successful),'page_count':sum(r['page_count'] for r in successful),
                'validation_status':'FAILED' if any(r.get('validation_status')=='FAILED' for r in all_reports) else 'PASSED' if successful else 'NOT_GENERATED'}
            incomplete = any(r['collection_status'] not in ('COMPLETE', 'MIGRATED') or r.get('detail_status') == 'PARTIAL'
                             for r in summary['sources'].values())
            summary['status'] = 'PARTIAL' if incomplete or summary['errors'] or summary['pdf']['validation_status']=='FAILED' else 'COMPLETE'
            summary['completed_at'] = now().isoformat()
            store.finish(summary)
    except (Exception, KeyboardInterrupt) as exc:
        summary['status'] = 'FAILED'; summary['errors'].append(str(exc) or 'Interrupted')
        summary['pdf']['validation_status'] = 'FAILED'
        summary['completed_at'] = now().isoformat()
        if store:
            store.finish(summary)
    finally:
        if client:
            client.close()
        if store:
            store.close()
        summary.setdefault('completed_at', now().isoformat())
        save(logs / 'run_history' / f'{run_id}.json', summary)
        save(logs / 'jhlc_run_summary.json', summary)
    print_summary(summary)
    return summary


def print_summary(summary):
    print('\nJOBHUNT LIFECYCLE | ' + summary['run_id'])
    print('Run: ' + summary['run_type'] + ' | ' + summary['status'])
    for portal, report in summary['sources'].items():
        print(f'{portal}: {report["collection_status"]}; pages {report.get("pages_scanned", 0)}; ' +
              ', '.join(f'{name} {report.get(name+"_jobs", 0)}' for name in ('new', 'existing', 'updated', 'reposted', 'inactive')))
    print('All-history classification: ' + encoded(summary['classification']))
    print('Currently eligible: '+encoded(summary.get('eligible_classification',{})))
    print('Category changes: '+str(summary.get('category_changes',0)))
    for group in ('recovered_pdfs','pdfs'):
        for category,pdf in summary.get(group,{}).items():
            if pdf.get('generated'):print(f'{category} PDF: {pdf["total_jobs"]} jobs; {pdf["page_count"]} pages; PASSED\n{pdf["path"]}')
            else:print(f'{category} PDF: {pdf["validation_status"]}'+(' - '+pdf['error'] if pdf.get('error') else ' - no reportable changes'))
    for warning in summary['warnings']:print('WARNING: '+warning)
    for error in summary['errors']:
        print('ERROR: ' + error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['run'])
    parser.add_argument('--recheck-days', type=int, default=7, help='Bounded detail refresh interval (default 7 days)')
    parser.add_argument('--delay', type=float, default=0.5, help='Minimum request delay in seconds')
    args = parser.parse_args()
    if args.recheck_days < 1 or args.delay < 0:
        parser.error('recheck-days must be positive and delay nonnegative')
    result = run(recheck_days=args.recheck_days, delay=args.delay)
    return 0 if result['status'] == 'COMPLETE' else 2


if __name__ == '__main__':
    sys.exit(main())

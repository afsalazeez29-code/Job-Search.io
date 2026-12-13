"""Adapters around the existing official-source collectors; isolated staging outputs."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
import re
import time
import unicodedata
from datetime import datetime, timedelta

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from Programs.Processing.fresh_jobhunt import extract_detail, date_status
from Programs.Collectors.Infopark.infopark_job_collector import InfoparkCollector
from Programs.Collectors.Technopark.technopark_job_collector import TechnoparkCollector, deduplicate_records, compute_status
from Programs.Lifecycle.jhlc_model import listing, listing_fingerprint, classify, cleaned
from Programs.Classification.jhlc_classifier import RULE_VERSION, PROFILE_VERSION


def scan(portal, stage, run_id, delay=0.5):
    if portal == 'technopark':
        from Programs.Collectors.Technopark.discovery import discover
        return discover(stage / portal, run_id, delay)
    class AuditedInfoparkCollector(InfoparkCollector):
        def deduplicate(self, records):
            self.observed_records = list(records)
            return super().deduplicate(self.observed_records)
    client = AuditedInfoparkCollector(stage, delay=delay, output_dir=stage/'infopark')
    from Programs.Collectors.public_http import PublicSession
    client.session = PublicSession(delay)
    try:
        report = client.collect_all_pages(run_id, include_details=False)
    finally:
        client.session.close()
    records = report.pop('records')
    records = getattr(client, 'observed_records', records)
    valid = not report['malformed_row_count'] and not report['records_missing_required_fields']
    return records, dict(collection_status='COMPLETE' if report['complete_collection_success'] and valid else 'PARTIAL' if records or report['pages_successful'] else 'FAILED',
        pages_scanned=len(report['pages_successful']), pagination=report['pagination'],
        collector_duplicates=report['duplicate_count'], errors=report['failed_pages'],
        warnings=report['validation_warnings'], collector_report=report)


class DetailClient:
    def __init__(self, delay=0.5):
        self.delay = delay
        from Programs.Collectors.public_http import PublicSession
        self.session = PublicSession(delay)
        self.session.headers['User-Agent'] = 'JobHunt/3.0 public vacancy review'
        self.session.mount('https://', HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504], respect_retry_after_header=True)))

    def __call__(self, job):
        time.sleep(self.delay)
        response = self.session.get(job['official_source_url'], timeout=(10, 30))
        response.raise_for_status()
        detail = extract_detail(response.text, job['source_park'])
        if not detail['full_job_description']:
            raise ValueError('No vacancy description extracted (unavailable page, access restriction or changed markup)')
        return dict(job_description=detail['full_job_description'], description_status=detail['description_status'],
                    application_url=detail['official_application_url'])

    def close(self):
        self.session.close()


def process_source(store, portal, records, report, run_id, at, fetch, recheck_days=7):
    """Prepare network work before one atomic source transaction. Incomplete scans never infer absence."""
    report.update(listings_discovered=len(records), duplicates=0, invalid_records=[], detail_fetches=0,
                  detail_failures=[], detail_skipped=0, new_jobs=0, existing_jobs=0, updated_jobs=0,
                  reposted_jobs=0, inactive_jobs=0)
    unique = {}; conflicts = set()
    for raw in records:
        try:
            j = listing(portal, raw)
            if not j['job_title'] or not j['company_name']:
                raise ValueError('Missing job title or company')
            if j['key'] in unique:
                report['duplicates'] += 1
                if listing_fingerprint(j) != listing_fingerprint(unique[j['key']]):
                    conflicts.add(j['key'])
            unique[j['key']] = j
        except (ValueError, TypeError) as exc:
            report['invalid_records'].append({'error': str(exc), 'original_record': raw})
    for key in conflicts:
        report['invalid_records'].append({'error': 'Conflicting duplicate listing', 'key': key})
        unique.pop(key)
    report['legacy_identity_matches'] = 0
    if portal == 'infopark' and unique:
        # Infopark replaced numeric detail IDs with slug URLs. Reuse a historic ID only
        # when the company/title pair identifies exactly one old numeric record and
        # exactly one current slug record. Ambiguous pairs keep their source identity.
        normalize = lambda value: re.sub(r'[^a-z0-9]+', ' ',
            unicodedata.normalize('NFKC', str(value or '')).casefold()).strip()
        old_by_pair = {}
        for row in store.db.execute("SELECT key,job_id,payload FROM jobs WHERE source_park='infopark'"):
            if not str(row['job_id'] or '').isdigit():
                continue
            prior = json.loads(row['payload'])
            pair = (normalize(prior.get('company_name')), normalize(prior.get('job_title')))
            if all(pair):
                old_by_pair.setdefault(pair, []).append((row['key'], row['job_id']))
        current_by_pair = {}
        for key, job in unique.items():
            if str(job.get('job_id') or '').isdigit():
                continue
            pair = (normalize(job.get('company_name')), normalize(job.get('job_title')))
            if all(pair):
                current_by_pair.setdefault(pair, []).append(key)
        replacements = {}
        for pair, current_keys in current_by_pair.items():
            legacy = old_by_pair.get(pair, [])
            if len(current_keys) == 1 and len(legacy) == 1:
                replacements[current_keys[0]] = legacy[0]
        for current_key, (legacy_key, legacy_id) in replacements.items():
            job = unique.pop(current_key)
            job['observed_source_key'] = current_key
            job['observed_source_job_id'] = job.get('job_id')
            job['key'] = legacy_key
            job['job_id'] = legacy_id
            job['identity_method'] = 'LEGACY_COMPANY_TITLE_MATCH'
            unique[legacy_key] = job
        report['legacy_identity_matches'] = len(replacements)
    if report['invalid_records']:
        report['collection_status'] = 'PARTIAL'
    report['unique_listings'] = len(unique)
    prepared = []
    for index, (key, listing_job) in enumerate(unique.items(), 1):
        old = store.get(key)
        prior = json.loads(old['payload']) if old else {}
        j = dict(prior)
        j.update(listing_job)
        # A listing often omits a location which is known from the saved description.
        if not j.get('location'):
            j['location'] = prior.get('location')
        lf = listing_fingerprint(listing_job)
        changed = not old or old['listing_fingerprint'] != lf
        try:
            checked = datetime.fromisoformat(old['detail_checked_at']) if old and old['detail_checked_at'] else None
            due = checked is None or datetime.fromisoformat(at) - checked >= timedelta(days=recheck_days)
        except (ValueError, TypeError):
            due = True
        missing = prior.get('description_status') != 'FULL_DESCRIPTION_RETRIEVED'
        should_fetch = changed or due or missing or prior.get('detail_retry_needed') or not old['active']
        detail_ok = False
        if should_fetch:
            report['detail_fetches'] += 1
            try:
                j.update(fetch(j)); j['detail_checked_at'] = at; detail_ok = True
            except Exception as exc:
                report['detail_failures'].append({'key': key, 'url': j['official_source_url'], 'error': str(exc)})
                # Keep proven description/classification if its replacement could not be fetched.
                j['description_status'] = prior.get('description_status') or 'FETCH_FAILED'
                j['detail_retry_needed'] = True
        else:
            report['detail_skipped'] += 1
        previous_state = prior.get('vacancy_status')
        current_state, _ = date_status(j.get('posted_date'), j.get('application_deadline'), datetime.fromisoformat(at).date(),
                                      closed=previous_state == 'CLOSED')
        expired = current_state == 'EXPIRED' and previous_state != 'EXPIRED'
        content_changed = any(cleaned(j.get(k)) != cleaned(prior.get(k)) for k in
                              ('job_description', 'application_url', 'description_status'))
        rules_changed = prior.get('classification_rule_version') != RULE_VERSION or prior.get('resume_profile_version') != PROFILE_VERSION
        if not old or changed or content_changed or expired or rules_changed:
            if detail_ok or not old or expired or (rules_changed and not changed):
                classify(j, datetime.fromisoformat(at).date())
            else:
                # No export with stale requirements for a changed listing; retry next run.
                j = dict(prior)
                j['original_listing'] = listing_job['original_listing']
                j['detail_retry_needed'] = True
                j['last_observation'] = listing_job
        if detail_ok:
            j['detail_retry_needed'] = False
        j['listing_fingerprint'] = lf if detail_ok or not changed else old['listing_fingerprint'] if old else lf
        j['collection_status'] = report['collection_status']
        prepared.append(j)
        if index % 100 == 0:
            print(f'{portal}: prepared {index}/{len(unique)}; details fetched {report["detail_fetches"]}', flush=True)
    with store.db:
        for j in prepared:
            event = store.record(j, run_id, at)
            report[{'NEW': 'new_jobs', 'EXISTING': 'existing_jobs', 'UPDATED': 'updated_jobs', 'REPOSTED': 'reposted_jobs'}[event]] += 1
        if report['collection_status'] == 'COMPLETE':
            report['inactive_jobs'] = store.inactivate(portal, set(unique), run_id, at)
    if report['detail_failures']:
        report['detail_status'] = 'PARTIAL'
    else:
        report['detail_status'] = 'COMPLETE'
    return report

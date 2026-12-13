"""Lifecycle normalization, identities and material comparison; existing matcher stays authoritative."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import hashlib
import json
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from Programs.Processing.fresh_jobhunt import assess, date_status, now, parse_date
from Programs.Review.job_review_core import CATEGORIES

PORTALS = ('technopark', 'infopark')
PRIORITY = {'Strong': 'PRIORITY', 'Potential': 'PRIORITY', 'Related': 'NON_PRIORITY'}
MAPPING = {
    'company_name': 'company_name', 'job_title': 'original_job_title', 'location': 'job_location',
    'job_description': 'full_job_description', 'posted_date': 'posting_date', 'updated_date': 'last_modified_date',
    'application_deadline': 'application_deadline', 'experience_requirement': 'experience_requirements',
    'education_requirement': 'educational_requirements', 'required_skills': 'required_skills',
    'responsibilities': 'responsibilities', 'application_url': 'official_application_url',
    'official_source_url': 'official_detail_url', 'vacancy_status': 'vacancy_status',
    'contact_information': 'contact_information', 'eligibility': 'eligibility',
    'description_status': 'description_status', 'preferred_skills': 'preferred_skills',
    'employment_type': 'employment_type',
}


def canonical_url(url):
    p = urlsplit(str(url or '').strip())
    if p.scheme not in ('https', 'http') or not p.hostname:
        raise ValueError('No reliable ID or absolute detail URL')
    query = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith('utm_')]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), urlencode(sorted(query)), ''))


def identity(portal, job_id, url=None):
    portal = str(portal).lower().strip()
    if portal not in PORTALS:
        raise ValueError('Unknown source park')
    s = str(job_id or '').strip()
    if isinstance(job_id, bool):
        raise ValueError('Boolean job ID')
    if re.fullmatch(r'\d+(?:\.0+)?', s):
        s = str(int(s.split('.')[0]))
    if s and s != '0':
        if not re.fullmatch(r'[A-Za-z0-9_-]+', s):
            raise ValueError('Ambiguous job ID: ' + s)
        return portal + ':' + s, s, 'SOURCE_ID'
    u = canonical_url(url)
    host = urlsplit(u).hostname
    if host not in {portal + '.in', 'www.' + portal + '.in'} or urlsplit(u).path in ('', '/job-search', '/companies-job'):
        raise ValueError('Fallback URL is not an official detail page')
    return portal + ':url:' + u, None, 'CANONICAL_URL'


def cleaned(value):
    if isinstance(value, str):
        return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value)).strip()
    if isinstance(value, dict):
        return {k: cleaned(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [cleaned(v) for v in value]
    return value


def digest(value):
    return hashlib.sha256(json.dumps(cleaned(value), ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()


def listing(portal, raw):
    jid = raw.get('id') if portal == 'technopark' else raw.get('job_id')
    url = raw.get('job_details_url') or raw.get('official_detail_url')
    if portal == 'technopark' and jid:
        url = f'https://technopark.in/job-details/{jid}'
    key, jid, method = identity(portal, jid, url)
    company = raw.get('company') or {}
    return dict(key=key, source_park=portal, job_id=jid, identity_method=method,
                job_title=raw.get('job_title') or '',
                company_name=company.get('company') if isinstance(company, dict) and portal == 'technopark' else raw.get('company_name'),
                posted_date=raw.get('posted_date') if portal == 'technopark' else raw.get('date_posted'),
                updated_date=raw.get('updated_at'),
                application_deadline=raw.get('closing_date') if portal == 'technopark' else raw.get('application_deadline'),
                location=raw.get('job_location') or raw.get('location'),
                official_source_url=url, job_url=url,
                source_status=raw.get('status'), original_listing=raw)


def listing_fingerprint(job):
    return digest({k: job.get(k) for k in ('company_name', 'job_title', 'posted_date', 'updated_date',
                  'application_deadline', 'location', 'official_source_url', 'source_status')})


def fingerprint(job):
    job = normalized_details(job)
    content = {k: job.get(k) for k in MAPPING if k not in ('description_status', 'eligibility')}
    for k in ('posted_date', 'application_deadline'):
        parsed = parse_date(content.get(k))
        if parsed:
            content[k] = parsed.isoformat()
    # Merely ageing past the recency window is not a material vacancy change.
    if content.get('vacancy_status') in ('OPEN_CONFIRMED', 'ACTIVE_OLDER_POSTING'):
        content['vacancy_status'] = 'OPEN'
    return digest(content)


def priority(job):
    job['priority_category'] = PRIORITY.get(job.get('match_category'), 'EXCLUDED')
    return job


def normalized_details(job):
    """Populate explicit source labels only; keep original text and missing values intact."""
    job = dict(job)
    description = job.get('job_description') or ''
    if not job.get('employment_type'):
        employment = re.search(r'(?im)^(?:employment|job) type\s*:\s*([^\n]+)', description)
        if employment:
            job['employment_type'] = employment[1].strip()
    if not job.get('location'):
        match = re.search(r'(?im)^(?:job |work )?location\s*:\s*([^\n]+)', description)
        if match:
            job['location'] = match[1].strip()
    if not job.get('contact_information'):
        job['contact_information'] = sorted(set(re.findall(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', description))) or None
    return job


def from_enriched(record):
    j = {a: record.get(b) for a, b in MAPPING.items()}
    key, jid, method = identity(record['source_park'], record.get('source_record_id'), j['official_source_url'])
    j.update(key=key, job_id=jid, identity_method=method, source_park=record['source_park'],
             job_url=j['official_source_url'], original_source_record=record,
             original_listing=record.get('original_source_record', {}),
             match_category=CATEGORIES.get(record.get('category'), 'Excluded'),
             match_score=record.get('match_score'), matching_evidence=record.get('match_explanation'),
             first_seen_at=record.get('first_collected_at'), last_seen_at=record.get('last_verified_at'),
             detail_checked_at=record.get('last_verified_at'), collection_status='MIGRATED')
    return normalized_details(priority(j))


def classify(job, reference=None):
    """All lifecycle classification goes through the versioned central service."""
    from Programs.Classification.jhlc_classifier import classify_job
    job.update(classify_job(job, reference))
    job.update(normalized_details(job))
    return priority(job)


def order(job):
    return ({'Strong': 0, 'Potential': 1, 'Related': 2}.get(job['match_category'], 3),
            {'NEW': 0, 'UPDATED': 1, 'REPOSTED': 2}.get(job.get('event_type'), 0), job['key'])

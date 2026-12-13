"""Transactional lifecycle store and durable PDF outbox."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
import sqlite3
from contextlib import contextmanager
from copy import deepcopy

from Programs.Processing.fresh_jobhunt import parse_date
from Programs.Lifecycle.jhlc_model import fingerprint, listing_fingerprint, priority, normalized_details


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS collection_runs (
          run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, completed_at TEXT,
          run_type TEXT NOT NULL, status TEXT NOT NULL, summary TEXT);
        CREATE TABLE IF NOT EXISTS jobs (
          key TEXT PRIMARY KEY, source_park TEXT NOT NULL, job_id TEXT, payload TEXT NOT NULL,
          content_fingerprint TEXT NOT NULL, listing_fingerprint TEXT NOT NULL,
          first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, detail_checked_at TEXT,
          active INTEGER NOT NULL CHECK(active IN (0,1)), UNIQUE(source_park, job_id));
        CREATE TABLE IF NOT EXISTS job_versions (
          id INTEGER PRIMARY KEY, job_key TEXT NOT NULL REFERENCES jobs(key),
          run_id TEXT NOT NULL REFERENCES collection_runs(run_id), created_at TEXT NOT NULL,
          content_fingerprint TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS classification_history (
          id INTEGER PRIMARY KEY, job_key TEXT NOT NULL REFERENCES jobs(key),
          run_id TEXT NOT NULL REFERENCES collection_runs(run_id), created_at TEXT NOT NULL,
          match_category TEXT NOT NULL, priority_category TEXT NOT NULL, evidence TEXT);
        CREATE TABLE IF NOT EXISTS job_events (
          id INTEGER PRIMARY KEY, job_key TEXT NOT NULL REFERENCES jobs(key),
          run_id TEXT NOT NULL REFERENCES collection_runs(run_id), created_at TEXT NOT NULL,
          event_type TEXT NOT NULL CHECK(event_type IN ('NEW','EXISTING','UPDATED','REPOSTED','INACTIVE')),
          payload TEXT NOT NULL, export_state TEXT NOT NULL, export_batch TEXT,
          UNIQUE(run_id,job_key));
        CREATE TABLE IF NOT EXISTS pdf_exports (
          batch_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES collection_runs(run_id),
          path TEXT NOT NULL UNIQUE, status TEXT NOT NULL, manifest TEXT NOT NULL, validation TEXT);
        CREATE INDEX IF NOT EXISTS pending_events ON job_events(export_state);
        ''')

    def close(self):
        self.db.close()

    def meta(self, key):
        row = self.db.execute('SELECT value FROM metadata WHERE key=?', (key,)).fetchone()
        return row['value'] if row else None

    def set_meta(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (key, value))

    def start(self, run_id, at, kind):
        with self.db:
            # OS process lock ensures RUNNING belongs to a previously interrupted process.
            self.db.execute("UPDATE collection_runs SET status='INTERRUPTED',completed_at=? WHERE status='RUNNING'", (at,))
            self.db.execute('INSERT INTO collection_runs VALUES (?,?,NULL,?,?,NULL)', (run_id, at, kind, 'RUNNING'))

    def finish(self, summary):
        with self.db:
            self.db.execute('UPDATE collection_runs SET completed_at=?,status=?,summary=? WHERE run_id=?',
                            (summary['completed_at'], summary['status'], encoded(summary), summary['run_id']))

    def get(self, key):
        row = self.db.execute('SELECT * FROM jobs WHERE key=?', (key,)).fetchone()
        return dict(row) if row else None

    def record(self, job, run_id, at, event=None, migration=False):
        """Caller owns transaction. Store snapshots only for actual material changes."""
        job = normalized_details(priority(deepcopy(job)))
        old = self.get(job['key'])
        previous = json.loads(old['payload']) if old else None
        fp = fingerprint(job)
        if event is None:
            event = 'NEW' if not old else 'UPDATED' if fp != fingerprint(previous) else 'EXISTING'
            if old and (not old['active'] or previous.get('vacancy_status') in ('EXPIRED', 'CLOSED')):
                # Reappearance alone is insufficient: require a newly advanced date and open status.
                advanced = any(parse_date(job.get(k)) and (not parse_date(previous.get(k)) or
                               parse_date(job[k]) > parse_date(previous[k])) for k in ('posted_date', 'application_deadline'))
                if advanced and job.get('vacancy_status') not in ('EXPIRED', 'CLOSED', 'STATUS_NEEDS_VERIFICATION'):
                    event = 'REPOSTED'
        first = old['first_seen_at'] if old else job.get('first_seen_at') or at
        last = job.get('last_seen_at') or at if migration else at
        job.update(first_seen_at=first, last_seen_at=last, content_fingerprint=fp)
        active = 0 if event == 'INACTIVE' or job.get('vacancy_status') == 'CLOSED' else 1
        lf = job.get('listing_fingerprint') or listing_fingerprint(job)
        self.db.execute('''INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(key) DO UPDATE SET payload=excluded.payload,content_fingerprint=excluded.content_fingerprint,
          listing_fingerprint=excluded.listing_fingerprint,last_seen_at=excluded.last_seen_at,
          detail_checked_at=excluded.detail_checked_at,active=excluded.active''',
          (job['key'], job['source_park'], job.get('job_id'), encoded(job), fp, lf, first, last, job.get('detail_checked_at'), active))
        if event in ('NEW', 'UPDATED', 'REPOSTED'):
            self.db.execute('INSERT INTO job_versions(job_key,run_id,created_at,content_fingerprint,payload) VALUES (?,?,?,?,?)',
                            (job['key'], run_id, at, fp, encoded(job)))
            self.db.execute('''INSERT INTO classification_history(job_key,run_id,created_at,match_category,priority_category,evidence)
                            VALUES (?,?,?,?,?,?)''', (job['key'], run_id, at, job['match_category'], job['priority_category'], encoded(job.get('matching_evidence'))))
        pending = event in ('NEW', 'UPDATED', 'REPOSTED') and job['priority_category'] != 'EXCLUDED' and not self.meta('three_category_schema')
        self.db.execute('''INSERT INTO job_events(job_key,run_id,created_at,event_type,payload,export_state) VALUES (?,?,?,?,?,?)''',
                        (job['key'], run_id, at, event, encoded(job), 'PENDING' if pending else 'NOT_APPLICABLE'))
        if self.meta('three_category_schema') and job.get('classification_rule_version'):
            from Programs.Lifecycle.jhlc_categories import assignment
            assignment(self,job,previous,run_id,at,event)
        return event

    def inactivate(self, portal, seen, run_id, at):
        count = 0
        for row in self.db.execute('SELECT * FROM jobs WHERE source_park=? AND active=1', (portal,)).fetchall():
            if row['key'] in seen:
                continue
            j = json.loads(row['payload']); j['collection_status'] = 'INACTIVE'
            # Preserve last_seen; absence is not a fresh sighting and original vacancy information remains.
            self.db.execute('UPDATE jobs SET active=0,payload=? WHERE key=?', (encoded(j), row['key']))
            self.db.execute('''INSERT INTO job_events(job_key,run_id,created_at,event_type,payload,export_state)
                             VALUES (?,?,?,?,?,?)''', (row['key'], run_id, at, 'INACTIVE', encoded(j), 'NOT_APPLICABLE'))
            count += 1
        return count

    def pending(self):
        return self.db.execute("SELECT * FROM job_events WHERE export_state='PENDING' ORDER BY id").fetchall()


@contextmanager
def process_lock(path):
    """OS releases lock after crashes; unlike an existence marker it cannot become stale."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = path.open('a+b')
    try:
        f.seek(0); f.write(b'0'); f.flush(); f.seek(0)
        import os
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        f.close()

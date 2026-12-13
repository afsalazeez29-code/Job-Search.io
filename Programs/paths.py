"""One location policy for programs, portal outputs, and shared durable state."""
import os
from pathlib import Path

ROOT = Path(os.environ.get('JOBHUNT_HOME', Path(__file__).resolve().parents[1])).resolve()
PORTAL_FOLDERS = {'technopark': 'Techno-Park', 'infopark': 'Info-Park'}


def portal_root(root, portal):
    return Path(root) / PORTAL_FOLDERS[portal.lower()]


def data_path(root, *parts):
    """Map former data paths without mixing portal documents or copying shared state."""
    root = Path(root)
    segments = [s for p in parts for s in str(p).replace('\\', '/').split('/') if s]
    if not segments:
        return root / '_Internal'
    head, *tail = segments
    if head in PORTAL_FOLDERS:
        return portal_root(root, head) / '_Internal' / 'Legacy' / 'Source' / Path(*tail)
    if head == 'matched_jobs' and tail and tail[0] in PORTAL_FOLDERS:
        return portal_root(root, tail[0]) / '_Internal' / 'Legacy' / 'Matched' / Path(*tail[1:])
    if head == 'reports':
        return root / '_Internal' / 'Reports' / Path(*tail)
    return root / '_Internal' / 'State' / head / Path(*tail)

"""CLI entry point: build-review, sync-review, generate-pdf, all."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import argparse
import json
import logging
from Programs.Review.job_review_core import build, sync, ROOT, confirm_identity
from Programs.Reports.job_review_pdf import generate
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['build-review','sync-review','generate-pdf','all']);p.add_argument('--confirm-identity',help='Explicitly confirm a flagged portal:job_id after inspection (sync-review only)');a=p.parse_args()
 if a.confirm_identity and a.command!='sync-review':p.error('--confirm-identity requires sync-review')
 try:
  if a.command in {'build-review','all'}:
   jobs,audit=build();print(f'Review workbook: {len(jobs)} eligible candidates; {len(audit["invalid_records"])} invalid records')
  elif a.command=='sync-review':
   print(f'Decisions retained: {len(sync())}')
   if a.confirm_identity:confirm_identity(a.confirm_identity)
  if a.command in {'generate-pdf','all'}:print(json.dumps(generate(),indent=2))
 except Exception:
  logging.exception('Operation stopped safely');return 2
 return 0
if __name__=='__main__':raise SystemExit(main())

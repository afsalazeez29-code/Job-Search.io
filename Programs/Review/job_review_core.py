"""Strict source readers and durable, conflict-aware manual decisions."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT=PROJECT_ROOT
PORTALS=('technopark','infopark')
CATEGORIES={'STRONG MATCH':'Strong','POTENTIAL MATCH':'Potential','RELATED DEVELOPER ROLE':'Related'}
STATUSES={'APPROVED','REJECTED','PENDING'}
COLUMNS={'Source Park':'source_park','Job ID':'job_id','Company Name':'company_name','Job Title':'job_title',
 'Match Category':'match_category','Location':'location','Experience':'experience_requirement','Education':'education_requirement',
 'Job Description':'job_description','Application URL':'application_url','Official Source URL':'official_source_url',
 'Vacancy Status':'vacancy_status','Review Status':'review_status','Review Notes':'review_notes','Reviewed At':'reviewed_at'}
def timestamp():return datetime.now(ZoneInfo('Asia/Kolkata')).isoformat()
def load(path,default=None):
 if not path.exists():return default
 return json.loads(path.read_text(encoding='utf8'))
def save(path,data):
 path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name('.'+path.name+'.tmp')
 temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(path)
def value(v):
 if v is None:return ''
 if isinstance(v,list):return '\n'.join(value(x) for x in v)
 if isinstance(v,dict):return json.dumps(v,ensure_ascii=False)
 return str(v)
def identifier(v):
 if isinstance(v,bool):raise ValueError('Boolean ID')
 if isinstance(v,float) and v.is_integer():v=int(v)
 s=str(v).strip()
 if not re.fullmatch(r'[0-9]+',s) or int(s)<=0:raise ValueError(f'Invalid ID: {s}')
 return str(int(s))
def identity(portal,id):
 p=str(portal).strip().lower()
 if p not in PORTALS:raise ValueError(f'Unknown portal {p}')
 return p+':'+identifier(id)
def workbook_rows(path,required):
 w=load_workbook(path,read_only=True,data_only=False);rows=[];found=False
 try:
  for s in w:
   if s.title.startswith('_'):continue
   heads=[c.value for c in s[1]]
   if not set(required)<=set(heads):continue
   found=True
   for vs in s.iter_rows(min_row=2,values_only=True):
    if any(x is not None for x in vs):rows.append(dict(zip(heads,vs)))
  if not found:raise ValueError(f'Missing required headers in {path}')
 finally:w.close()
 return rows
def read_jobs(root=ROOT):
 jobs=[];audit={'inputs':[],'invalid_records':[],'duplicate_count':0,'excluded_count':0,'total_records_read':0}
 for portal in PORTALS:
  jp=data_path(root, portal, f'{portal}_enriched_jobs.json');xp=data_path(root, 'matched_jobs', portal, f'{portal}_all_matched_jobs.xlsx')
  if not jp.exists() or not xp.exists():raise FileNotFoundError(f'Missing source: {jp} or {xp}')
  original=load(jp)
  if not isinstance(original,list) or any(not isinstance(j,dict) for j in original):raise ValueError(f'Invalid JSON records in {jp}')
  rows=workbook_rows(xp,['source_park','source_record_id','category']);audit['total_records_read']+=len(rows)
  audit['inputs'].append({'portal':portal,'json':str(jp),'workbook':str(xp),'json_count':len(original),'workbook_count':len(rows)})
  indices=[]
  for group in (original,rows):
   index={};ambiguous=set()
   for r in group:
    try:
     k=identity(r.get('source_park'),r.get('source_record_id'))
     if not k.startswith(portal+':'):raise ValueError('Portal mismatch')
    except ValueError as e:audit['invalid_records'].append(str(e));continue
    if k in index:ambiguous.add(k);audit['duplicate_count']+=1
    index[k]=r
   indices.append((index,ambiguous))
  source,sa=indices[0];matches,ma=indices[1]
  for k,r in matches.items():
   if k in sa|ma or k not in source:audit['invalid_records'].append(f'Ambiguous or unmatched identity {k}');continue
   if r['category'] not in CATEGORIES:audit['excluded_count']+=1;continue
   s=source[k]
   mapping={'company_name':'company_name','job_title':'original_job_title','location':'job_location',
    'job_description':'full_job_description','posted_date':'posting_date','updated_date':'last_modified_date',
    'application_deadline':'application_deadline','experience_requirement':'experience_requirements',
    'education_requirement':'educational_requirements','required_skills':'required_skills','responsibilities':'responsibilities',
    'application_url':'official_application_url','official_source_url':'official_detail_url','vacancy_status':'vacancy_status',
    'contact_information':'contact_information','eligibility':'eligibility'}
   j={a:s.get(b) for a,b in mapping.items()};j.update(key=k,source_park=portal,job_id=k.split(':')[1],
    match_category=CATEGORIES[r['category']],match_score=r.get('match_score'),matching_evidence=r.get('match_explanation'),original_source_record=s)
   jobs.append(j)
 return sorted(jobs,key=lambda j:j['key']),audit

def sync(root=ROOT):
 folder=data_path(root, 'review');path=folder/'job_review_workbook.xlsx';regpath=folder/'job_review_decisions.json'
 registry=load(regpath,{})
 if not isinstance(registry,dict):raise ValueError('Invalid decision registry')
 if not path.exists():return registry
 rows=workbook_rows(path,COLUMNS);w=load_workbook(path,read_only=True)
 try:
  if '_baseline' not in w:raise ValueError('Workbook synchronization baseline missing')
  base={r[0]:json.loads(r[1]) for r in w['_baseline'].iter_rows(min_row=2,values_only=True)}
 finally:w.close()
 history=load(folder/'review_history.json',[]);updates={};seen=set()
 for row in rows:
  k=identity(row['Source Park'],row['Job ID'])
  if k in seen:raise ValueError(f'Duplicate review identity {k}')
  seen.add(k)
  if k not in base:raise ValueError(f'Unknown review identity {k}')
  previous=registry.get(k,{});before=base[k];new=dict(previous)
  status=row['Review Status'];notes=row['Review Notes']
  if status not in STATUSES|{None,''}:raise ValueError(f'Invalid status for {k}')
  for field,current in [('review_status',status),('review_notes',notes)]:
   if current is None or current=='':continue
   if field=='review_status' and current=='PENDING' and previous.get(field) in {'APPROVED','REJECTED'}:continue
   if current==before.get(field):continue
   if previous.get(field)!=before.get(field) and previous.get(field)!=current:raise ValueError(f'Review conflict for {k}: {field}')
   new[field]=current
  if new!=previous:
   new['reviewed_at']=timestamp();updates[k]=new
   history.append({'key':k,'at':new['reviewed_at'],'before':previous,'after':new})
 registry.update(updates)
 save(regpath,registry);save(folder/'review_history.json',history)
 return registry

def build(root=ROOT):
 jobs,audit=read_jobs(root);registry=sync(root);folder=data_path(root, 'review')
 w=Workbook();s=w.active;s.title='Job Review';s.append(list(COLUMNS));b=w.create_sheet('_baseline');b.append(['key','decision']);b.sheet_state='hidden'
 for j in jobs:
  k=j['key'];old=registry.get(k,{})
  decision=dict(old) if old else {'source_park':j['source_park'],'job_id':j['job_id'],'review_status':'PENDING','review_notes':'','reviewed_at':None}
  decision['identity_warning']=bool(old.get('identity_warning') or (old.get('last_known_company_name') and old['last_known_company_name']!=j['company_name']))
  if decision['identity_warning']:audit['invalid_records'].append(f'Company changed: {k}; requires explicit verification')
  decision.update(last_known_company_name=j['company_name'],last_known_job_title=j['job_title']);registry[k]=decision
  j.update({f:decision.get(f) for f in ['review_status','review_notes','reviewed_at']})
  s.append([value(j.get(field))[:32767] for field in COLUMNS.values()]);b.append([k,json.dumps(decision,ensure_ascii=False)])
  for c in s[s.max_row]:c.data_type='s'
 for c in s[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='263548')
 for row in s.iter_rows(min_row=2):
  for c in row:c.alignment=Alignment(wrap_text=True,vertical='top')
  for c in row[12:15]:c.fill=PatternFill('solid',fgColor='E8F2E3')
 from openpyxl.utils import get_column_letter
 for i,h in enumerate(COLUMNS,1):s.column_dimensions[get_column_letter(i)].width=55 if h=='Job Description' else 32 if h in {'Company Name','Job Title','Review Notes'} else 23
 s.freeze_panes='A2';s.auto_filter.ref=s.dimensions
 dv=DataValidation(type='list',formula1='"APPROVED,REJECTED,PENDING"');dv.showErrorMessage=True;s.add_data_validation(dv);dv.add(f'M2:M{max(2,s.max_row)}')
 folder.mkdir(parents=True,exist_ok=True);path=folder/'job_review_workbook.xlsx'
 if path.exists():
  backups=folder/'backups';backups.mkdir(exist_ok=True);shutil.copy2(path,backups/f'review_{datetime.now().strftime("%Y%m%d%H%M%S%f")}.xlsx')
 temp=folder/'review.tmp.xlsx';w.save(temp);w.close();temp.replace(path)
 save(folder/'job_review_decisions.json',registry)
 if not (folder/'review_history.json').exists():save(folder/'review_history.json',[])
 save(folder/'normalized_jobs.json',jobs);save(folder/'reader_audit.json',audit)
 return jobs,audit

def approved(jobs,registry):
 return [j for j in jobs if j['match_category'] in CATEGORIES.values() and registry.get(j['key'],{}).get('review_status')=='APPROVED'
         and not registry[j['key']].get('identity_warning') and registry[j['key']].get('last_known_company_name')==j['company_name']]

def confirm_identity(key,root=ROOT):
 jobs,_=read_jobs(root);job=next((j for j in jobs if j['key']==key),None)
 if job is None:raise ValueError('Identity not present in current sources')
 folder=data_path(root, 'review');registry=load(folder/'job_review_decisions.json',{})
 if key not in registry:raise ValueError('Build review before confirming identity')
 previous=dict(registry[key]);registry[key].update(identity_warning=False,last_known_company_name=job['company_name'],last_known_job_title=job['job_title'])
 history=load(folder/'review_history.json',[]);history.append({'key':key,'at':timestamp(),'action':'Explicit identity confirmation','before':previous,'after':registry[key]})
 save(folder/'job_review_decisions.json',registry);save(folder/'review_history.json',history)

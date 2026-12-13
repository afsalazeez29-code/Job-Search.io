"""Platypus PDF generation with independent pypdf validation."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape, quoteattr
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle
from Programs.Review.job_review_core import ROOT, read_jobs, load, save, approved, timestamp, value

def valid_url(url):
 if not isinstance(url,str):return False
 p=urlparse(url)
 return (p.scheme in {'http','https'} and bool(p.netloc)) or (p.scheme=='mailto' and '@' in p.path)

def validate(path,jobs,starts):
 r=PdfReader(path);texts=[re.sub(r'Page \d+\s*','', (p.extract_text() or '').replace('JOBHUNT  |  Approved developer opportunities','')) for p in r.pages];errors=[]
 if len(r.pages)<1+len(jobs):errors.append('Missing job pages')
 if f'Total Approved Jobs: {len(jobs)}' not in texts[0]:errors.append('Cover count mismatch')
 compact=lambda s:re.sub(r'\s+','',s)
 links={str(a.get_object().get('/A',{}).get('/URI','')) for p in r.pages for a in p.get('/Annots',[])}
 for i,j in enumerate(jobs):
  start=starts[j['key']];end=starts[jobs[i+1]['key']]-1 if i+1<len(jobs) else len(texts)
  chunk='\n'.join(texts[start-1:end])
  if 'Reference: '+j['key'] not in texts[start-1]:errors.append('Missing job reference '+j['key'])
  if compact(value(j.get('job_description'))) not in compact(chunk):errors.append('Description truncated '+j['key'])
  for field in ['application_url','official_source_url']:
   u=j.get(field)
   if valid_url(u) and u not in links:errors.append('Missing hyperlink '+u)
 if len(set(starts.values()))!=len(jobs):errors.append('Jobs share starting pages')
 for p in r.pages:
  if abs(float(p.mediabox.width)-A4[0])>1 or abs(float(p.mediabox.height)-A4[1])>1:errors.append('Not A4')
 if errors:raise ValueError('; '.join(errors))
 return {'passed':True,'page_count':len(r.pages),'hyperlink_count':len(links),'job_start_pages':starts,
         'description_text_complete':True,'url_reachability':'NOT_CHECKED','visual_layout':'Requires render inspection'}

def render_pdf(path,jobs):
 pdfmetrics.registerFont(TTFont('JobArial',r'C:\Windows\Fonts\arial.ttf'))
 pdfmetrics.registerFont(TTFont('JobArialBold',r'C:\Windows\Fonts\arialbd.ttf'))
 text=''.join(value(j) for j in jobs)
 glyphs=pdfmetrics.getFont('JobArial').face.charToGlyph
 missing={c for c in text if not c.isspace() and ord(c) not in glyphs}
 if missing:raise ValueError('Unsupported local-font glyphs: '+repr(sorted(missing)))
 style=ParagraphStyle('body',fontName='JobArial',fontSize=10,leading=14,spaceAfter=6,splitLongWords=True)
 heading=ParagraphStyle('heading',parent=style,fontName='JobArialBold',fontSize=13,leading=18,spaceBefore=12,keepWithNext=True)
 title=ParagraphStyle('title',parent=heading,fontSize=24,leading=30)
 def para(t,sty=style):return Paragraph(escape(value(t) or 'Not provided').replace('\n','<br/>'),sty)
 starts={}
 class Doc(SimpleDocTemplate):
  def afterFlowable(self,flow):
   if hasattr(flow,'job_key'):starts[flow.job_key]=self.page
 def footer(c,d):
  c.setFont('JobArial',8);c.drawString(42,815,'JOBHUNT  |  Approved developer opportunities');c.drawRightString(553,25,f'Page {d.page}')
 story=[Spacer(1,90),para('JOBHUNT',title),para('APPROVED DEVELOPER JOBS',heading),para('JOB OPPORTUNITY REPORT'),
        para('Technopark + Infopark | Kerala, India'),Spacer(1,25),para('Generated: '+timestamp()),para(f'Total Approved Jobs: {len(jobs)}')]
 for field,labels in [('source_park',['technopark','infopark']),('match_category',['Strong','Potential','Related'])]:
  counts=Counter(j[field] for j in jobs)
  story.extend(para(f'{label}: {counts[label]}') for label in labels)
 if not jobs:story.append(para('No manually approved jobs. Complete the review workbook and synchronize decisions before exporting opportunities.'))
 for i,j in enumerate(jobs,1):
  story.append(PageBreak());h=para(f'JOB #{i} - {j["job_title"]}',heading);h.job_key=j['key'];story.append(h)
  story.append(para('Reference: '+j['key']))
  fields=[('Company','company_name'),('Job role','job_title'),('Job ID','job_id'),('Location','location'),('Source','source_park'),
          ('Match category','match_category'),('Posted date','posted_date'),('Updated date','updated_date'),('Deadline','application_deadline'),('Vacancy status','vacancy_status')]
  table=Table([[para(label),para(j.get(field))] for label,field in fields],colWidths=[110,400],hAlign='LEFT')
  table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.25,'#CCCCCC'),('LEFTPADDING',(0,0),(-1,-1),0)]));story.append(table)
  for label,field in [('JOB DESCRIPTION','job_description'),('REQUIRED SKILLS','required_skills'),('RESPONSIBILITIES','responsibilities'),
       ('EDUCATION AND ELIGIBILITY','education_requirement'),('Eligibility warning','eligibility'),('EXPERIENCE REQUIREMENTS','experience_requirement'),('WHY THIS JOB MATCHES','matching_evidence')]:
   story.append(para(label,heading));content=value(j.get(field))
   if not content and field=='matching_evidence':content='Matching explanation not available in source data.'
   for line in (content.splitlines() or ['Not provided']):story.append(para(line))
  story.append(para('APPLICATION DETAILS',heading))
  for label,field in [('Application URL','application_url'),('Official vacancy URL','official_source_url')]:
   u=j.get(field);story.append(para(label))
   if valid_url(u):story.append(Paragraph('<link href='+quoteattr(u)+' color="#174A70">'+escape(u)+'</link>',style))
   else:story.append(para(u))
  story.append(para('Contact information: '+(value(j.get('contact_information')) or 'Not provided')))
 path.parent.mkdir(parents=True,exist_ok=True)
 Doc(str(path),pagesize=A4,leftMargin=42,rightMargin=42,topMargin=50,bottomMargin=42,title='JobHunt Approved Developer Jobs').build(story,onFirstPage=footer,onLaterPages=footer)
 return validate(path,jobs,starts)

def generate(root=ROOT):
 summary={'generation_timestamp':timestamp(),'errors':[],'warnings':[]};log=data_path(root, 'reports', 'generation_logs', 'pdf_generation_summary.json')
 try:
  jobs,audit=read_jobs(root);registry=load(data_path(root, 'review', 'job_review_decisions.json'),{})
  selected=approved(jobs,registry);counts=Counter(registry.get(j['key'],{}).get('review_status','PENDING') for j in jobs)
  folder=data_path(root, 'reports', 'approved_jobs');folder.mkdir(parents=True,exist_ok=True)
  path=folder/f'approved_developer_jobs_{datetime.now().strftime("%Y-%m-%d_%H%M%S%f")}.pdf';tmp=path.with_suffix('.pending.pdf')
  result=render_pdf(tmp,selected);tmp.replace(path)
  summary.update(audit,total_matching_candidates=len(jobs),approved_count=counts['APPROVED'],rejected_count=counts['REJECTED'],pending_count=counts['PENDING'],
    source_counts=dict(Counter(j['source_park'] for j in jobs)),category_counts=dict(Counter(j['match_category'] for j in jobs)),
    invalid_record_count=len(audit['invalid_records']),total_approved_jobs_exported=len(selected),pdf_page_count=result['page_count'],
    output_pdf_path=str(path),validation=result,exported_jobs=[{'source_park':j['source_park'],'job_id':j['job_id']} for j in selected])
  summary['warnings']=['Vacancy status reflects saved source data. URL reachability has not been checked.']
  save(log,summary);return summary
 except Exception as e:
  summary['errors'].append(str(e));summary['validation']={'passed':False};save(log,summary);raise

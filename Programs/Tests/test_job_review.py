from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
from pathlib import Path
import pytest
from openpyxl import Workbook,load_workbook
from Programs.Review.job_review_core import build, sync, read_jobs, approved, identifier, save
from Programs.Reports.job_review_pdf import render_pdf, validate, valid_url

def inputs(root):
 for portal in ['technopark','infopark']:
  j={'source_park':portal,'source_record_id':'123','company_name':'Example','original_job_title':'React Developer',
     'full_job_description':'Develop React interfaces. Café — résumé.\n' * 150,'official_detail_url':'https://example.org/job/123',
     'category':'POTENTIAL MATCH'}
  save(data_path(root, portal, f'{portal}_enriched_jobs.json'),[j])
  p=data_path(root, 'matched_jobs', portal, f'{portal}_all_matched_jobs.xlsx');p.parent.mkdir(parents=True)
  w=Workbook();s=w.active;s.title='Different sheet';s.append(['source_park','source_record_id','category']);s.append([portal,123,'POTENTIAL MATCH']);w.save(p);w.close()

def edit(root,status,notes='note'):
 p=data_path(root, 'review', 'job_review_workbook.xlsx');w=load_workbook(p);s=w['Job Review'];s['M2']=status;s['N2']=notes;w.save(p);w.close()

def test_reader_and_preservation(tmp_path):
 inputs(tmp_path);jobs,audit=build(tmp_path)
 assert len(jobs)==2 and jobs[0]['job_id']=='123'
 edit(tmp_path,'APPROVED');registry=sync(tmp_path);assert len(approved(jobs,registry))==1
 build(tmp_path);registry=sync(tmp_path);assert len(approved(jobs,registry))==1
 edit(tmp_path,'PENDING','');assert len(approved(jobs,sync(tmp_path)))==1
 edit(tmp_path,'REJECTED');assert not approved(jobs,sync(tmp_path))

def test_conflict_aborts(tmp_path):
 inputs(tmp_path);jobs,_=build(tmp_path);edit(tmp_path,'APPROVED')
 p=data_path(tmp_path, 'review', 'job_review_decisions.json');r=json.loads(p.read_text());r[jobs[0]['key']]['review_status']='REJECTED';save(p,r)
 with pytest.raises(ValueError,match='conflict'):sync(tmp_path)
 assert json.loads(p.read_text())[jobs[0]['key']]['review_status']=='REJECTED'

def test_duplicates_excluded(tmp_path):
 inputs(tmp_path);p=data_path(tmp_path, 'technopark', 'technopark_enriched_jobs.json');j=json.loads(p.read_text());save(p,j+j)
 jobs,audit=read_jobs(tmp_path);assert len(jobs)==1 and audit['duplicate_count']==1

def test_long_pdf_unicode_links_and_pages(tmp_path):
 inputs(tmp_path);jobs,_=read_jobs(tmp_path)
 path=tmp_path/'long.pdf';result=render_pdf(path,jobs)
 assert result['page_count']>3 and len(set(result['job_start_pages'].values()))==2
 assert result['hyperlink_count']==1
 with pytest.raises(ValueError):validate(path,[{**jobs[0],'job_description':'MISSING DESCRIPTION'}],{jobs[0]['key']:2})

def test_empty_cover(tmp_path):
 assert render_pdf(tmp_path/'empty.pdf',[])['page_count']==1

@pytest.mark.parametrize('bad',[None,True,'abc',0,1.5])
def test_invalid_ids(bad):
 with pytest.raises(ValueError):identifier(bad)

def test_normalized_ids_and_urls():
 assert identifier(123.0)==identifier('00123')=='123'
 assert valid_url('https://example.org') and not valid_url('javascript:alert(1)')

def test_missing_input_stops(tmp_path):
 with pytest.raises(FileNotFoundError):read_jobs(tmp_path)

def test_identity_change_blocks_until_explicit_confirmation(tmp_path):
 from Programs.Review.job_review_core import confirm_identity
 inputs(tmp_path);jobs,_=build(tmp_path);edit(tmp_path,'APPROVED');sync(tmp_path)
 portal=jobs[0]['source_park'];p=data_path(tmp_path, portal, f'{portal}_enriched_jobs.json')
 data=json.loads(p.read_text());data[0]['company_name']='Changed employer';save(p,data)
 jobs,_=build(tmp_path);assert not approved(jobs,sync(tmp_path))
 build(tmp_path);assert not approved(jobs,sync(tmp_path))
 confirm_identity(jobs[0]['key'],tmp_path);assert len(approved(jobs,sync(tmp_path)))==1

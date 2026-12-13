from Programs.paths import ROOT as PROJECT_ROOT, data_path
import json
from copy import deepcopy
from pathlib import Path

import pytest
from pypdf import PdfReader

import Programs.Classification.jhlc_classifier as classifier
from Programs.Classification.jhlc_classifier import classify_job, skills, experience, eligible, report_order
from Programs.Lifecycle.jhlc_categories import ensure_schema, reclassify_all, prepare_initial, export_categories, backup_before_upgrade, retire_stale_prepared
from Programs.Database.jhlc_storage import Store
from Programs.Reports.jhlc_pdf import render_pdf, validate, reference_label
from Programs.Processing.fresh_jobhunt import now
from Programs.Tests.test_jhlc import baseline,collector,raw,detail,step,full_job,forbidden
from Programs.Lifecycle.jhlc import run, migrate


def job(title,desc='Develop web applications. Required React and TypeScript. Freshers welcome.'):
    return {'key':'technopark:1','job_id':'1','source_park':'technopark','job_title':title,'company_name':'Example',
            'job_description':desc,'description_status':'FULL_DESCRIPTION_RETRIEVED',
            'application_deadline':'2099-12-31','official_source_url':'https://technopark.in/job-details/1'}


@pytest.mark.parametrize('title,description,expected',[
 ('React Developer','Required React and TypeScript. Develop web applications. Fresher.','STRONG'),
 ('Next.js Developer','Build web applications with Next.js and React. Experience: 0-1 years.','STRONG'),
 ('Full-Stack Developer','Build web applications with React and Node.js. Experience: 0–2 years.','STRONG'),
 ('Frontend Developer Internship','Build web applications. Required React, HTML and CSS.','STRONG'),
 ('Junior React Developer','Build web applications using React. Strong JavaScript skills required.','STRONG'),
 ('Graduate Developer Trainee','Build software applications with Python. Required Python and SQL.','STRONG'),
 ('Senior React Developer','Required React. Build web applications. Experience: 5 years.','POTENTIAL'),
 ('Junior Java Developer','Develop Java applications using Spring. Required Java and SQL.','POTENTIAL'),
 ('React Developer','Develop web applications with React and TypeScript.','POTENTIAL'),
 ('C# Developer','Build software applications in C#. Required .NET. Experience: 2 years.','POTENTIAL'),
 ('Python Developer','Develop software applications with Python and Django.','POTENTIAL'),
 ('Digital Specialist','Build web applications with React. Required JavaScript. Freshers welcome.','STRONG'),
 ('Database Developer','Write stored procedures and develop database applications. Required SQL.','POTENTIAL'),
 ('Database Administrator','Manage database backups, replication and database operations.','RELATED'),
 ('DevOps Engineer','Manage cloud infrastructure, deployments and Kubernetes clusters.','RELATED'),
 ('DevOps Engineer','Build developer tools and software platforms using Python. Required Python.','POTENTIAL'),
 ('Platform Software Engineer','Build software platforms and developer tooling in Go.','POTENTIAL'),
 ('Machine Learning Engineer','Build machine learning models and implement software applications in Python.','POTENTIAL'),
 ('Data Analyst','Analyze data and create business reports in SQL and Power BI.','RELATED'),
 ('Data Engineer','Develop ETL data pipelines and write software in Python and Scala.','POTENTIAL'),
 ('Security Software Developer','Build security software using Rust. Required Rust programming.','POTENTIAL'),
 ('Security Operations Analyst','Monitor security events in SIEM and investigate threats.','RELATED'),
 ('Embedded Software Developer','Develop firmware and device drivers using C and C++.','POTENTIAL'),
 ('Hardware Engineer','Design PCB layouts and repair physical equipment.','EXCLUDED'),
 ('Hardware Research Intern','Develop hardware prototypes for wearable applications. Troubleshoot firmware and circuits.','EXCLUDED'),
 ('Junior R&D Engineer','Prepare part drawings and assemblies. Use AutoCAD and SolidWorks for fabrication.','EXCLUDED'),
 ('Android AOSP Hardware Enablement Engineer','Develop device drivers and implement kernel software in C++.','POTENTIAL'),
 ('Technical Sales Engineer','Sell software products. Our developers build web applications in React.','EXCLUDED'),
 ('Talent Acquisition Executive','Our company builds web applications. Build talent pipelines and recruit developers.','EXCLUDED'),
 ('Conceptual Designer','Develop spatial models and design physical objects. Use Figma and design software.','EXCLUDED'),
 ('Client Relationship Executive','Maintain CRM records and sales pipelines for our software business.','EXCLUDED'),
 ('Software QA Engineer','Write test automation code in Python. Test software applications.','RELATED'),
 ('UI/UX Designer','Design web interfaces and prototypes in Figma. Collaborate with software developers.','RELATED'),
 ('UI/UX Design Intern','Design interfaces for websites and mobile applications using Figma.','RELATED'),
 ('Assistant Manager - AI','Architect and oversee software applications. Manage delivery of AI applications.','RELATED'),
 ('Software Development Internship','Program Fee: Fee Applicable. Training course for college students.','EXCLUDED'),
 ('Customer Support Agent','Handle billing queries, customer phone calls and complaints.','EXCLUDED'),
 ('Technical Support Engineer','Troubleshoot operating systems and software installations.','RELATED'),
 ('Junior React Developer','Develop React applications. Minimum 3 years of React experience. Freshers not eligible.','POTENTIAL'),
 ('Junior Developer','Our company builds React applications.\nAbout us\nReact and JavaScript experts.','POTENTIAL'),
 ('React Developer','','POTENTIAL'),
])
def test_exclusive_classification_boundaries(title,description,expected):
    j=classify_job(job(title,description))
    assert j['category']==expected
    assert j['classification_rule_version'] and j['resume_profile_version'] and j['classification_evidence']['reason']
    if expected=='STRONG':assert j['experience_analysis']['early_career'] and j['resume_matched_skills']
    if expected=='RELATED':assert not j['classification_evidence']['development_role']


@pytest.mark.parametrize('title',['Java Developer','C++ Developer','Go Developer','Android Developer','Senior Software Engineer',
    'Rust Developer','Kotlin Developer','Swift Developer','Dart Developer','R Developer','Scala Developer',
    'Ruby Developer','PHP Developer','Cloud Application Developer','Developer Tools Engineer','Elixir Programmer'])
def test_wide_development_market(title):
    assert classify_job(job(title,'Develop software applications and write production code. Experience: 5 years.'))['category']=='POTENTIAL'


@pytest.mark.parametrize('title',['Software Tester','QA Engineer','Manual Tester','Automation Tester','Linux Administrator',
    'Windows Administrator','Application Support Engineer','Database Administrator','Data Analyst','SOC Analyst',
    'Network Administrator','Cloud Support Engineer','Test Automation Engineer','IT Analyst'])
def test_related_families(title):
    assert classify_job(job(title,'Operate and support software systems. Work with technical colleagues and users.'))['category']=='RELATED'


@pytest.mark.parametrize('title',['Electronics Technician','Hardware Repair Technician','Electrical Maintenance Engineer','Accountant','Marketing Manager'])
def test_hardware_and_non_it_exclusions(title):
    assert classify_job(job(title,'Complete assigned daily tasks and support the business.'))['category']=='EXCLUDED'


def test_token_boundaries_and_complete_profile():
    assert skills('JavaScript TypeScript required')=={'JavaScript','TypeScript'}
    assert {'C++','C#','.NET','ASP.NET','Java'}<=skills('Programming languages C++, C#, .NET, ASP.NET and Java')
    assert 'C' not in skills('Programming in C++ and C#')
    assert 'Go' not in skills('Go to our website to apply')
    assert {'C','R','Go'}<=skills('C Developer, R Developer and Go Developer')
    assert set(classifier.SKILL_ALIASES)<=set(classifier.RESUME)
    assert len(classifier.TITLE_KEYWORDS)>=150


@pytest.mark.parametrize('title,lines,early,minimum',[
 ('Developer',['Experience: 0–2 years'],True,0),
 ('Developer',['Experience: 2 to 3 years'],False,2),
 ('Developer',['Minimum three years of software development experience'],False,3),
 ('Developer',['Experience: 6 months'],True,.5),
 ('Developer',['Required React.'],False,None),
 ('Junior Developer',['Required React.'],True,None),
 ('Senior Developer',['Experience: 0–2 years'],False,0),
 ('Developer',['Our company has 20 years in business.','Experience: 0–1 years'],True,0),
 ('Intern Developer',['Internship duration: 6 months'],True,None),
 ('Developer',['Required: 0–2 years','Preferred: 5 years'],True,0),
 ('Junior React Developer',['Preferred Skills','3 years of React experience required'],False,3),
])
def test_experience_normalization(title,lines,early,minimum):
    result=experience(title,lines);assert result['early_career']==early and result['minimum_years']==minimum


def initialize_store(root):
    baseline(root);s=Store(data_path(root, 'jhlc', 'jhlc_state.sqlite3'));ensure_schema(s)
    s.start('init',now().isoformat(),'category_initialization');migrate(s,root,'init',now().isoformat())
    return s


def seed_other(s,title,jid,description):
    j=full_job(jid=jid);j.update(job_title=title,job_description=description,category='EXCLUDED',match_category='Excluded')
    j.pop('classification_rule_version',None)
    with s.db:s.record(j,'init',now().isoformat())


def test_full_database_migration_includes_previously_excluded_and_is_idempotent(tmp_path):
    s=initialize_store(tmp_path)
    seed_other(s,'Java Developer','200','Develop Java applications. Experience: 5 years.')
    seed_other(s,'QA Engineer','201','Test software and verify applications.')
    seed_other(s,'Hardware Repair Engineer','202','Repair computers and physical equipment.')
    old_versions=s.db.execute('SELECT COUNT(*) FROM job_versions').fetchone()[0]
    old_history=s.db.execute('SELECT COUNT(*) FROM classification_history').fetchone()[0]
    audit=reclassify_all(s,'init',now().isoformat())
    assert audit['evaluated']==5 and audit['reclassified']==5
    assert audit['counts']=={'STRONG':2,'POTENTIAL':1,'RELATED':1,'EXCLUDED':1}
    assert reclassify_all(s,'init',now().isoformat())['reclassified']==0
    assert s.db.execute('SELECT COUNT(*) FROM job_versions').fetchone()[0]==old_versions
    assert s.db.execute('SELECT COUNT(*) FROM classification_history').fetchone()[0]==old_history
    prepare_initial(s,'init')
    meta={'run_id':'init','started_at':now().isoformat(),'run_type':'category_initialization'}
    reports=export_categories(s,tmp_path,meta,render_pdf,validate)
    assert set(c for c,r in reports.items() if r['generated'])=={'STRONG','POTENTIAL','RELATED'}
    keys=[k for r in reports.values() for k in r['validation']['job_start_pages']]
    assert len(keys)==len(set(keys))==4
    assert not any(r['generated'] for r in export_categories(s,tmp_path,meta,render_pdf,validate).values())
    assert s.db.execute('SELECT COUNT(*) FROM category_export_items').fetchone()[0]==4
    s.close()


def test_rule_only_category_transition_preserves_source_version(tmp_path,monkeypatch):
    s=initialize_store(tmp_path);reclassify_all(s,'init',now().isoformat());prepare_initial(s,'init')
    meta={'run_id':'init','started_at':now().isoformat(),'run_type':'initial'}
    export_categories(s,tmp_path,meta,render_pdf,validate)
    prior_versions=s.db.execute('SELECT COUNT(*) FROM job_versions').fetchone()[0]
    original=classifier.classify_job
    def changed(j,reference=None):
        result=original(j,reference);result.update(category='POTENTIAL',match_category='Potential',classification_rule_version='test-rules-v2');return result
    monkeypatch.setattr(classifier,'RULE_VERSION','test-rules-v2');monkeypatch.setattr(classifier,'classify_job',changed)
    s.start('next',now().isoformat(),'incremental');audit=reclassify_all(s,'next',now().isoformat())
    assert audit['category_changes']==2 and s.db.execute('SELECT COUNT(*) FROM job_versions').fetchone()[0]==prior_versions
    reports=export_categories(s,tmp_path,dict(meta,run_id='next'),render_pdf,validate)
    assert reports['POTENTIAL']['events']=={'CATEGORY_CHANGED':2} and not reports['STRONG']['generated']
    assert s.db.execute('SELECT COUNT(*) FROM category_export_items').fetchone()[0]==4
    assert reclassify_all(s,'next',now().isoformat())['reclassified']==0
    s.close()


def test_independent_pdf_failure_and_interrupted_publication_recovery(tmp_path):
    s=initialize_store(tmp_path);seed_other(s,'QA Engineer','200','Test software applications and write test cases.')
    reclassify_all(s,'init',now().isoformat());prepare_initial(s,'init')
    meta={'run_id':'init','started_at':now().isoformat(),'run_type':'initial'}
    def fail_one(path,jobs,metadata):
        if metadata['category']=='RELATED':raise RuntimeError('PDF failure')
        return render_pdf(path,jobs,metadata)
    first=export_categories(s,tmp_path,meta,fail_one,validate)
    strong=Path(first['STRONG']['path']).read_bytes()
    assert first['STRONG']['generated'] and first['RELATED']['validation_status']=='FAILED'
    assert s.db.execute("SELECT COUNT(*) FROM category_export_items WHERE category='RELATED'").fetchone()[0]==0
    second=export_categories(s,tmp_path,meta,render_pdf,validate)
    assert second['RELATED']['generated'] and Path(first['STRONG']['path']).read_bytes()==strong
    with s.db:
        s.db.execute("UPDATE category_exports SET status='PREPARED' WHERE category='RELATED'")
        s.db.execute("UPDATE category_events SET state='ASSIGNED' WHERE category='RELATED'")
        s.db.execute("DELETE FROM category_export_items WHERE category='RELATED'")
    recovered=export_categories(s,tmp_path,meta,forbidden,validate)
    assert recovered['RELATED']['generated']
    assert s.db.execute('SELECT COUNT(*) FROM category_export_items').fetchone()[0]==3
    s.close()


def test_failed_migration_rolls_back_and_backup_reopens(tmp_path,monkeypatch):
    s=initialize_store(tmp_path);before=[tuple(r) for r in s.db.execute('SELECT * FROM jobs')]
    receipt=backup_before_upgrade(tmp_path)
    backup=Store(Path(receipt['backup_folder'])/'jhlc_state.sqlite3')
    assert backup.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok';backup.close()
    original=classifier.classify_job
    def broken(j):
        if j['source_park']=='technopark':raise RuntimeError('bad classifier')
        return original(j)
    monkeypatch.setattr(classifier,'classify_job',broken)
    with pytest.raises(RuntimeError):reclassify_all(s,'init',now().isoformat())
    assert [tuple(r) for r in s.db.execute('SELECT * FROM jobs')]==before
    assert s.db.execute('SELECT COUNT(*) FROM category_history').fetchone()[0]==0
    s.close()


def test_category_pdf_rejects_mixed_categories_and_retains_long_unicode(tmp_path):
    j=classify_job(job('Junior React Developer'));j.update(event_type='INITIAL',job_description=j['job_description']+'\nCafé 𝖠 🛠️ zero\u200bwidth\n'*100)
    meta={'run_id':'pdf','started_at':now().isoformat(),'run_type':'initial','report_type':'INITIAL','category':'STRONG'}
    path=tmp_path/'category.pdf';result=render_pdf(path,[j],meta)
    assert result['page_count']>3 and 'Not specified' in ''.join(p.extract_text() for p in PdfReader(path).pages)
    with pytest.raises(ValueError,match='category'):
        validate(path,[dict(j,category='RELATED',match_category='Related')],result['job_start_pages'],meta)


def test_category_pdf_shortens_long_url_reference_without_changing_identity(tmp_path):
    j=classify_job(job('Junior React Developer'))
    url='https://infopark.in/jobs/example/'+'senior-platform-engineer-'*4
    key='infopark:url:'+url
    j.update(key=key,job_id=None,source_park='infopark',official_source_url=url,event_type='NEW')
    meta={'run_id':'long-ref','started_at':now().isoformat(),'run_type':'incremental',
          'report_type':'INCREMENTAL','category':'STRONG','source_park':'infopark'}
    path=tmp_path/'long-reference.pdf';result=render_pdf(path,[j],meta)
    text='\n'.join(page.extract_text() or '' for page in PdfReader(path).pages)
    assert key in result['job_start_pages']
    assert reference_label(key) in text
    assert key not in text


def test_inactive_and_expired_jobs_not_exported_and_uncertainty_preserved():
    j=classify_job(job('Junior React Developer'))
    assert eligible(j) and not eligible(j,False)
    assert not eligible(dict(j,application_deadline='2020-01-01'))
    assert eligible(dict(j,application_deadline=None,vacancy_status='STATUS_NEEDS_VERIFICATION'))


def test_rule_upgrade_supersedes_unpublished_initial_snapshot(tmp_path,monkeypatch):
    s=initialize_store(tmp_path);reclassify_all(s,'init',now().isoformat());prepare_initial(s,'init')
    meta={'run_id':'init','started_at':now().isoformat(),'run_type':'initial'}
    failed=export_categories(s,tmp_path,meta,forbidden,validate)
    assert failed['STRONG']['validation_status']=='FAILED'
    monkeypatch.setattr(classifier,'RULE_VERSION','next-rule-version')
    assert retire_stale_prepared(s) and not s.meta('category_initial_prepared')
    s.start('revised',now().isoformat(),'category_initialization')
    reclassify_all(s,'revised',now().isoformat());prepare_initial(s,'revised')
    fixed=export_categories(s,tmp_path,dict(meta,run_id='revised'),render_pdf,validate)
    assert fixed['STRONG']['generated'] and fixed['STRONG']['total_jobs']==2
    assert s.db.execute('SELECT COUNT(*) FROM category_export_items').fetchone()[0]==2
    assert s.db.execute("SELECT COUNT(*) FROM category_exports WHERE status='SUPERSEDED'").fetchone()[0]==1
    s.close()

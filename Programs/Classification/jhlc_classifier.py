"""Versioned, exclusive development/IT classifier. Source text is never rewritten."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
from Programs.Classification.profile import PROFILE
import re
from functools import lru_cache
from datetime import date

from Programs.Processing.fresh_jobhunt import now, date_status
from Programs.Review.job_review_core import value
from Programs.Legacy.kerala_job_matching_engine import SKILL_ALIASES, PROJECT_EVIDENCE
from Programs.Legacy.park_job_reinvestigation import TITLE_KEYWORDS, listed_title_match

RULE_VERSION = 'three-category-1.1'
PROFILE_VERSION = PROFILE['profile_version']
CATEGORIES = ('STRONG', 'POTENTIAL', 'RELATED', 'EXCLUDED')
RESUME = PROFILE['resume_skills']
OTHER = {'C': ['c'], 'C++': ['c++'], 'C#': ['c#', 'c sharp'], 'Java': ['java'], 'PHP': ['php'],
         'Go': ['golang', 'go'], 'Rust': ['rust'], 'Ruby': ['ruby'], 'Kotlin': ['kotlin'], 'Swift': ['swift'],
         'Dart': ['dart'], 'R': ['r'], 'Scala': ['scala'], '.NET': ['.net', 'dotnet', 'dot net'],
         'ASP.NET': ['asp.net'], 'Angular': ['angular', 'angularjs'], 'Vue': ['vue', 'vue.js', 'vuejs'],
         'Flutter': ['flutter'], 'React Native': ['react native'], 'Android': ['android'], 'iOS': ['ios'],
         'Unity': ['unity'], 'Unreal': ['unreal'], 'Django': ['django'], 'Flask': ['flask'], 'FastAPI': ['fastapi'],
         'Spring': ['spring', 'spring boot'], 'Laravel': ['laravel'], 'Rails': ['rails', 'ruby on rails'],
         'Odoo': ['odoo'], 'ABAP': ['abap'], 'Salesforce': ['salesforce', 'apex'], 'WordPress': ['wordpress'],
         'PL/SQL': ['pl/sql'], 'COBOL': ['cobol'], 'Elixir': ['elixir'], 'Haskell': ['haskell'],
         'Docker': ['docker'], 'Kubernetes': ['kubernetes', 'k8s'], 'Jenkins': ['jenkins'],
         'Terraform': ['terraform'], 'Azure': ['azure'], 'GCP': ['gcp', 'google cloud'],
         'Selenium': ['selenium'], 'Playwright': ['playwright'], 'Cypress': ['cypress'],
         'MySQL': ['mysql'], 'Oracle': ['oracle'], 'Redis': ['redis'], 'SQL Server': ['sql server'],
         'Power BI': ['power bi', 'powerbi'], 'Tableau': ['tableau'], 'SAP': ['sap'],
         'ServiceNow': ['servicenow'], 'Windows': ['windows'], 'Unix': ['unix'],
         'SIEM': ['siem'], 'Splunk': ['splunk'], 'TCP/IP': ['tcp/ip'], 'Spark': ['spark', 'pyspark'],
         'TensorFlow': ['tensorflow'], 'PyTorch': ['pytorch'], 'LLM': ['llm', 'llms'], 'ETL': ['etl'],
         'GraphQL': ['graphql'], 'Neon': ['neon'], 'JSX': ['jsx']}
ALIASES = {**RESUME, **OTHER}
CORE_MATCH = {'JavaScript', 'TypeScript', 'Python', 'React', 'Next.js', 'Node.js', 'Express.js', 'Astro', 'Svelte'}
STACK_MISMATCH = {'C','C++','C#','Java','PHP','Go','Rust','Ruby','Kotlin','Swift','Dart','R','Scala','.NET','ASP.NET',
                  'Angular','Vue','Flutter','Android','iOS','Unity','Unreal','Django','Spring','Laravel','Rails',
                  'Odoo','ABAP','Salesforce','COBOL','Elixir','Haskell'}
PROJECTS = {k:set(v) for k,v in PROFILE['projects'].items()}


def has(pattern, text):
    return bool(re.search(pattern, text, re.I))


@lru_cache(maxsize=16384)
def skills(text):
    found = set()
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            # Single-letter languages need exact case plus a language/programming context.
            if alias in ('c', 'r', 'go'):
                token = {'c': 'C', 'r': 'R', 'go': 'Go'}[alias]
                if re.search(r'(?<![\w+#])'+token+r'(?![\w+#])', text) and has(r'develop|program|language|engineer|coding|\bskills?\b', text):
                    found.add(canonical)
                continue
            if re.search(r'(?<![\w+#])'+re.escape(alias)+r'(?![\w+#])', text, re.I):
                found.add(canonical); break
    return frozenset(found)


def vacancy_lines(description):
    """Remove labelled company/promotional sections from evidence, not from stored descriptions."""
    lines = []; in_company = False
    for line in re.split(r'\n|(?<=[.!?])\s+(?=[A-Z])', description):
        line = line.strip()
        if not line:
            continue
        if has(r'^(about (us|the company|our company)|company (overview|profile)|who we are)\s*[:\-]?$', line):
            in_company = True; continue
        if has(r'^(job (description|overview)|brief description|responsibilities|key responsibilities|requirements|qualifications|preferred skills|role overview)', line):
            in_company = False
        if not in_company and not has(r'^(our company|we are a (leading|global)|we have been|established in|founded in)', line):
            lines.append(line)
    return lines


def experience(title, lines):
    evidence = []; ranges = []; preferred = False
    for original in [title] + lines:
        if has(r'^(preferred experience|nice.to.have|desirable|bonus)', original):
            preferred = True
        if has(r'^(required|mandatory|requirements|experience|qualifications|responsibilities)', original):
            preferred = False
        if preferred or has(r'\b(preferred|nice to have|bonus|optional)\b', original):
            continue
        if has(r'company.{0,35}\d+.{0,8}years|\d+.{0,8}years.{0,25}(industry leader|in business|company history)', original):
            continue
        normalized = original.replace('–','-').replace('—','-').replace('−','-')
        for word, number in [('zero','0'),('one','1'),('two','2'),('three','3'),('four','4'),('five','5'),('six','6'),('ten','10')]:
            normalized = re.sub(r'\b'+word+r'\b', number, normalized, flags=re.I)
        for match in re.finditer(r'(?<!\d)(\d+(?:\.\d+)?)\s*(?:(?:-|to)\s*(\d+(?:\.\d+)?))?\s*(\+)?\s*(years?|yrs?|months?)\b', normalized, re.I):
            if has(r'\b(duration|bond|contract|warranty|established|founded|age)\b', original) and not has(r'experience', original):
                continue
            lo = float(match[1]); hi = float(match[2]) if match[2] else None if match[3] else lo
            if match[4].lower().startswith('month'):
                lo /= 12; hi = hi/12 if hi is not None else None
            ranges.append({'minimum':lo, 'maximum':hi, 'source':original})
            evidence.append(original)
    joined = title+'\n'+'\n'.join(lines)
    senior = has(r'\b(senior|sr\.?|lead|principal|architect|head|manager)\b', title)
    fresher = has(r'\bfreshers?\b|no (prior |previous )?experience (required|needed)', joined)
    if has(r'freshers? (?:are )?not|no freshers|not (?:open|suitable|eligible).{0,15}freshers', joined):
        fresher = False; senior = True
    internship = has(r'\bintern(?:ship)?\b', title) or has(r'(employment|job) type\s*:\s*intern', joined)
    trainee = has(r'\b(trainee|graduate)\b', title)
    junior = has(r'\b(junior|jr\.?|entry.level|early.career|associate)\b', title)
    minimum = max((r['minimum'] for r in ranges), default=None)
    finite = [r['maximum'] for r in ranges if r['maximum'] is not None]
    maximum = max(finite) if finite else None
    duration_ok = bool(ranges) and all(r['minimum'] <= 2 and (r['maximum'] is None or r['maximum'] <= 2) for r in ranges)
    early = not senior and (duration_ok or (not ranges and (fresher or internship or trainee or junior)))
    rank = 0 if fresher or (minimum == maximum == 0) else 1 if duration_ok and maximum is not None and maximum <= 1 else 2 if duration_ok and maximum is not None and maximum <= 2 else 3 if internship else 4 if trainee else 5 if junior else 6
    career = [line for line in [title]+lines if has(r'freshers?|intern(?:ship)?|trainee|graduate|junior|entry.level|early.career',line)]
    return dict(minimum_years=minimum, maximum_years=maximum, ranges=ranges, early_career=early,
                senior_title=senior, rank=rank, evidence=list(dict.fromkeys(evidence+career)),
                level='EARLY_CAREER' if early else 'EXPERIENCED' if senior or ranges else 'UNSPECIFIED')


DEV_ACTION = r'\b(develop|build|implement|design|write|code|program|maintain|create|architect|engineer)\w*\b.{0,95}\b(software|applications?|web|apis?|backend|front.end|platforms?|microservices|pipelines?|models?|firmware|drivers?|games?|code|services|interfaces|integrations?|stored procedures)\b'
PRODUCT_ACTION = r'\b(build|develop|implement|design)\w*\b.{0,60}(software platforms?|developer (tools|tooling)|automation (products?|software)|platform software|software products?)'


def development_duty(line):
    line=re.sub(r'^[\s\W\d_]+','',line)
    if not has(r'^(?:(?:you will|responsible for|ability to|hands.on experience (?:in|with))\s+)?(?:develop|build|implement|design|write|cod(?:e|ing)|program|maintain|create|architect|engineer)\w*\b',line):
        return False
    if has(r'\b(sales|talent|recruitment|training materials?|curriculum|students|spatial models?|physical|hardware|PCB|mood boards?|business models?)\b',line):
        return False
    target=r'\b(software|applications?|web|apis?|backend|front.end|microservices|firmware|drivers?|games?|code|stored procedures|REST endpoints)\b|(?:data|ETL|ELT|processing) pipelines?|(?:AI|ML|machine learning) models?|developer (?:tools|platforms)|software platforms'
    return has(target,line)


def classify_job(job, reference=None):
    j = dict(job); title = j.get('job_title') or ''; description = j.get('job_description') or ''
    lines = vacancy_lines(description); text = '\n'.join(lines)
    duties = [line for line in lines if development_duty(line)]
    it_context = has(r'\b(software|applications?|systems?|cloud|linux|windows|database|network|cyber|security|IT|ERP|SAP|technical support|helpdesk)\b', text)
    non_it = has(r'\b(sales|pre.?sales|marketing|telemarketing|SEO|AEO|GEO|growth hacker|recruit\w*|talent acquisition|HR|human resources|accountant|accounting|finance manager|head of finance|payroll|taxation|tele.?call\w*|business develop\w*|medical cod\w*|medical underwriter|insurance (auditor|verification|agent)|content (writer|creator|strategist|specialist)|digital content|social media|graphic design\w*|brand designer|video\w*|mechanical|civil|electrical|BIM|steel detail\w*|CAD/CAE|interior|facade|tekla|conceptual designer|concept modeller|objects & experiences|psychologist|psychometrics|occupational health|dropshipping|casino|global partnerships|market research|management trainee|client relationship|customer relationship|merchandis\w*|logistics|counsellor|procurement|model for|casting call)\b', title)
    hardware_title = has(r'\b(hardware|electronics|PCB|electrical maintenance)\b', title)
    software_exception = has(r'\b(embedded software|firmware|device drivers?|kernel|AOSP|BSP)\b', title) and bool(duties)
    hardware_primary = hardware_title and not software_exception
    hardware_duties = [l for l in lines if has(r'\b(repair|install|maintain|assemble)\w*.{0,40}(hardware|physical equipment|circuit boards|electrical equipment)', l)]
    if hardware_duties and not duties and not has(r'\b(software|operating system|linux|windows)\b', text):
        hardware_primary = True
    physical_lines=[l for l in lines if has(r'\b(PCB|circuit boards?|oscilloscope|fabrication|part drawings?|assemblies|SolidWorks|AutoCAD|BIM|fa[çc]ade)\b',l)]
    if len(physical_lines)>=2 and not software_exception and not has(r'\b(software|developer|programmer|firmware)\b',title):
        hardware_primary=True
    qa = has(r'\b(QA|SDET|test(?:ing|er)?|test automation|quality assurance)\b', title)
    operations = has(r'\b(support|helpdesk|service desk|administrat\w*|DBA|DevOps|SRE|site reliability|cloud operations|infrastructure|network|SOC|security operations|system operations|platform operations|deployment|build and release)\b',title)
    training = has(r'\b(trainer|instructor|teacher)\b',title)
    if has(r'program fee\s*:\s*fee applicable|paid training (course|program)|training fee',text):non_it=True
    development_title = has(r'\b(developer|programmer|software engineer|software development|software engineering|front.?end|back.?end|full.?stack|MERN|MEAN|application engineer|developer tools)\b', title)
    special = has(r'\b(data engineer|ML engineer|AI.{0,4}(engineer|lead)|machine learning engineer|embedded|firmware|Android|iOS|game|database developer|SQL developer|technical (lead|architect)|solution architect)\b', title)
    product_work = any(has(PRODUCT_ACTION,line) for line in lines)
    development = (development_title or bool(duties) or (special and bool(skills(text)&(CORE_MATCH|STACK_MISMATCH|{'SQL','ETL','Spark','TensorFlow','PyTorch'}))))
    if qa or training or (operations and not product_work and not development_title):
        development = False
    nondev_title=has(r'\b((?:UI.?UX|UX|web|product) design(?:er)?|UI.?UX artist|data analy\w*|BI analyst|business analyst|security.{0,40}analyst|project (?:manager|coordinator|specialist)|program manager|product (?:manager|coordinator)|assistant manager|manager\s*-?\s*IT)\b',title)
    if nondev_title and not has(r'\bdeveloper\b',title):development=False
    family = 'Software development' if development else None
    if qa: family = 'Software testing and QA'
    elif training and it_context: family = 'Technical IT training'
    elif has(r'\b(database administrat|DBA|database operations|database support)',title): family = 'Database administration'
    elif has(r'\b(data analyst|BI analyst|business intelligence|data operations|Power BI)\b',title): family = 'Data analysis and BI'
    elif has(r'\b(SOC|cyber|security|information security)\b',title): family = 'Cybersecurity and security operations'
    elif operations and (has(r'\b(technical|IT|application|software|product|cloud|linux|windows|server|database|network|infrastructure|DevOps|SRE|administrator|DBA|service desk|helpdesk|site reliability|build and release)\b',title) or has(r'\b(troubleshoot|configure|administer)\w*.{0,50}(software|applications?|servers?|databases?|operating systems?)\b',text)):
        family = 'IT support, systems and infrastructure operations'
    elif has(r'\b(IT|technical|systems?|application)\s+(analyst|operations|implementation|configuration)|\b(software (implementation|configuration)|ServiceNow|SAP|Odoo functional|UI.?UX|UX designer|technical writer)\b',title): family = 'IT analysis, implementation and software services'
    elif it_context and has(r'\b(business analyst|project (manager|coordinator)|technical (project|program) manager|implementation|system engineer|product (coordinator|consultant)|R&D engineer|technical consultant)\b',title): family = 'IT analysis, implementation and software services'
    elif nondev_title and it_context:family='IT analysis, implementation and software services'
    related = bool(family and family != 'Software development')
    if development: family = 'Software development'
    if special and development: family = 'Specialized software and data development'
    if not (development or related) and not (non_it or hardware_primary):
        # Contextual operational responsibilities can identify unfamiliar IT titles.
        if has(r'\b(administer|troubleshoot|monitor|configure|audit)\w*.{0,50}(software|applications?|linux|windows|servers?|cloud|networks?|databases?|IT systems?)\b', text):
            related=True; family='IT operations and application support'
    required_lines=[];preferred_lines=[];section='required'
    for line in lines:
        if has(r'^(preferred skills|preferred qualifications|nice to have|bonus)',line): section='preferred'
        elif has(r'^(required|requirements|responsibilities|qualifications|mandatory|key skills)',line): section='required'
        (preferred_lines if section=='preferred' or has(r'\b(preferred|nice to have|bonus|optional)\b',line) else required_lines).append(line)
    required = skills('\n'.join(required_lines)+'\n'+value(j.get('required_skills')))
    preferred = skills('\n'.join(preferred_lines)+'\n'+value(j.get('preferred_skills')))-required
    matched = (required|preferred) & set(RESUME); missing = required-set(RESUME)
    title_stack = skills(title)&STACK_MISMATCH
    tech_fit = bool(matched&CORE_MATCH or {'HTML','CSS'}<=matched) and not title_stack and not (missing&STACK_MISMATCH)
    exp=experience(title,lines)
    information_gaps=[]
    if not description.strip(): information_gaps.append('Job description unavailable; title-only role identification')
    if exp['level']=='UNSPECIFIED': information_gaps.append('Experience unspecified; not assumed to be zero')
    if not required and not preferred: information_gaps.append('No specific technical requirements established')
    enough = len(description.strip()) >= 40 and bool(required|preferred) and j.get('description_status') not in ('FETCH_FAILED','PAGE_NOT_FOUND','ACCESS_RESTRICTED')
    if hardware_primary or non_it:
        category='EXCLUDED';reason='Primarily hardware/electronics or non-IT work, based on role and responsibilities.'
    elif development:
        category='STRONG' if tech_fit and exp['early_career'] and enough else 'POTENTIAL'
        reason='Software development with demonstrated resume overlap and explicit early-career evidence.' if category=='STRONG' else 'Genuine software/programming opportunity; STRONG technical and early-career conditions are not all established.'
    elif related:
        category='RELATED';reason='Relevant non-development IT work: '+str(family)+'.'
    else:
        category='EXCLUDED';reason='Insufficient evidence of primary software development or relevant IT operations.'
        information_gaps.append('Ambiguous role scope; retained for internal classification audit')
    assert category in CATEGORIES
    projects=[{'project':p,'supported_skills':sorted((required|preferred)&ss)} for p,ss in PROJECTS.items() if (required|preferred)&ss]
    evidence=dict(reason=reason,role_family=family,development_role=development and category!='EXCLUDED',
        title_dictionary_hits=listed_title_match(title),dictionary_size=len(TITLE_KEYWORDS),
        development_responsibilities=duties,technical_requirement_excerpts=[l for l in required_lines if skills(l)],
        preferred_excerpts=[l for l in preferred_lines if skills(l)],resume_matched_skills=sorted(matched),
        resume_matched_required_skills=sorted(required&set(RESUME)),resume_matched_preferred_skills=sorted(preferred&set(RESUME)),
        missing_required_skills=sorted(missing),detected_required_skills=sorted(required),detected_preferred_skills=sorted(preferred),
        experience=exp,project_evidence=projects,legacy_project_evidence=PROJECT_EVIDENCE,
        technical_fit=tech_fit,information_gaps=information_gaps,
        eligibility_note='Personal projects are not professional employment. Employer education and other eligibility conditions require verification.')
    technical_duties=[l for l in lines if has(r'^(?:[\W\d_]*)(?:test|verify|troubleshoot|support|administer|monitor|configure|analy[sz]e|secure|audit|deploy|maintain|implement)\w*\b',l)]
    education=[l for l in lines if has(r'\b(degree|bachelor|master|B\.?Tech|MCA|BCA|BSc|B\.Sc|qualification|backlogs|arrears)\b',l)]
    evidence['technical_responsibility_excerpts']=technical_duties
    state,_=date_status(j.get('posted_date'),j.get('application_deadline'),reference or now().date(),
                       closed=has(r'applications? (?:are |is )?closed|vacancy (?:is )?closed',description))
    employment=j.get('employment_type')
    m=re.search(r'(?im)^(?:employment|job) type\s*:\s*([^\n]+)',description)
    if m: employment=m[1].strip()
    elif has(r'\bintern(?:ship)?\b',title): employment='Internship (explicit in title)'
    j.update(category=category,match_category=category.title(),priority_category='PRIORITY' if category in ('STRONG','POTENTIAL') else 'NON_PRIORITY' if category=='RELATED' else 'EXCLUDED',
        classification_rule_version=RULE_VERSION,resume_profile_version=PROFILE_VERSION,classified_at=now().isoformat(),
        classification_evidence=evidence,classification_reason=reason,classification_confidence='LOW' if not description.strip() or not family else 'MEDIUM',
        matching_evidence=reason+'\nMatched resume skills: '+(', '.join(sorted(matched)) or 'None established')+'\nCareer-level evidence: '+('; '.join(exp['evidence']) or 'Not specified')+'\n'+evidence['eligibility_note'],
        resume_matched_skills=sorted(matched),missing_required_skills=sorted(missing),
        detected_required_skills=sorted(required),detected_preferred_skills=sorted(preferred),
        experience_analysis=exp,employment_type=employment,vacancy_status=state,role_family=family,
        detected_education_requirements=education,information_gaps=information_gaps,match_score=None)
    return j


def eligible(job, active=True, reference=None):
    if not active or job.get('category') not in CATEGORIES[:3] or job.get('collection_status')=='INACTIVE':
        return False
    state,_=date_status(job.get('posted_date'),job.get('application_deadline'),reference or now().date(),closed=job.get('vacancy_status')=='CLOSED')
    return state not in ('CLOSED','EXPIRED')


def report_order(job):
    return (job.get('experience_analysis',{}).get('rank',9) if job.get('category')=='STRONG' else 0,
            {'INITIAL':0,'NEW':1,'UPDATED':2,'CATEGORY_CHANGED':3,'REPOSTED':4}.get(job.get('event_type'),5),job['key'])

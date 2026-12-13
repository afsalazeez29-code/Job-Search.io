"""Automatic opportunity reports, Unicode fallback fonts and independent PDF validation."""
from Programs.paths import ROOT as PROJECT_ROOT, data_path
import hashlib
import re
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from pypdf import PdfReader
import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase import ttfonts
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle

from Programs.Review.job_review_core import value
from Programs.Reports.job_review_pdf import valid_url
from Programs.Lifecycle.jhlc_model import order, normalized_details
from Programs.Classification.jhlc_classifier import report_order, CATEGORIES as FINAL_CATEGORIES

HEADER = 'JHLC | Developer opportunities'
FIELDS = [('Company', 'company_name'), ('Job role', 'job_title'), ('Job ID', 'job_id'), ('Location', 'location'),
          ('Source park', 'source_park'), ('Match category', 'match_category'), ('Priority', 'priority_category'),
          ('Event', 'event_type'), ('Posted date', 'posted_date'), ('Updated date', 'updated_date'),
          ('Application deadline', 'application_deadline'), ('Vacancy status', 'vacancy_status')]
SECTIONS = [('FULL JOB DESCRIPTION', 'job_description'), ('REQUIRED SKILLS', 'required_skills'),
            ('RESPONSIBILITIES', 'responsibilities'), ('EDUCATION', 'education_requirement'),
            ('ELIGIBILITY', 'eligibility'), ('EXPERIENCE REQUIREMENTS', 'experience_requirement'),
            ('MATCHING EVIDENCE', 'matching_evidence')]

CATEGORY_SECTIONS = [('FULL JOB DESCRIPTION','job_description'),('REQUIRED TECHNICAL SKILLS','detected_required_skills'),
    ('PREFERRED SKILLS','detected_preferred_skills'),('DEVELOPMENT / IT RESPONSIBILITIES','report_responsibilities'),
    ('EDUCATION AND QUALIFICATIONS','report_education'),('EXPERIENCE REQUIREMENT','report_experience'),
    ('CLASSIFICATION REASON','classification_reason'),('RESUME-MATCHED SKILLS','resume_matched_skills'),
    ('ADDITIONAL REQUIRED SKILLS','missing_required_skills'),('MATCHING EVIDENCE','matching_evidence'),
    ('SUPPORTED PROJECT EVIDENCE','report_project_evidence'),
    ('INFORMATION GAPS','information_gaps')]


def reference_label(key):
    """Keep machine identities intact while fitting long URL fallbacks on the report page."""
    key = str(key or '')
    if len(key) <= 64:
        return key
    portal = key.split(':', 1)[0] or 'job'
    kind = 'url' if f'{portal}:url:' in key else 'ref'
    return f'{portal}:{kind}:{hashlib.sha256(key.encode("utf8")).hexdigest()[:16]}'


def presentation(job,meta):
    j=normalized_details(job)
    if meta.get('category'):
        ev=j.get('classification_evidence',{})
        j['report_experience']=j.get('experience_analysis',{}).get('evidence') or j.get('experience_requirement')
        j['report_responsibilities']=(ev.get('development_responsibilities') if j.get('category')!='RELATED' else ev.get('technical_responsibility_excerpts')) or j.get('responsibilities')
        j['report_education']=j.get('detected_education_requirements') or j.get('education_requirement')
        j['report_project_evidence']=[p['project']+': '+', '.join(p['supported_skills'])+' (personal project evidence, not employment)' for p in ev.get('project_evidence',[])]
        j['report_status']='DETAIL UNVERIFIED - saved information retained' if j.get('detail_retry_needed') else j.get('vacancy_status')
        j['report_lifecycle']=j.get('event_type')
    return j


def fields_for(meta):
    if not meta.get('category'):return FIELDS
    return [('Company','company_name'),('Job title','job_title'),('Job ID','job_id'),('Source park','source_park'),
            ('Location','location'),('Category','category'),('Employment type','employment_type'),
            ('Posted date','posted_date'),('Updated date','updated_date'),('Deadline','application_deadline'),
            ('Vacancy verification','report_status'),('Lifecycle event','report_lifecycle'),('Job family','role_family')]


def cover_lines(jobs, meta):
    result = [f'Run ID: {meta["run_id"]}', f'Generated: {meta["started_at"]}',
              f'Report type: {meta["run_type"]}', f'Total Opportunities: {len(jobs)}']
    if meta.get('category'):
        result=[f'Category: {meta["category"]}',f'Run ID: {meta["run_id"]}',f'Generated: {meta["started_at"]}',
                f'Report type: {meta["report_type"]}',f'Total Opportunities: {len(jobs)}']
        if meta.get('source_park'):result.append('Source park: '+meta['source_park'])
        for field,labels in [('source_park',[meta['source_park']] if meta.get('source_park') else ['technopark','infopark']),('event_type',['INITIAL','NEW','UPDATED','CATEGORY_CHANGED','REPOSTED'])]:
            counts=Counter(j.get(field) for j in jobs)
            result.extend(f'{label}: {counts[label]}' for label in labels)
        for portal,source in meta.get('source_coverage',{}).items():
            result.append(f'{portal} listings: {source.get("collection_status","Not specified")} | Detail coverage: {source.get("detail_status","Not specified")}')
        return result
    for field, labels in [('source_park', ['technopark', 'infopark']), ('match_category', ['Strong', 'Potential', 'Related']),
                          ('priority_category', ['PRIORITY', 'NON_PRIORITY']), ('event_type', ['NEW', 'UPDATED', 'REPOSTED'])]:
        c = Counter(j[field] for j in jobs)
        result.extend(f'{label}: {c[label]}' for label in labels)
    return result


def validate(path, jobs, starts, meta):
    jobs = [presentation(j,meta) for j in jobs]
    reader = PdfReader(path)
    raw = [p.extract_text() or '' for p in reader.pages]
    errors = []
    if not jobs or len(set(j['key'] for j in jobs)) != len(jobs):
        errors.append('Empty report or duplicate identity')
    sorting=report_order if meta.get('category') else order
    if jobs != sorted(jobs, key=sorting) or any(j['match_category'] not in ('Strong', 'Potential', 'Related') for j in jobs):
        errors.append('Invalid positive selection or priority order')
    if meta.get('category') and (meta['category'] not in FINAL_CATEGORIES[:3] or any(j.get('category')!=meta['category'] for j in jobs)):
        errors.append('Mixed or invalid category report')
    if meta.get('source_park') and any(j.get('source_park')!=meta['source_park'] for j in jobs):
        errors.append('Mixed portal report')
    # Zero-width word-break/join controls are layout whitespace, not visible source words.
    # ReportLab may discard them during line wrapping; retain them in stored source text.
    compact = lambda s: re.sub(r'[\s\u200b\u2060\ufeff]+', '', value(s))
    for line in cover_lines(jobs, meta):
        if compact(line) not in compact(raw[0]):
            errors.append('Cover mismatch: ' + line)
    texts = []
    for index, text in enumerate(raw, 1):
        if f'Page {index}' not in text:
            errors.append(f'Missing page number {index}')
        # Remove only exact generated furniture, preserving source text elsewhere.
        header='JHLC | '+meta['category']+' opportunities' if meta.get('category') else HEADER
        text = text.replace(header, '').replace(f'Page {index}\n', '')
        text = re.sub(r'Job reference: [^\n]*\n', '', text)
        texts.append(text)
    embedded = set()
    for i, job in enumerate(jobs):
        start = starts[job['key']]
        end = starts[jobs[i+1]['key']]-1 if i+1 < len(jobs) else len(raw)
        chunk = '\n'.join(texts[start-1:end])
        if 'Reference: ' + reference_label(job['key']) not in texts[start-1]:
            errors.append('Missing starting reference ' + job['key'])
        if compact(job.get('job_description')) not in compact(chunk):
            errors.append('Description text incomplete: ' + job['key'])
        for label, field in fields_for(meta):
            if compact(value(job.get(field)) or ('Not specified' if meta.get('category') else 'Not provided')) not in compact(chunk):
                errors.append('Missing ' + field + ': ' + job['key'])
        if meta.get('category'):
            for _,field in CATEGORY_SECTIONS:
                content=value(job.get(field))
                if content and compact(content) not in compact(chunk):errors.append('Incomplete '+field+': '+job['key'])
        links = {str(a.get_object().get('/A', {}).get('/URI', '')) for p in reader.pages[start-1:end] for a in p.get('/Annots', [])}
        embedded.update(links)
        for field in ('application_url', 'official_source_url'):
            url = job.get(field)
            if valid_url(url) and url not in links:
                errors.append('Missing clickable source link: ' + job['key'])
    if len(set(starts.values())) != len(jobs) or len(reader.pages) < len(jobs)+1:
        errors.append('Jobs do not have independent start pages')
    for p in reader.pages:
        if abs(float(p.mediabox.width)-A4[0]) > 1 or abs(float(p.mediabox.height)-A4[1]) > 1:
            errors.append('Invalid page size')
    with pymupdf.open(path) as document:
        for index, page in enumerate(document, 1):
            for word in page.get_text('words'):
                if word[0] < 40 or word[2] > 555 or word[1] < 16 or word[3] > 823:
                    errors.append(f'Text outside safe page bounds on page {index}: {word[4]}')
    if errors:
        raise ValueError('; '.join(errors))
    return dict(passed=True, page_count=len(reader.pages), job_count=len(jobs), job_start_pages=starts,
                description_text_complete=True, priority_order_verified=True, cover_statistics_verified=True,
                hyperlink_count=len(embedded), url_reachability='NOT_CHECKED',
                source_urls_present=sum(bool(j.get('official_source_url')) for j in jobs),
                application_urls_present=sum(bool(j.get('application_url')) for j in jobs),
                page_text_bounds_verified=True,
                visual_layout='Automated page bounds passed; rendered appearance requires visual inspection')


def render_pdf(path, jobs, meta):
    if not jobs:
        raise ValueError('Empty PDFs are not generated')
    jobs = sorted((presentation(j,meta) for j in jobs), key=report_order if meta.get('category') else order)
    missing='Not specified' if meta.get('category') else 'Not provided'
    fonts = [('JHArial', 'arial.ttf'), ('JHBold', 'arialbd.ttf'), ('JHSymbols', 'seguisym.ttf'),
             ('JHEmoji', 'seguiemj.ttf'), ('JHWordSymbol', 'symbol.ttf'), ('JHWing', 'wingding.ttf')]
    for name, filename in fonts:
        pdfmetrics.registerFont(TTFont(name, str(Path('C:/Windows/Fonts') / filename)))
    glyphs = {n: pdfmetrics.getFont(n).face.charToGlyph for n, _ in fonts}
    used_fallbacks = set()

    def markup(text, bold=False):
        default = 'JHBold' if bold else 'JHArial'
        chunks = []; current = default; chars = []
        # A leading BOM from scraped HTML is an encoding marker, not visible content.
        for char in (value(text) or missing).replace('\ufeff', ''):
            font = 'JHWing' if ord(char) == 0xf0a7 else 'JHWordSymbol' if ord(char) == 0xf0b7 else next(
                (n for n in [default, 'JHSymbols', 'JHEmoji'] if char.isspace() or ord(char) in glyphs[n]), None)
            if font is None:
                raise ValueError(f'No installed PDF glyph for U+{ord(char):04X}')
            if font != default:
                used_fallbacks.add(font)
            if font != current:
                chunks.append('<font name='+quoteattr(current)+'>'+escape(''.join(chars))+'</font>')
                chars = []; current = font
            chars.append(char)
        chunks.append('<font name='+quoteattr(current)+'>'+escape(''.join(chars))+'</font>')
        return ''.join(chunks).replace('\n', '<br/>')

    body = ParagraphStyle('body', fontName='JHArial', fontSize=10, leading=14, spaceAfter=6, splitLongWords=True)
    heading = ParagraphStyle('heading', parent=body, fontName='JHBold', fontSize=13, leading=18, spaceBefore=11, keepWithNext=True)
    title = ParagraphStyle('title', parent=heading, fontSize=27, leading=33)
    small = ParagraphStyle('small', parent=body, fontSize=9, leading=12)

    def para(text, style=body):
        return Paragraph(markup(text, style is heading or style is title), style)

    starts = {}
    class Doc(SimpleDocTemplate):
        current_job = None
        def afterFlowable(self, flow):
            if hasattr(flow, 'job_key'):
                starts[flow.job_key] = self.page
                self.current_job = flow.job_key
        def afterPage(self):
            if self.current_job:
                self.canv.setFont('JHArial', 8)
                self.canv.drawString(42, 25, 'Job reference: ' + reference_label(self.current_job))

    def furniture(canvas, doc):
        canvas.setFont('JHArial', 8)
        canvas.drawString(42, 815, 'JHLC | '+meta['category']+' opportunities' if meta.get('category') else HEADER)
        canvas.drawRightString(553, 25, f'Page {doc.page}')

    report_title={'STRONG':'STRONG DEVELOPMENT JOBS','POTENTIAL':'POTENTIAL DEVELOPMENT JOBS','RELATED':'RELATED IT JOBS'}.get(meta.get('category'),'JOBHUNT - DEVELOPER OPPORTUNITIES')
    story = [Spacer(1, 35), para(report_title, title), para('JHLC | Job Opportunity Report', heading),
             para((meta['source_park'].title() if meta.get('source_park') else 'Technopark + Infopark')+' | Kerala, India'), Spacer(1, 15)]
    story.extend(para(line) for line in cover_lines(jobs, meta))
    reading='This report contains one exclusive category. Strong opportunities are ordered by documented early-career level; event labels distinguish initial, new, updated, category-changed and reposted records.' if meta.get('category') else 'Reading order: Strong, Potential, then Related. Event sections within each category distinguish NEW, UPDATED and REPOSTED opportunities.'
    story.extend([Spacer(1, 10), para(reading, small),
                  para('Matching indicates relevance, not confirmed eligibility. Requirements and full descriptions are retained. Vacancy status reflects the saved observation; application link reachability has not been verified.', small)])
    for index, job in enumerate(jobs, 1):
        story.append(PageBreak())
        event_label = f'{job["event_type"]} | {job["category"]}' if meta.get('category') else f'{job["event_type"]} {job["priority_category"].replace("_", "-")} | {job["match_category"]}'
        h = para(event_label, heading); h.job_key = job['key']; story.append(h)
        story.extend([para(f'JOB #{index} - {job["job_title"]}', heading),
                      para('Reference: '+reference_label(job['key']), small)])
        table = Table([[para(label, small), para(job.get(field), small)] for label, field in fields_for(meta)],
                      colWidths=[115, 396], hAlign='LEFT')
        table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LINEBELOW', (0, 0), (-1, -1), .25, '#DDDDDD'),
                                   ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 6)]))
        story.append(table)
        for label, field in (CATEGORY_SECTIONS if meta.get('category') else SECTIONS):
            story.append(para(label, heading))
            story.extend(para(line) if line.strip() else Spacer(1, 6)
                         for line in (value(job.get(field)).splitlines() or [missing]))
        story.append(para('APPLICATION DETAILS', heading))
        for label, field in [('Application URL', 'application_url'), ('Official vacancy URL', 'official_source_url')]:
            url = job.get(field); story.append(para(label, small))
            if valid_url(url):
                story.append(Paragraph('<link href='+quoteattr(url)+' color="#174A70">'+markup(url)+'</link>', body))
            else:
                story.append(para(url))
        story.append(para('Contact information: ' + (value(job.get('contact_information')) or missing)))
    path.parent.mkdir(parents=True, exist_ok=True)
    # ReportLab 5.1 emits non-BMP codepoints as invalid five-digit PDF hex strings.
    # ToUnicode destinations require UTF-16BE surrogate pairs. Scope the correction
    # to this build, retaining original glyphs and the exact source Unicode text.
    original_cmap = ttfonts.makeToUnicodeCMap
    def unicode_cmap(fontname, subset):
        cmap = original_cmap(fontname, subset)
        return re.sub(r'(<[0-9A-F]+> )<([0-9A-F]{5,6})>',
                      lambda m: m[1]+'<'+chr(int(m[2],16)).encode('utf-16-be').hex().upper()+'>', cmap)
    try:
        ttfonts.makeToUnicodeCMap = unicode_cmap
        Doc(str(path), pagesize=A4, leftMargin=42, rightMargin=42, topMargin=50, bottomMargin=45,
            title='JobHunt Lifecycle Developer Opportunities').build(story, onFirstPage=furniture, onLaterPages=furniture)
    finally:
        ttfonts.makeToUnicodeCMap = original_cmap
    result = validate(path, jobs, starts, meta)
    result['fallback_fonts_used'] = sorted(used_fallbacks)
    return result

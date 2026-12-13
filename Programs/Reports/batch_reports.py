"""Portal-only workbook/data companions, validated before the PDF ledger commits."""
import csv
import json
from pathlib import Path
from openpyxl import Workbook,load_workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
from Programs.Review.job_review_core import save,value
from Programs.Reports.jhlc_pdf import render_pdf

FIELDS=['key','source_park','job_id','company_name','job_title','category','event_type','vacancy_status',
        'detail_retry_needed','application_deadline','posted_date','last_seen_at','detail_checked_at',
        'official_source_url','application_url','classification_reason','resume_matched_skills',
        'missing_required_skills','information_gaps','job_description']


def export_dataset(folder,name,jobs,metadata):
    folder=Path(folder)
    json_path=folder/'Data/JSON'/(name+'.json');csv_path=folder/'Data/CSV'/(name+'.csv')
    save(json_path,{'metadata':metadata,'jobs':jobs})
    csv_path.parent.mkdir(parents=True,exist_ok=True)
    temp=csv_path.with_suffix('.pending.csv')
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader()
        for j in jobs:
            row={k:value(j.get(k)) for k in FIELDS}
            # Spreadsheet apps must not interpret scraped text as executable formulas.
            row={k:"'"+v if v.startswith(('=','+','-','@')) else v for k,v in row.items()}
            writer.writerow(row)
    temp.replace(csv_path)
    assert len(json.loads(json_path.read_text(encoding='utf8'))['jobs'])==len(jobs)
    with csv_path.open(encoding='utf-8-sig',newline='') as f:assert len(list(csv.DictReader(f)))==len(jobs)
    return [json_path,csv_path]


def export_workbook(folder,name,jobs,metadata):
    path=Path(folder)/'Documents/Excel'/(name+'.xlsx');path.parent.mkdir(parents=True,exist_ok=True)
    w=Workbook();s=w.active;s.title='Jobs';s.append(FIELDS)
    for j in jobs:
        s.append([value(j.get(k))[:32767] for k in FIELDS])
        for cell in s[s.max_row]:cell.data_type='s';cell.alignment=Alignment(wrap_text=True,vertical='top')
        for field in ['official_source_url','application_url']:
            url=j.get(field)
            if isinstance(url,str) and url.startswith(('https://','http://','mailto:')):
                s.cell(s.max_row,FIELDS.index(field)+1).hyperlink=url
    for cell in s[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='263548')
    for index,field in enumerate(FIELDS,1):s.column_dimensions[get_column_letter(index)].width=65 if field=='job_description' else 28
    s.freeze_panes='A2';s.auto_filter.ref=s.dimensions
    info=w.create_sheet('Batch Info');info.append(['Field','Value'])
    for key,val in metadata.items():info.append([key,value(val)])
    info.append(['Description note','Excel cells have a 32767-character limit. JSON and PDFs retain full descriptions.'])
    for row in info:
        for cell in row:cell.data_type='s'
    info.column_dimensions['A'].width=28;info.column_dimensions['B'].width=100
    temp=path.with_suffix('.pending.xlsx');w.save(temp);w.close()
    check=load_workbook(temp,read_only=True)
    assert check['Jobs'].max_row-1==len(jobs)
    assert [r[0] for r in check['Jobs'].iter_rows(min_row=2,values_only=True)]==[j['key'] for j in jobs]
    check.close();temp.replace(path)
    return path


def render_batch_pdf(path,jobs,meta):
    if meta.get('source_park'):
        if any(j['source_park']!=meta['source_park'] for j in jobs):raise ValueError('Mixed portal report')
        folder=Path(meta['batch_folder']);name=path.name.removesuffix('.pending.pdf')
        export_dataset(folder,name,jobs,meta)
        export_workbook(folder,name,jobs,meta)
    return render_pdf(path,jobs,meta)

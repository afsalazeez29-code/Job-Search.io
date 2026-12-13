"""Reconcile the job-search API with the independent public job-crawl listing."""
import json
import re
from urllib.parse import urljoin,urlsplit,parse_qs
from bs4 import BeautifulSoup
from Programs.Collectors.Technopark.technopark_job_collector import TechnoparkCollector,deduplicate_records,compute_status
from Programs.Collectors.public_http import PublicSession

SEARCH='https://technopark.in/job-search'
CRAWL='https://technopark.in/job-crawl'


def parse_crawl(html,url=CRAWL):
    soup=BeautifulSoup(html,'html.parser');jobs={};conflicts=[];duplicates=0
    for a in soup.select('a[href]'):
        target=urljoin(url,a['href']);p=urlsplit(target)
        match=re.fullmatch(r'/job-details/(\d+)/?',p.path)
        if p.scheme!='https' or p.hostname!='technopark.in' or not match:continue
        jid=str(int(match[1]));title=a.get_text(' ',strip=True)
        if not title:continue
        record={'id':jid,'job_title':title,'job_details_url':'https://technopark.in/job-details/'+jid}
        if jid in jobs:
            duplicates+=1
            if jobs[jid]['job_title']!=title:conflicts.append({'id':jid,'titles':[jobs[jid]['job_title'],title]})
        else:jobs[jid]=record
    pages=set()
    for a in soup.select('.pagination a[href], a[rel="next"]'):
        target=urljoin(url,a['href']);p=urlsplit(target);qs=parse_qs(p.query)
        if p.scheme!='https' or p.hostname!='technopark.in' or p.path!='/job-crawl':
            raise ValueError('Unexpected crawl pagination URL: '+target)
        if not re.fullmatch(r'[1-9]\d*',qs.get('page',[''])[0]):raise ValueError('Invalid crawl page number')
        pages.add(target)
    if not jobs:raise ValueError('No recognized crawl job links; empty/changed page is not complete coverage')
    return list(jobs.values()),sorted(pages),duplicates,conflicts


def detail_listing(html,record):
    soup=BeautifulSoup(html,'html.parser');result=dict(record)
    heading=soup.find('h1')
    if heading:
        result['job_title']=heading.get_text(' ',strip=True)
        company=heading.find_next('a',href=re.compile(r'/compan(?:y|ies)[-/]'))
        if company:result['company']={'company':company.get_text(' ',strip=True)}
    lines=list(soup.stripped_strings)
    for label,field in [('Closing Date','closing_date'),('Job Published','posted_date')]:
        if label in lines:
            index=lines.index(label)
            if index+1<len(lines):result[field]=lines[index+1]
    return result


def discover(stage,run_id,delay=0.5,session=None,collector_factory=TechnoparkCollector):
    stage.mkdir(parents=True,exist_ok=True)
    session=session or PublicSession(delay)
    coverage={};errors=[];warnings=[];api=[];crawl=[];conflicts=[];duplicates=0
    try:
        try:
            response=session.get(SEARCH);response.raise_for_status()
            soup=BeautifulSoup(response.text,'html.parser')
            if not soup.find(['html','body']) or 'search' not in soup.get_text(' ',strip=True).lower():
                raise ValueError('Unrecognized job-search page')
            (stage/'job-search.html').write_text(response.text,encoding='utf8')
            coverage['job_search']={'status':'COMPLETE','url':SEARCH,'role':'Public search page; paginated API supplies listings'}
        except Exception as exc:
            errors.append('job-search: '+str(exc));coverage['job_search']={'status':'FAILED','error':str(exc)}
        try:
            client=collector_factory(stage/'api',delay=delay);client.session=session
            result=client.collect(run_id)
            api,dupe=deduplicate_records(result.raw_records)
            state,reasons=compute_status(result,len(api))
            duplicates+=dupe['duplicate_occurrences']
            coverage['api']={'status':state,'pages':sum(p.success for p in result.page_results),'unique':len(api),'errors':reasons}
            errors.extend('API: '+str(x) for x in reasons)
        except Exception as exc:
            coverage['api']={'status':'FAILED','error':str(exc),'pages':0};errors.append('API: '+str(exc))
        visited=set();queue=[CRAWL];found={}
        try:
            while queue:
                url=queue.pop(0)
                if url in visited:continue
                if len(visited)>=250:raise ValueError('Crawl pagination safety bound reached')
                visited.add(url);response=session.get(url);response.raise_for_status()
                (stage/f'job-crawl-{len(visited):03}.html').write_text(response.text,encoding='utf8')
                records,pages,dupes,issues=parse_crawl(response.text,url)
                duplicates+=dupes;conflicts.extend(issues)
                for record in records:
                    jid=record['id']
                    if jid in found:
                        duplicates+=1
                        if found[jid]['job_title']!=record['job_title']:conflicts.append({'id':jid,'reason':'Conflicting crawl pages'})
                    else:found[jid]=record
                queue.extend(p for p in pages if p not in visited and p not in queue)
            coverage['job_crawl']={'status':'COMPLETE','pages':len(visited),'unique':len(found),'scope':'All exposed crawl pages; not a claim of all vacancies on the market'}
        except Exception as exc:
            coverage['job_crawl']={'status':'PARTIAL' if found else 'FAILED','pages':len(visited),'error':str(exc)}
            errors.append('job-crawl: '+str(exc))
        crawl=list(found.values())
        combined={str(r.get('id')):dict(r,discovery_sources=['job-search/api']) for r in api if r.get('id')}
        api_ids=set(combined);crawl_ids={r['id'] for r in crawl}
        for record in crawl:
            jid=record['id']
            if jid in combined:
                duplicates+=1;combined[jid]['discovery_sources'].append('job-crawl')
                normalized=lambda s:re.sub(r'\W+',' ',str(s).casefold()).strip()
                if normalized(combined[jid].get('job_title'))!=normalized(record['job_title']):
                    conflicts.append({'id':jid,'api_title':combined[jid].get('job_title'),'crawl_title':record['job_title']})
            else:
                try:
                    response=session.get(record['job_details_url']);response.raise_for_status()
                    record=detail_listing(response.text,record)
                    if not record.get('company',{}).get('company'):raise ValueError('Company not established for crawl-only record')
                except Exception as exc:
                    errors.append('crawl-only '+jid+': '+str(exc))
                combined[jid]=dict(record,discovery_sources=['job-crawl'])
        if conflicts:warnings.append('Conflicting discovery information requires verification; inactivity inference disabled')
        complete=all(v['status']=='COMPLETE' for v in coverage.values()) and not errors and not conflicts
        status='COMPLETE' if complete else 'PARTIAL' if combined else 'FAILED'
        report={'collection_status':status,'pages_scanned':coverage.get('api',{}).get('pages',0)+coverage.get('job_crawl',{}).get('pages',0),
            'source_coverage':coverage,'collector_duplicates':duplicates,'cross_source_duplicates':len(api_ids&crawl_ids),
            'api_only_ids':sorted(api_ids-crawl_ids),'crawl_only_ids':sorted(crawl_ids-api_ids),'discovery_conflicts':conflicts,
            'errors':errors,'warnings':warnings}
        (stage/'discovery-report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        return list(combined.values()),report
    finally:session.close()

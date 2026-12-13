"""Paced public requests with explicit robots checks and ordinary HTTP failures."""
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class PublicSession(requests.Session):
    def __init__(self, delay=0.5):
        super().__init__()
        self.delay=delay
        self.last_request=0.0
        self.policies={}
        self.headers['User-Agent']='JobSearchLifecycle/4.0 public vacancy review'
        self.mount('https://',HTTPAdapter(max_retries=Retry(total=2,backoff_factor=1,
            status_forcelist=[429,500,502,503,504],respect_retry_after_header=True)))

    def get(self,url,**kwargs):
        parts=urlsplit(url)
        origin=parts.scheme+'://'+parts.netloc
        if parts.scheme!='https' or parts.hostname not in {'technopark.in','www.technopark.in','infopark.in','www.infopark.in'}:
            raise ValueError('Unexpected discovery/detail host: '+url)
        if origin not in self.policies:
            response=super().get(origin+'/robots.txt',timeout=(10,30),allow_redirects=False)
            if response.status_code==404:
                policy=None
            else:
                response.raise_for_status()
                if response.is_redirect:raise ValueError('Robots redirect requires review: '+origin)
                policy=RobotFileParser();policy.parse(response.text.splitlines())
            self.policies[origin]=policy
        policy=self.policies[origin]
        agent=self.headers['User-Agent']
        if policy and not policy.can_fetch(agent,url):raise PermissionError('Disallowed by robots.txt: '+url)
        wait=max(self.delay,(policy.crawl_delay(agent) or policy.crawl_delay('*') or 0) if policy else 0)
        time.sleep(max(0,wait-(time.monotonic()-self.last_request)))
        self.last_request=time.monotonic()
        kwargs.setdefault('timeout',(10,30))
        # Validate every redirect target through the same host/robots policy.
        kwargs.pop('allow_redirects',None)
        current=url
        for _ in range(6):
            response=super().get(current,allow_redirects=False,**kwargs)
            if not response.is_redirect:return response
            from urllib.parse import urljoin
            target=urljoin(current,response.headers['Location'])
            target_parts=urlsplit(target)
            if target_parts.scheme!='https' or target_parts.netloc!=parts.netloc:
                raise ValueError('Unexpected redirect host: '+target)
            if policy and not policy.can_fetch(agent,target):raise PermissionError('Redirect disallowed by robots.txt')
            time.sleep(wait);current=target
        raise requests.TooManyRedirects(url)

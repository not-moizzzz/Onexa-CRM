from urllib.parse import urljoin,urlparse
import requests
from bs4 import BeautifulSoup
from config.settings import settings
from scraper.contact_extractor import extract
class WebsiteScraper:
 def __init__(self): self.s=requests.Session(); self.s.headers['User-Agent']=settings.user_agent
 def enrich(self,website):
  p=urlparse(website); root=f'{p.scheme}://{p.netloc}'; urls=list(dict.fromkeys([website.rstrip('/')]+[urljoin(root+'/',x) for x in ['about','contact','team','services']]))
  emails=set(); phones=set(); heads=[]
  for u in urls[:5]:
   try:
    r=self.s.get(u,timeout=10); 
    if r.status_code>=400 or 'text/html' not in r.headers.get('content-type',''): continue
    x=extract(r.text); emails|=set(x['emails']); phones|=set(x['phones']); soup=BeautifulSoup(r.text,'html.parser'); heads += [h.get_text(' ',strip=True) for h in soup.find_all(['h1','h2','h3'])[:20]]
   except requests.RequestException: continue
  candidates = sorted(emails)
  return {'email':candidates[0] if candidates else '','emails':candidates,'phone':sorted(phones)[0] if phones else '','services':', '.join(dict.fromkeys(heads))[:1000]}

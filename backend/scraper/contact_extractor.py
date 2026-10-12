import re
from bs4 import BeautifulSoup
E=re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b',re.I)
P=re.compile(r'(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]\d{4}')
def extract(html):
 s=BeautifulSoup(html,'html.parser'); text=s.get_text(' ',strip=True); links=[a.get('href','') for a in s.find_all('a',href=True)]
 # FIX (migration): the original `sorted(set(...)) | {...}` combined a list with a
 # set and raised TypeError on every page, so website email extraction never ran.
 # Same intent, now valid: union of text matches and mailto: links, sorted.
 return {'emails':sorted(set(E.findall(text))|{x.split(':',1)[1].split('?',1)[0].strip() for x in links if x.lower().startswith('mailto:')}),'phones':sorted(set(P.findall(text))),'text':text[:12000]}

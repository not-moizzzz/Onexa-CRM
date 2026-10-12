import re,requests
from config.settings import settings
from providers.base_provider import BusinessSearchProvider
URLS=['https://overpass-api.de/api/interpreter','https://overpass.kumi.systems/api/interpreter']
class OSMOverpassProvider(BusinessSearchProvider):
 def search(self,keyword,country,state='',county='',city='',zip_code='',limit=20):
  area=(city or state or country).replace('"','')
  terms='|'.join(re.escape(x.strip()) for x in re.split('[,;/]+',keyword) if x.strip()) or '.*'
  q=f'''[out:json][timeout:30];area["name"="{area}"]["boundary"="administrative"]->.a;(nwr["name"~"{terms}",i](area.a);nwr["brand"~"{terms}",i](area.a);nwr["description"~"{terms}",i](area.a);nwr["office"~"{terms}",i](area.a););out center tags;'''
  last=None; data=None
  for u in URLS:
   try:
    r=requests.post(u,data={'data':q},headers={'User-Agent':settings.user_agent},timeout=45); r.raise_for_status(); data=r.json(); break
   except Exception as e:last=e
  if data is None: raise RuntimeError(f'Overpass failed: {last}')
  out=[]
  for e in data.get('elements',[])[:limit]:
   t=e.get('tags',{}); addr=', '.join(x for x in [t.get('addr:housenumber'),t.get('addr:street'),t.get('addr:city'),t.get('addr:state'),t.get('addr:postcode'),t.get('addr:country')] if x)
   web=t.get('website') or t.get('contact:website') or ''; web=web if web.startswith('http') else ('https://'+web if web else '')
   out.append({'business_name':t.get('name',''),'website':web,'industry':keyword,'description':t.get('description',''),'address':addr,'city':t.get('addr:city',city),'county':t.get('addr:county',county),'state':t.get('addr:state',state),'country':t.get('addr:country',country),'zip_code':t.get('addr:postcode',zip_code),'phone':t.get('phone') or t.get('contact:phone',''),'email':t.get('email') or t.get('contact:email',''),'contact_name':'','job_title':'','linkedin_url':''})
  return out

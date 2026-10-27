from enrichment.email_verifier import validate
# Foursquare stores US states as 2-letter codes ("AL"), the UI sends full names ("Alabama").
STATE_CODES={'alabama':'al','alaska':'ak','arizona':'az','arkansas':'ar','california':'ca','colorado':'co','connecticut':'ct','delaware':'de','district of columbia':'dc','florida':'fl','georgia':'ga','hawaii':'hi','idaho':'id','illinois':'il','indiana':'in','iowa':'ia','kansas':'ks','kentucky':'ky','louisiana':'la','maine':'me','maryland':'md','massachusetts':'ma','michigan':'mi','minnesota':'mn','mississippi':'ms','missouri':'mo','montana':'mt','nebraska':'ne','nevada':'nv','new hampshire':'nh','new jersey':'nj','new mexico':'nm','new york':'ny','north carolina':'nc','north dakota':'nd','ohio':'oh','oklahoma':'ok','oregon':'or','pennsylvania':'pa','rhode island':'ri','south carolina':'sc','south dakota':'sd','tennessee':'tn','texas':'tx','utah':'ut','vermont':'vt','virginia':'va','washington':'wa','west virginia':'wv','wisconsin':'wi','wyoming':'wy'}
def state_matches(l,state):
 lead_state=str(l.get('state','')).strip().lower(); want=state.strip().lower()
 return want in ' '.join(str(l.get(k,'')) for k in ['state','city','country']).lower() or lead_state==STATE_CODES.get(want,want) or STATE_CODES.get(lead_state,lead_state)==STATE_CODES.get(want,want)
QUALIFY_THRESHOLD=40

# Broad business-type aliases for the requested professional-services lead
# pool. These let related architecture firms qualify even when the user's
# search phrase differs from the category text returned by the provider.
SEARCH_RELEVANCE_GROUPS = (
    ("architect", "architects", "architectural", "architecture"),
)


def _search_matches(text, keyword):
    text = str(text or "").lower()
    phrase = str(keyword or "").strip().lower()
    if phrase and phrase in text:
        return True
    tokens = [token for token in phrase.split() if len(token) > 2]
    if tokens and any(token in text for token in tokens):
        return True
    return any(any(alias in text for alias in group) and any(alias in phrase for alias in group)
               for group in SEARCH_RELEVANCE_GROUPS)


def score(l,keyword,state='',city=''):
 text=' '.join(str(l.get(k,'')) for k in ['business_name','industry','description','services']).lower(); s=0
 if _search_matches(text, keyword):s+=20
 loc=' '.join(str(l.get(k,'')) for k in ['state','city','country']).lower()
 if state and state_matches(l,state):s+=20
 elif city and city.lower() in loc:s+=20
 if l.get('website'):s+=10
 if l.get('email'):s+=15
 st=validate(l.get('email','')); l['email_status']=st
 if st=='VALID':s+=20
 if l.get('contact_name'):s+=10
 if l.get('description') or l.get('services'):s+=5
 # Business rule (handwritten requirements): a lead qualifies at a score of 40 or more.
 return min(s,100),('QUALIFIED' if s>=QUALIFY_THRESHOLD else 'REJECTED')

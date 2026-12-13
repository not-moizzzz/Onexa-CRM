from utils.helpers import now_iso

# Providers return ISO 3166 alpha-2 codes ("US", "PK") while searches and other
# providers use names; discovered records are stored with the name so one
# country is written one way (AUD-03 B13). Unknown codes are kept as given.
COUNTRY_NAMES = {
    "US": "United States", "CA": "Canada", "MX": "Mexico", "GB": "United Kingdom", "UK": "United Kingdom",
    "IE": "Ireland", "AU": "Australia", "NZ": "New Zealand", "AE": "United Arab Emirates", "SA": "Saudi Arabia",
    "QA": "Qatar", "KW": "Kuwait", "BH": "Bahrain", "OM": "Oman", "PK": "Pakistan", "IN": "India",
    "BD": "Bangladesh", "LK": "Sri Lanka", "DE": "Germany", "FR": "France", "ES": "Spain", "IT": "Italy",
    "NL": "Netherlands", "BE": "Belgium", "CH": "Switzerland", "AT": "Austria", "SE": "Sweden", "NO": "Norway",
    "DK": "Denmark", "FI": "Finland", "PT": "Portugal", "PL": "Poland", "TR": "Turkey", "EG": "Egypt",
    "ZA": "South Africa", "NG": "Nigeria", "KE": "Kenya", "SG": "Singapore", "MY": "Malaysia", "PH": "Philippines",
    "ID": "Indonesia", "JP": "Japan", "CN": "China", "HK": "Hong Kong", "BR": "Brazil", "AR": "Argentina",
}


def country_name(value):
    text = str(value or "").strip()
    return COUNTRY_NAMES.get(text.upper(), text) if len(text) == 2 else text


def normalize(x, source=''):
    x = dict(x)
    x.setdefault('source', source)
    x.setdefault('email_status', 'UNKNOWN')
    x.setdefault('lead_status', 'NEW')
    x.setdefault('email_sent', 0)
    x.setdefault('lead_score', 0)
    x.setdefault('created_at', now_iso())
    x.setdefault('updated_at', x['created_at'])
    if x.get('country'):
        x['country'] = country_name(x['country'])
    return x

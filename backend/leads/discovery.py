"""Non-qualifying lead routing and evidence quality for discovery/outreach."""

import re
from urllib.parse import urlsplit


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com"}


def usable_email(value):
    email = str(value or "").strip().lower()
    if not EMAIL_RE.fullmatch(email):
        return False
    if email.rsplit("@", 1)[1] in PLACEHOLDER_DOMAINS:
        return False
    return True


def usable_website(value):
    raw = str(value or "").strip()
    if not raw:
        return False
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlsplit(candidate)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and "." in parsed.hostname
    except ValueError:
        return False


def classify_lead(lead, *, website_accessible=None, email_verified=None):
    """Route by contactability only; never run scoring or qualification here."""
    email_present = usable_email(lead.get("email"))
    email_status = str(lead.get("email_status") or "").upper()
    email_ok = email_present and (email_verified if email_verified is not None else email_status in {"VALID", "VERIFIED"})
    website_present = usable_website(lead.get("website"))
    website_ok = website_present and (website_accessible is not False)
    phone_ok = bool(re.sub(r"\D", "", str(lead.get("phone") or "")))

    if website_ok and email_ok:
        category = "WEBSITE"
    elif not website_ok and email_ok:
        category = "EMAIL"
    elif not email_ok and phone_ok:
        category = "WHATSAPP"
    else:
        category = "NO_CONTACT"
    return {
        "business_lead_type": category,
        "website_status": "accessible" if website_accessible else "unknown" if website_present else "missing",
        "usable_email": bool(email_ok),
        "usable_phone": phone_ok,
    }


def information_confidence(lead, verified_facts=None):
    facts = verified_facts or []
    known = sum(bool(lead.get(key)) for key in ("business_name", "city", "state", "country", "industry", "description", "address"))
    verified_count = len(facts)
    if verified_count >= 4 and known >= 5:
        return "HIGH"
    if verified_count >= 1 or known >= 4:
        return "MEDIUM"
    return "LOW"

"""Non-qualifying lead routing and evidence quality for discovery/outreach."""

import re
import time
from urllib.parse import urlsplit

import requests


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com"}
_WEBSITE_CACHE = {}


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


def website_accessible(value, *, timeout=8):
    """Bounded HEAD probe, cached briefly; never crawls private/local targets."""
    raw = str(value or "").strip()
    if not usable_website(raw):
        return False
    url = raw if "://" in raw else "https://" + raw
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".local", ".internal", ".localhost")):
        return False
    now = time.time()
    cached = _WEBSITE_CACHE.get(url)
    if cached and now - cached[0] < 900:
        return cached[1]
    try:
        response = requests.head(url, allow_redirects=True, timeout=timeout, headers={"User-Agent": "ONEXA-Insight/1.0"})
        ok = response.status_code < 400 and urlsplit(response.url).scheme in {"http", "https"}
        if response.status_code in {405, 501}:
            response = requests.get(url, allow_redirects=True, timeout=timeout, headers={"User-Agent": "ONEXA-Insight/1.0"}, stream=True)
            ok = response.status_code < 400 and urlsplit(response.url).scheme in {"http", "https"}
            response.close()
    except requests.RequestException:
        ok = False
    _WEBSITE_CACHE[url] = (now, ok)
    return ok


def classify_lead(lead, *, website_accessible=None, email_verified=None):
    """Route by contactability only; never run scoring or qualification here."""
    email_present = usable_email(lead.get("email"))
    email_status = str(lead.get("email_status") or "").upper()
    # Email validation is only definitive for explicit invalid/error states;
    # discovered but unverified public emails remain routed for verification/review.
    email_ok = email_present and (email_verified if email_verified is not None else email_status not in {"INVALID", "BOUNCED", "ERROR", "REJECTED"})
    website_present = usable_website(lead.get("website"))
    website_ok = website_present and website_accessible is not False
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
        "website_status": "accessible" if website_accessible is True else "unavailable" if website_accessible is False and website_present else "unknown" if website_present else "missing",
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

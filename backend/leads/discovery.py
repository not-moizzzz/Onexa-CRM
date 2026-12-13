"""Non-qualifying lead routing and evidence quality for discovery/outreach."""

import re
import time
from urllib.parse import urlsplit

import requests


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com"}
_WEBSITE_CACHE = {}

# The only four website states. A missing URL or a failed request never proves
# that a business has no website: only explicit evidence gives "unavailable".
AVAILABLE = "available"        # a website exists and was confirmed working
UNAVAILABLE = "unavailable"    # reliable evidence that the business has no website
INACCESSIBLE = "inaccessible"  # a website URL exists but could not be reached
UNKNOWN = "unknown"            # not checked, or no URL and no evidence either way
WEBSITE_STATUSES = (AVAILABLE, UNAVAILABLE, INACCESSIBLE, UNKNOWN)

# Values written by earlier versions are read through this map; stored rows are
# never rewritten just to change the vocabulary.
_STATUS_ALIASES = {
    "available": AVAILABLE, "accessible": AVAILABLE,
    "unavailable": UNAVAILABLE, "confirmed_absent": UNAVAILABLE, "no_website_confirmed": UNAVAILABLE,
    "inaccessible": INACCESSIBLE,
    "unknown": UNKNOWN, "missing": UNKNOWN,  # "missing" only meant "no URL saved"
}

NOT_ELIGIBLE_REASONS = {
    "manual": "Manually discarded.",
    "email": "No usable email address.",
    INACCESSIBLE: "The website exists but could not be reached; confirm it before outreach.",
    UNKNOWN: "Website status is unknown: a missing URL or an unchecked site does not prove the business has no website.",
}


def usable_email(value, *, status="", verified=None):
    email = str(value or "").strip().lower()
    if not EMAIL_RE.fullmatch(email):
        return False
    if email.rsplit("@", 1)[1] in PLACEHOLDER_DOMAINS:
        return False
    # Malformed, automated/no-reply and platform/directory addresses never
    # qualify a business, whatever their saved status says.
    from enrichment.email_selection import quality_problem
    if quality_problem(email):
        return False
    if verified is False or str(status or "").upper() in {"INVALID", "BOUNCED", "ERROR", "REJECTED", "UNDELIVERABLE", "UNKNOWN", "UNVERIFIED", "PENDING", ""}:
        return False
    return True


def usable_website(value):
    raw = str(value or "").strip()
    if not raw:
        return False
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlsplit(candidate)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"http", "https"} or not hostname or "." not in hostname:
            return False
        if parsed.username or parsed.password:
            return False
        # Accessing .port also rejects malformed or out-of-range ports.
        _ = parsed.port
        hostname = hostname.encode("idna").decode("ascii")
        labels = hostname.split(".")
        return all(
            label and len(label) <= 63
            and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label)
            for label in labels
        )
    except ValueError:
        return False


def website_status_of(lead, status=None):
    """The effective website status of a lead: one of WEBSITE_STATUSES.

    `status` overrides the saved `website_status`. The result must agree with
    the saved URL: "available"/"inaccessible" need a usable URL, and a usable
    URL contradicts "unavailable", so contradictions resolve to "unknown".
    """
    raw = (lead or {}).get("website_status") if status is None else status
    value = _STATUS_ALIASES.get(str(raw or "").strip().lower(), UNKNOWN)
    has_url = usable_website((lead or {}).get("website"))
    if value in (AVAILABLE, INACCESSIBLE) and not has_url:
        return UNKNOWN
    if value == UNAVAILABLE and has_url:
        return UNKNOWN
    return value


def merge_website_status(stored, observed):
    """Status to keep when an automatic check reports `observed`.

    A verified status (available or unavailable) is only replaced by the other
    verified status; an inaccessible result can replace only an unknown one;
    unknown never replaces anything. A timeout can therefore never undo a
    confirmed website or a confirmed absence.
    """
    old = _STATUS_ALIASES.get(str(stored or "").strip().lower(), UNKNOWN)
    new = _STATUS_ALIASES.get(str(observed or "").strip().lower(), UNKNOWN)
    if new == UNKNOWN or new == old:
        return old
    if new in (AVAILABLE, UNAVAILABLE):
        return new
    return new if old == UNKNOWN else old  # INACCESSIBLE only replaces UNKNOWN


def website_email_section(lead, status=None):
    """Bucket businesses into the two eligible sections (or neither).

    WITH_WEBSITE_EMAIL needs a confirmed working website; WITHOUT_WEBSITE_EMAIL
    needs confirmed absence. Unknown/inaccessible websites are in neither.
    """
    has_website = usable_website(lead.get("website"))
    email_status = str(lead.get("email_status") or "").upper()
    # Presence sections show scraped addresses even before verification; email
    # drafting remains separately gated by classify_lead/draft_eligible.
    has_email = usable_email(lead.get("email"), status=email_status if email_status not in {"", "UNKNOWN", "UNVERIFIED", "PENDING"} else "VALID")
    site = website_status_of(lead, status)
    manually_discarded = str(lead.get("lead_status") or "").upper() == "DISCARDED"
    if has_email and not manually_discarded and site == AVAILABLE:
        section = "WITH_WEBSITE_EMAIL"
    elif has_email and not manually_discarded and site == UNAVAILABLE:
        section = "WITHOUT_WEBSITE_EMAIL"
    else:
        section = "DISCARDED_NO_WEBSITE_EMAIL"
    return section, has_website, has_email


def check_website(value, *, timeout=8):
    """Bounded HEAD probe, cached briefly; never crawls private/local targets.

    Returns "available" or "inaccessible" for a usable URL (a timeout or
    connection failure is "inaccessible", never "unavailable"), and "unknown"
    when there is no usable URL or the target was not checked.
    """
    raw = str(value or "").strip()
    if not usable_website(raw):
        return UNKNOWN
    url = raw if "://" in raw else "https://" + raw
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".local", ".internal", ".localhost")):
        return UNKNOWN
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
    status = AVAILABLE if ok else INACCESSIBLE
    _WEBSITE_CACHE[url] = (now, status)
    return status


def website_accessible(value, *, timeout=8):
    """Backward-compatible boolean form of check_website (True only if available)."""
    return check_website(value, timeout=timeout) == AVAILABLE


def classify_lead(lead, *, website_accessible=None, email_verified=None, website_status=None):
    """Route by contactability only; never run scoring or qualification here.

    WEBSITE: usable email + website confirmed available.
    EMAIL:   usable email + website confirmed unavailable (no website exists).
    DISCARDED: everything else - no usable email, a manual discard, or a
    website that is unknown or inaccessible and so not yet resolved.

    `website_status` (one of WEBSITE_STATUSES) is a fresh observation; the
    legacy `website_accessible` flag maps True -> available and, for a lead
    with a URL, False -> inaccessible. Without either, the saved status is used.
    """
    if website_status is not None:
        site = website_status_of(lead, website_status)
    elif website_accessible is True:
        site = website_status_of(lead, AVAILABLE)
    elif website_accessible is False and usable_website(lead.get("website")):
        site = website_status_of(lead, INACCESSIBLE)
    else:
        site = website_status_of(lead)
    email_status = str(lead.get("email_status") or "").upper()
    email_ok = usable_email(lead.get("email"), status=email_status, verified=email_verified)
    if str(lead.get("email_confidence") or "").lower() == "excluded":
        email_ok = False  # the saved address was judged unrelated/automated at selection
    reason = ""
    if str(lead.get("lead_status") or "").upper() == "DISCARDED":
        category, reason = "DISCARDED", NOT_ELIGIBLE_REASONS["manual"]
    elif not email_ok:
        category, reason = "DISCARDED", NOT_ELIGIBLE_REASONS["email"]
    elif site == AVAILABLE:
        category = "WEBSITE"
    elif site == UNAVAILABLE:
        category = "EMAIL"
    else:
        category, reason = "DISCARDED", NOT_ELIGIBLE_REASONS[site]
    return {
        "business_lead_type": category,
        "website_status": site,
        "usable_email": bool(email_ok),
        "eligibility_reason": reason,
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

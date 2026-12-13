"""Evaluate and choose a business email address (AUD-03 Phase 2).

Every address is judged on evidence, never on alphabetical order:

* tier "excluded"  - automated/no-reply mailboxes, hosting/platform/directory
                      operator domains, or a web-agency credit ("Site by ...").
* tier "high"      - the address uses the business's own website domain, or a
                      domain that carries the business name.
* tier "medium"    - a personal mail provider (Gmail, Outlook, ...) or no
                      website to compare with. Legitimate for small businesses.
* tier "low"       - a different organisation's domain with no link to the
                      business: likely an unrelated third party.

Within a tier, contact-page placement, mailto links, business mailboxes
(info@, contact@, sales@ ...) and agreement between sources raise the score;
footer-only placement and admin mailboxes (webmaster@, careers@ ...) lower it.

Provider precedence (choose_email): an existing usable address of tier
medium or high is never replaced; a low-tier address is replaced only by a
high-tier candidate; an excluded, invalid or missing address is replaced by
the best candidate of tier medium or high. Scraped low-tier addresses are
never selected automatically.

No network access: this only reads the addresses and the page context.
"""

import re
from urllib.parse import urlsplit

TIER_RANK = {"excluded": 0, "low": 1, "medium": 2, "high": 3}
SELECTABLE_TIERS = ("medium", "high")

_SYNTAX = re.compile(r"^[^@\s<>(),;:\"\[\]]+@([a-z0-9-]+\.)+[a-z]{2,}$", re.I)

# Personal mailbox providers: neutral evidence, never a reason to reject.
GENERIC_PROVIDERS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "hotmail.co.uk", "live.com", "msn.com",
    "outlook.co.uk", "yahoo.com", "yahoo.co.uk", "yahoo.ca", "yahoo.co.in", "ymail.com", "rocketmail.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "protonmail.com", "proton.me", "gmx.com", "gmx.net",
    "zoho.com", "mail.com", "yandex.com", "comcast.net", "att.net", "verizon.net", "sbcglobal.net",
    "bellsouth.net", "cox.net", "charter.net", "earthlink.net", "shaw.ca", "rogers.com", "sympatico.ca",
    "btinternet.com", "sky.com",
}

# Website builders, hosts, developer tooling and directory/listing operators:
# addresses on these domains belong to the operator, not to the business.
THIRD_PARTY_DOMAINS = {
    # site builders / hosting / developer tooling
    "wix.com", "wixpress.com", "wordpress.com", "wordpress.org", "wpengine.com", "squarespace.com",
    "godaddy.com", "secureserver.net", "domainsbyproxy.com", "hostgator.com", "bluehost.com",
    "siteground.com", "siteground.net", "namecheap.com", "dreamhost.com", "hostinger.com", "ionos.com",
    "1and1.com", "weebly.com", "shopify.com", "webflow.io", "webflow.com", "jimdo.com", "duda.co",
    "sentry.io", "cloudflare.com", "amazonaws.com", "github.com", "mailchimp.com", "sendgrid.net",
    "hubspot.com",
    # directory / listing / scraper operators
    "foursquare.com", "yelp.com", "yellowpages.com", "yp.com", "tripadvisor.com", "facebook.com",
    "facebookmail.com", "google.com", "mapquest.com", "bbb.org", "angi.com", "angieslist.com",
    "thumbtack.com", "houzz.com", "manta.com", "nextdoor.com", "opentable.com", "zomato.com",
    "justdial.com", "grubhub.com", "doordash.com", "ubereats.com", "openstreetmap.org", "overturemaps.org",
}

# Template placeholders: matched exactly (sub-domains are separate names).
PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com", "yourdomain.com"}

AUTOMATED_LOCAL = re.compile(
    r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|dont[-_.]?reply|mailer[-_.]?daemon|postmaster|bounces?|"
    r"notifications?|notify|alerts?|automated|auto[-_.]?reply|daemon|unsubscribe|system)(?:[-_.+].*)?$"
    r"|no[-_.]?reply", re.I)
AGENCY_CONTEXT = re.compile(
    r"\b(?:(?:web\s*)?(?:site|website|design|designed|developed|development|built|powered|hosted|hosting|"
    r"theme|template|marketing|seo|maintained|managed|created|crafted|made)\s+by|web\s*design(?:ed)?|"
    r"website\s+design|digital\s+agency)\b", re.I)

BUSINESS_MAILBOXES = {"info", "contact", "hello", "sales", "enquiries", "inquiries", "enquiry", "inquiry",
                      "office", "bookings", "booking", "reservations", "appointments", "reception",
                      "frontdesk", "orders", "quotes", "quote", "estimates", "general", "mail", "team"}
ADMIN_MAILBOXES = {"webmaster", "hostmaster", "abuse", "privacy", "legal", "dmca", "security", "careers",
                   "jobs", "hr", "recruitment", "recruiting", "press", "media", "billing", "accounts",
                   "invoices", "payroll", "admin", "administrator", "root", "test"}
CONTACT_PATH = re.compile(r"contact|about|team|reach|location|book", re.I)
_NAME_STOP = {"the", "and", "inc", "llc", "ltd", "co", "company", "corp", "group", "services", "service",
              "pvt", "private", "limited", "of", "for", "best", "new", "www", "com", "shop", "store"}
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "edu", "ac"}


def normalize(email):
    value = re.sub(r"^(?:mailto:)+", "", str(email or "").strip(), flags=re.I)
    return value.split("?", 1)[0].strip(" \t\r\n<>\"'.,;()[]{}").lower()


def base_domain(host):
    """Registrable part of a host name (acme.co.uk, acme.com)."""
    host = str(host or "").lower().strip(".").removeprefix("www.")
    labels = [label for label in host.split(".") if label]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def website_domain(website):
    raw = str(website or "").strip()
    if not raw:
        return ""
    try:
        return base_domain(urlsplit(raw if "://" in raw else "https://" + raw).hostname or "")
    except ValueError:
        return ""


def _on(domain, listed):
    return any(domain == item or domain.endswith("." + item) for item in listed)


def _name_tokens(business_name):
    words = re.findall(r"[a-z0-9]+", str(business_name or "").lower())
    return [word for word in words if len(word) >= 3 and word not in _NAME_STOP]


def _name_relevant(text, business_name):
    """True when `text` (a domain label or local part) carries the business name."""
    compact = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    tokens = _name_tokens(business_name)
    if not compact or not tokens:
        return False
    joined = "".join(tokens)
    if len(joined) >= 4 and (joined in compact or (len(compact) >= 5 and compact in joined)):
        return True
    return any(len(token) >= 4 and token in compact for token in tokens)


def quality_problem(email):
    """Why an address can never be a usable business email, or "" if none.

    Context-free checks only (no website or page needed): malformed syntax,
    automated/no-reply mailboxes, and hosting/platform/directory operator
    domains. Passing this is NOT mailbox verification: it says nothing about
    whether the address actually receives mail.
    """
    address = normalize(email)
    if not _SYNTAX.fullmatch(address):
        return "malformed email address"
    local, domain = address.rsplit("@", 1)
    if ".." in address or local.startswith(".") or local.endswith("."):
        return "malformed email address"
    if AUTOMATED_LOCAL.search(local):
        return "automated or no-reply mailbox"
    if domain in PLACEHOLDER_DOMAINS:
        return "placeholder address"
    if _on(domain, THIRD_PARTY_DOMAINS):
        return "hosting, platform or directory operator address"
    return ""


def mailbox_kind(local):
    words = set(re.split(r"[._+-]+", local.lower()))
    if AUTOMATED_LOCAL.search(local):
        return "automated"
    if words & BUSINESS_MAILBOXES:
        return "business"
    if words & ADMIN_MAILBOXES:
        return "admin"
    if re.fullmatch(r"[a-z][a-z0-9]*[._-][a-z][a-z0-9]*", local.lower()):
        return "named"
    return "other"


def evaluate(email, *, website="", business_name="", sources=(), contexts=()):
    """Judge one address. `contexts` are page placements from the extractor:
    {"url", "mailto", "footer", "before", "position"}."""
    address = normalize(email)
    result = {"email": address, "tier": "excluded", "score": 0, "reasons": [], "sources": list(sources)}
    if not _SYNTAX.fullmatch(address):
        result["reasons"].append("not a valid address")
        return result
    local, domain = address.rsplit("@", 1)
    kind = mailbox_kind(local)
    result["mailbox"] = kind
    site = website_domain(website)
    contexts = [item for item in contexts if isinstance(item, dict)]
    if kind == "automated":
        result["reasons"].append("automated or no-reply mailbox")
        return result
    if domain in PLACEHOLDER_DOMAINS or _on(domain, THIRD_PARTY_DOMAINS):
        result["reasons"].append("hosting, platform or directory operator domain")
        return result
    own_domain = bool(site) and base_domain(domain) == site
    if contexts and not own_domain and all(AGENCY_CONTEXT.search(item.get("before") or "") for item in contexts):
        result["reasons"].append("credited as the website's designer/developer (web agency)")
        return result

    score = 0
    if own_domain:
        tier, reason = "high", "uses the business website's domain"
    elif _name_relevant(base_domain(domain).split(".")[0], business_name):
        tier, reason = "high", "domain carries the business name"
    elif domain in GENERIC_PROVIDERS:
        tier, reason = "medium", "personal mail provider (accepted for small businesses)"
        if _name_relevant(local, business_name):
            score += 2
            result["reasons"].append("mailbox name carries the business name")
    elif not site:
        tier, reason = "medium", "no website domain to compare with"
    else:
        tier, reason = "low", "different organisation's domain with no link to the business"
    result["reasons"].insert(0, reason)

    if kind == "business":
        score += 2
        result["reasons"].append("business contact mailbox")
    elif kind == "named":
        score += 1
    elif kind == "admin":
        score -= 3
        result["reasons"].append("administrative mailbox")
    if any(CONTACT_PATH.search(urlsplit(str(item.get("url") or "")).path or "") for item in contexts):
        score += 3
        result["reasons"].append("listed on a contact/about page")
    if any(item.get("mailto") for item in contexts):
        score += 2
    if contexts and all(item.get("footer") for item in contexts):
        score -= 2
        result["reasons"].append("appears only in the page footer")
    providers = [source for source in sources if source != "website"]
    if providers:
        score += 2
    if len(set(sources)) > 1:
        score += 2
        result["reasons"].append("confirmed by more than one source")
    result.update(tier=tier, score=score)
    return result


def rank(candidates, *, website="", business_name=""):
    """Evaluate and order candidates, best first.

    `candidates`: iterable of {"email", "sources": [...], "contexts": [...]}.
    The same address from several sources is merged. Ties keep first-seen
    order (document order), never alphabetical order.
    """
    merged = {}
    for order, item in enumerate(candidates):
        address = normalize(item.get("email"))
        if not address:
            continue
        entry = merged.setdefault(address, {"email": address, "sources": [], "contexts": [], "source_urls": [],
                                            "order": order})
        for source in item.get("sources") or []:
            if source and source not in entry["sources"]:
                entry["sources"].append(source)
        for context in item.get("contexts") or []:
            entry["contexts"].append(context)
            url = context.get("url") if isinstance(context, dict) else ""
            if url and url not in entry["source_urls"]:
                entry["source_urls"].append(url)
    ranked = []
    for entry in merged.values():
        judged = evaluate(entry["email"], website=website, business_name=business_name,
                          sources=entry["sources"], contexts=entry["contexts"])
        judged["source_urls"] = entry["source_urls"]
        judged["order"] = entry["order"]
        ranked.append(judged)
    ranked.sort(key=lambda item: (-TIER_RANK[item["tier"]], -item["score"], item["order"]))
    return ranked


def best(ranked):
    """Best automatically selectable candidate (tier medium or high), or None."""
    return next((item for item in ranked if item["tier"] in SELECTABLE_TIERS), None)


def choose_email(existing, *, existing_source="", scraped=(), website="", business_name=""):
    """Pick the lead's email with provider precedence. Returns
    (email, chosen_evaluation_or_None, ranked_candidates, decision_text)."""
    existing = normalize(existing)
    items = []
    if existing:
        items.append({"email": existing, "sources": [existing_source or "saved"]})
    items.extend(scraped)
    ranked = rank(items, website=website, business_name=business_name)
    current = next((item for item in ranked if item["email"] == existing), None) if existing else None
    top = best(ranked)
    if current is not None and current["tier"] in SELECTABLE_TIERS:
        return existing, current, ranked, "kept the existing address (usable; never replaced by a scraped one)"
    if current is not None and current["tier"] == "low":
        if top is not None and top["tier"] == "high" and top["email"] != existing:
            return top["email"], top, ranked, "replaced an unrelated-domain address with one on the business's own domain"
        return existing, current, ranked, "kept the existing address (no stronger candidate)"
    if top is not None:
        why = "existing address was not usable" if existing else "no address was saved"
        return top["email"], top, ranked, f"selected the strongest candidate ({why})"
    return existing, current, ranked, "no usable candidate found" if not existing else "kept the existing address (no usable candidate)"


DIRECTORY_SOURCES = {"openstreetmap", "osm", "overture", "overture maps", "yelp", "yellow pages", "directory"}
MANUAL_SOURCES = {"manual", "manual entry", "user", "import", "csv"}


def origin(sources, source_urls=()):
    """Readable provenance category for an address.

    One of: Foursquare, Contact page, Website, Business directory,
    Manual entry, Other provider. Where several sources agree, the most
    specific one is reported (a contact page beats the rest of the website).
    """
    names = [str(item or "").strip().lower() for item in sources or ()]
    if any(name == "foursquare" for name in names):
        return "Foursquare"
    if "website" in names:
        if any(CONTACT_PATH.search(urlsplit(str(url or "")).path or "") for url in source_urls or ()):
            return "Contact page"
        return "Website"
    if any(name in DIRECTORY_SOURCES for name in names):
        return "Business directory"
    if any(name in MANUAL_SOURCES for name in names):
        return "Manual entry"
    return "Other provider"


def provenance(ranked, chosen):
    """Compact JSON-ready provenance: every candidate with its sources and verdict."""
    out = []
    for item in ranked[:20]:
        out.append({"email": item["email"], "sources": item.get("sources", []),
                    "origin": origin(item.get("sources", []), item.get("source_urls", [])),
                    "source_urls": item.get("source_urls", [])[:5], "tier": item["tier"],
                    "score": item.get("score", 0), "reasons": item.get("reasons", [])[:4],
                    "selected": bool(chosen) and item["email"] == chosen})
    return out

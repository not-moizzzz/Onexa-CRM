"""
Read a company's public website for Website-Based Smart Outreach.

fetch_site(url) returns the readable text of the home page and up to five
related pages (about, services, projects, contact...), plus any email
addresses and phone numbers printed on them. It never guesses: when the
site can't be reached the result says so (reachable=False) and why.

Only public http(s) addresses are fetched; addresses that point to this
computer or a private network are refused.
"""

import ipaddress
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from config.settings import settings
from scraper.contact_extractor import extract

# Tests point the analyzer at local web servers.
ALLOW_PRIVATE_HOSTS = False

MAX_PAGES = 6
MAX_PAGE_BYTES = 2_000_000
PAGE_TEXT_LIMIT = 4000
TIMEOUT = (5, 12)
MAX_REDIRECTS = 5
JS_RENDER_TIMEOUT_MS = 12000
MAX_CONCURRENT_SITES = 6
LINK_WORDS = ("about", "service", "what-we-do", "project", "portfolio", "our-work", "work",
              "capabilit", "contact", "team", "gallery", "solutions")
FALLBACK_PATHS = ("about", "services", "projects", "contact")
_EMAIL = re.compile(r"^[^@\s<>(),;:\"\[\]]+@[^@\s<>(),;:\"\[\]]+\.[a-z]{2,}$", re.I)
JUNK_EMAIL = re.compile(r"\.(png|jpe?g|gif|svg|webp)$|@(example|domain|email|yourdomain|sentry|wixpress)\.", re.I)
_ROBOTS_CACHE = {}
_ROBOTS_LOCK = threading.Lock()
_ROBOTS_UNAVAILABLE = object()


def clean_emails(found):
    """Real-looking addresses only (no empty mailto:, image names or placeholders)."""
    cleaned = []
    for raw in found:
        email = re.sub(r"^(?:mailto:)+", "", str(raw or "").strip(), flags=re.I)
        email = email.split("?", 1)[0].strip(" \t\r\n<>\"'.,;()[]{}")
        email = email.lower()
        if _EMAIL.fullmatch(email) and not JUNK_EMAIL.search(email):
            cleaned.append(email)
    return list(dict.fromkeys(cleaned))


class UrlError(ValueError):
    """The address the user typed can't be used."""


def normalize_url(raw):
    url = str(raw or "").strip()
    if not url:
        raise UrlError("Enter a website address, for example www.company.com.")
    if not re.match(r"^https?://", url, re.I):
        if "://" in url:
            raise UrlError("Only http:// and https:// website addresses are supported.")
        url = "https://" + url
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if not host or p.username or p.password or (" " in host) or ("." not in host and host != "localhost"):
        raise UrlError(f'"{raw}" doesn\'t look like a website address.')
    return url


def _check_public(url):
    if ALLOW_PRIVATE_HOSTS:
        return
    host = urlparse(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return  # reported as "could not find this website" by the request
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlError("This address points to a private network or this computer, so it can't be analysed.")


def _friendly_error(exc):
    text = str(exc)
    if isinstance(exc, requests.exceptions.Timeout):
        return "The website did not respond in time."
    if isinstance(exc, requests.exceptions.SSLError):
        return "The website's security certificate could not be verified."
    if isinstance(exc, requests.exceptions.ConnectionError):
        if "NameResolution" in text or "getaddrinfo" in text or "Name or service not known" in text:
            return "This website address could not be found (check the spelling)."
        return "Could not connect to the website."
    return f"The website could not be read ({type(exc).__name__})."


def _page(url, html):
    soup = BeautifulSoup(html, "html.parser")
    contacts = extract(html)
    js_likely = bool(
        re.search(r"<(?:div|main)[^>]+(?:id|data-app)=[\"'](?:root|app|__next|app-root)[\"']", html, re.I)
        or re.search(r"<script[^>]+(?:type=[\"']module[\"']|src=[\"'][^\"']*(?:/_next/|/assets/|/static/))", html, re.I)
        or "ng-version=" in html.lower()
        or "data-reactroot" in html.lower()
    )
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    og_name = soup.find("meta", attrs={"property": "og:site_name"})
    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:25]
    links = [a.get("href", "") for a in soup.find_all("a", href=True)]
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "template"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return {
        "url": url,
        "title": title[:200],
        "description": (meta.get("content", "") if meta else "")[:400],
        "site_name": (og_name.get("content", "") if og_name else "")[:120],
        "headings": [h for h in dict.fromkeys(headings) if h][:25],
        "text": text[:PAGE_TEXT_LIMIT],
        "_links": links,
        "_emails": contacts["emails"],
        "_email_context": contacts.get("email_context") or {},
        "_phones": contacts["phones"],
        "_js_likely": js_likely,
    }


def _related_links(base, links):
    root = urlparse(base)
    host = (root.hostname or "").removeprefix("www.")
    found = []
    for href in links:
        u = urljoin(base, href.split("#", 1)[0])
        p = urlparse(u)
        if p.scheme not in ("http", "https") or (p.hostname or "").removeprefix("www.") != host:
            continue
        path = p.path.lower()
        if path.strip("/") and any(w in path for w in LINK_WORDS) and not re.search(r"\.(pdf|jpe?g|png|zip)$", path):
            found.append(f"{p.scheme}://{p.netloc}{p.path}")
    for x in FALLBACK_PATHS:
        found.append(urljoin(f"{root.scheme}://{root.netloc}/", x))
    return list(dict.fromkeys(found))


def _same_site(left, right):
    """Treat www and apex as the same site; never follow unrelated hosts."""
    left_parsed, right_parsed = urlparse(left), urlparse(right)
    a = (left_parsed.hostname or "").lower().removeprefix("www.")
    b = (right_parsed.hostname or "").lower().removeprefix("www.")
    if not a or a != b:
        return False
    try:
        left_port, right_port = left_parsed.port, right_parsed.port
    except ValueError:
        return False
    if left_port not in (None, 80, 443) or right_port not in (None, 80, 443):
        return left_port == right_port
    return True


def _robots_allowed(url, session):
    """Respect a site's robots.txt when it is available; deny on access errors."""
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    key = origin.lower()
    now = time.monotonic()
    with _ROBOTS_LOCK:
        cached = _ROBOTS_CACHE.get(key)
        rules = cached[1] if cached and now - cached[0] < 21600 else None
    if rules is _ROBOTS_UNAVAILABLE:
        return None
    if rules is None:
        parser = RobotFileParser()
        unavailable = False
        robots_url = urljoin(origin + "/", "robots.txt")
        try:
            response = session.get(robots_url, timeout=TIMEOUT, allow_redirects=False)
            if response.status_code in (404, 410):
                parser.parse(["User-agent: *", "Allow: /"])
            elif 300 <= response.status_code < 400:
                target = urljoin(robots_url, response.headers.get("Location", ""))
                if not target or not _same_site(origin, target):
                    parser.parse(["User-agent: *", "Disallow: /"])
                else:
                    _check_public(target)
                    response = session.get(target, timeout=TIMEOUT, allow_redirects=False)
                    if response.status_code >= 400:
                        parser.parse(["User-agent: *", "Disallow: /"])
                        unavailable = response.status_code >= 500
                    else:
                        parser.parse(response.text.splitlines())
            elif response.status_code >= 400:
                parser.parse(["User-agent: *", "Disallow: /"])
                unavailable = response.status_code >= 500
            else:
                parser.parse(response.text.splitlines())
        except Exception:
            parser.parse(["User-agent: *", "Disallow: /"])
            unavailable = True
        with _ROBOTS_LOCK:
            _ROBOTS_CACHE[key] = (now, _ROBOTS_UNAVAILABLE if unavailable else parser)
        if unavailable:
            return None
        rules = parser
    return rules.can_fetch(settings.user_agent, url)


def _email_category(email):
    local = email.split("@", 1)[0].lower()
    normalized = re.sub(r"[._+-]+", " ", local)
    words = set(normalized.split())
    if words & {"sales", "quote", "quotes", "estimate", "estimates", "bizdev", "businessdevelopment", "commercial", "enquiries", "inquiries"}:
        return "sales"
    if words & {"support", "help", "service", "customer", "care"}:
        return "support"
    if words & {"owner", "founder", "ceo", "president", "director", "manager", "management"}:
        return "management"
    if words & {"info", "information", "contact", "hello", "office", "admin", "general", "mail", "studio",
                "team", "marketing", "press", "media", "billing", "accounts", "careers", "operations", "jobs", "hr"}:
        return "general"
    if re.fullmatch(r"[a-z][a-z0-9]*[._-][a-z][a-z0-9]*", local):
        return "named_contact"
    return "general"


def _email_candidates(pages, website="", business_name=""):
    """Merge page-level findings, keeping every source page, ranked by evidence.

    Ranking (enrichment.email_selection) uses domain relevance, contact-page
    placement, mailbox type and third-party signals - never alphabetical order.
    Excluded addresses (no-reply, platform/host, web-agency credits) stay in
    the list with tier "excluded" so the decision is visible.
    """
    from enrichment import email_selection

    by_email = {}
    found = []
    for page in pages:
        context = page.get("_email_context") or {}
        page_emails = sorted(clean_emails(page.get("_emails", []) or []),
                             key=lambda email: (context.get(email) or {}).get("position", 10 ** 9))
        for email in page_emails:
            placement = {"url": page.get("url", ""), **(context.get(email) or {})}
            found.append({"email": email, "sources": ["website"], "contexts": [placement]})
            item = by_email.setdefault(email, {
                "email": email,
                "source_url": page.get("url", ""),
                "source_urls": [],
                "category": _email_category(email),
                "syntax_valid": bool(_EMAIL.fullmatch(email)),
                "verification_status": "not_independently_verified",
            })
            source_url = page.get("url", "")
            if source_url and source_url not in item["source_urls"]:
                item["source_urls"].append(source_url)
    ranked = email_selection.rank(found, website=website, business_name=business_name)
    out = []
    for judged in ranked[:50]:
        item = by_email[judged["email"]]
        item.update(tier=judged["tier"], score=judged["score"], reasons=judged["reasons"],
                    placements=[{k: v for k, v in c.items() if k in ("url", "mailto", "footer", "before")}
                                for c in found if c["email"] == judged["email"] for c in c["contexts"]][:5])
        out.append(item)
    return out


def _render_dynamic_pages(urls, base_url, limit, session):
    """Render a small same-site page set only after static extraction finds no email."""
    if limit <= 0:
        return [], ""
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright
    except ImportError:
        return [], "JavaScript rendering is unavailable because Playwright is not installed."

    rendered, errors = [], []
    checked_hosts = set()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(user_agent=settings.user_agent)

            def guard(route):
                target = route.request.url
                if route.request.resource_type in {"image", "media", "font"}:
                    route.abort("blockedbyclient")
                    return
                if not _same_site(base_url, target):
                    route.abort("blockedbyclient")
                    return
                host = urlparse(target).hostname or ""
                if host not in checked_hosts:
                    try:
                        _check_public(target)
                        checked_hosts.add(host)
                    except Exception:
                        route.abort("blockedbyclient")
                        return
                route.continue_()

            context.route("**/*", guard)
            page = context.new_page()
            page.set_default_navigation_timeout(JS_RENDER_TIMEOUT_MS)
            for target in urls[:limit]:
                if not _same_site(base_url, target):
                    continue
                permission = _robots_allowed(target, session)
                if permission is not True:
                    errors.append(f"{target}: robots.txt did not allow access" if permission is False else f"{target}: robots.txt could not be reached")
                    continue
                try:
                    response = page.goto(target, wait_until="domcontentloaded", timeout=JS_RENDER_TIMEOUT_MS)
                    if response is not None and response.status >= 400:
                        errors.append(f"{target}: HTTP {response.status}")
                        continue
                    final_url = page.url
                    if not _same_site(base_url, final_url):
                        errors.append(f"{target}: redirected outside the website")
                        continue
                    # Let one short, bounded event-loop turn complete client rendering.
                    page.wait_for_timeout(500)
                    content = page.content()
                    if len(content.encode("utf-8", errors="replace")) > MAX_PAGE_BYTES:
                        errors.append(f"{target}: rendered page exceeded the size limit")
                        continue
                    rendered.append(_page(final_url, content))
                except PlaywrightTimeoutError:
                    errors.append(f"{target}: rendering timed out")
                except Exception as exc:
                    errors.append(f"{target}: {type(exc).__name__}")
            browser.close()
    except Exception as exc:
        detail = str(exc).strip().replace("\n", " ")[:180]
        return [], f"JavaScript rendering failed ({type(exc).__name__}{': ' + detail if detail else ''})."
    return rendered, "; ".join(errors[:3])


def fetch_site(raw_url, session=None):
    url = normalize_url(raw_url)
    _check_public(url)
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", settings.user_agent)
    result = {"url": url, "final_url": url, "reachable": False, "error": "", "pages": [],
              "failed_pages": [], "emails": [], "email_candidates": [], "phones": [], "site_name": "", "text_chars": 0,
              "javascript_rendered": False, "rendering_error": ""}

    def get(u):
        current = u
        for _ in range(MAX_REDIRECTS + 1):
            if not _same_site(url, current):
                raise RuntimeError("redirect left the website")
            _check_public(current)
            permission = _robots_allowed(current, s)
            if permission is None:
                raise RuntimeError("robots.txt could not be reached to verify permission")
            if not permission:
                raise RuntimeError("robots.txt disallows this page")
            r = s.get(current, timeout=TIMEOUT, allow_redirects=False, stream=True)
            if r.status_code in (301, 302, 303, 307, 308):
                location = r.headers.get("Location")
                if not location:
                    raise RuntimeError("redirect did not include a destination")
                if hasattr(r, "close"):
                    r.close()
                current = urljoin(current, location)
                continue
            if r.status_code in (401, 403, 429):
                raise RuntimeError(f"HTTP {r.status_code}; website denied automated access")
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}")
            if "html" not in r.headers.get("content-type", "").lower():
                raise RuntimeError("not a web page")
            try:
                declared_size = int(r.headers.get("content-length", "0") or 0)
            except (TypeError, ValueError):
                declared_size = 0
            if declared_size > MAX_PAGE_BYTES:
                if hasattr(r, "close"):
                    r.close()
                raise RuntimeError("page exceeded the size limit")
            if hasattr(r, "iter_content"):
                body = bytearray()
                for chunk in r.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    body.extend(chunk)
                    if len(body) > MAX_PAGE_BYTES:
                        if hasattr(r, "close"):
                            r.close()
                        raise RuntimeError("page exceeded the size limit")
                encoding = getattr(r, "encoding", None) or "utf-8"
                html = bytes(body).decode(encoding, errors="replace")
            else:
                html = str(getattr(r, "text", "") or "")
                if len(html.encode("utf-8", errors="replace")) > MAX_PAGE_BYTES:
                    raise RuntimeError("page exceeded the size limit")
            return r, html
        raise RuntimeError("too many redirects")

    try:
        home, home_html = get(url)
    except requests.RequestException as e:
        result["error"] = _friendly_error(e)
        return result
    except RuntimeError as e:
        if "robots.txt could not be reached" in str(e):
            result["error"] = "Could not verify permission to analyze this website because robots.txt could not be reached."
        else:
            result["error"] = f"The website answered with an error ({e})."
        return result

    result["reachable"] = True
    result["final_url"] = home.url or url
    first = _page(result["final_url"], home_html)
    site_hint = first["site_name"] or re.split(r"\s[|\-–—:]\s", first["title"])[0].strip()
    pages = [first]
    seen = {result["final_url"].rstrip("/"), url.rstrip("/")}
    # Visit email-specific contact pages early; a page limit or unrelated
    # project links must not crowd out the site's primary contact page.
    related = _related_links(result["final_url"], first["_links"])
    priority = lambda link: 0 if any(word in urlparse(link).path.lower() for word in ("contact", "about", "team")) else 1
    related = [link for _, link in sorted(enumerate(related), key=lambda pair: (priority(pair[1]), pair[0]))]
    for link in related:
        if len(pages) >= MAX_PAGES:
            break
        if link.rstrip("/") in seen:
            continue
        seen.add(link.rstrip("/"))
        try:
            _response, page_html = get(link)
            pages.append(_page(link, page_html))
        except (requests.RequestException, RuntimeError) as e:
            result["failed_pages"].append({"url": link, "error": str(e)[:120]})

    candidates = _email_candidates(pages, result["final_url"], site_hint)
    if not candidates and any(page.get("_js_likely") for page in pages):
        dynamic_urls = [result["final_url"]]
        dynamic_urls.extend(link for link in related if not any(page.get("url", "").rstrip("/") == link.rstrip("/") for page in pages))
        render_limit = min(MAX_PAGES, max(1, MAX_PAGES - len(pages) + 1), len(dynamic_urls))
        rendered, render_error = _render_dynamic_pages(dynamic_urls, result["final_url"], render_limit, s)
        if rendered:
            result["javascript_rendered"] = True
            rendered_by_url = {page.get("url", "").rstrip("/"): page for page in pages}
            for page in rendered:
                key = page.get("url", "").rstrip("/")
                existing_page = rendered_by_url.get(key)
                if existing_page:
                    if len(page.get("text", "")) > len(existing_page.get("text", "")):
                        pages[pages.index(existing_page)] = page
                        rendered_by_url[key] = page
                    else:
                        existing_page["_emails"] = list(dict.fromkeys(existing_page.get("_emails", []) + page.get("_emails", [])))
                        existing_page["_email_context"] = {**(page.get("_email_context") or {}),
                                                           **(existing_page.get("_email_context") or {})}
                elif len(pages) < MAX_PAGES:
                    pages.append(page)
                    rendered_by_url[key] = page
            candidates = _email_candidates(pages, result["final_url"], site_hint)
        result["rendering_error"] = render_error
    result["email_candidates"] = candidates
    result["javascript_rendered"] = bool(result["javascript_rendered"])

    emails, phones = [], []
    for p in pages:
        emails += clean_emails(p.pop("_emails"))
        p.pop("_email_context", None)
        phones += p.pop("_phones")
        p.pop("_links", None)
        p.pop("_js_likely", None)
    result["pages"] = pages
    # Best first; excluded addresses (no-reply, platform, agency credit) are not offered.
    result["emails"] = ([item["email"] for item in candidates if item.get("tier") != "excluded"][:10]
                        if candidates else list(dict.fromkeys(emails))[:10])
    result["phones"] = list(dict.fromkeys(phones))[:5]
    result["site_name"] = first["site_name"] or re.split(r"\s[|\-–—:]\s", first["title"])[0].strip()
    result["text_chars"] = sum(len(p["text"]) for p in pages)
    return result


def fetch_sites(urls, *, max_workers=MAX_CONCURRENT_SITES, progress=None):
    """Fetch independent websites concurrently with a bounded worker pool."""
    results = [None] * len(urls)
    workers = max(1, min(int(max_workers or 1), MAX_CONCURRENT_SITES, len(urls) or 1))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="website-check") as pool:
        futures = {pool.submit(fetch_site, url): i for i, url in enumerate(urls)}
        completed = 0
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception as exc:  # isolate unexpected per-site exceptions
                results[index] = {"url": urls[index], "final_url": urls[index], "reachable": False,
                                  "error": _friendly_error(exc), "pages": [], "failed_pages": [],
                                  "emails": [], "email_candidates": [], "phones": [], "site_name": "", "text_chars": 0,
                                  "javascript_rendered": False, "rendering_error": ""}
            completed += 1
            if progress:
                progress(completed, len(urls), results[index])
    return results


def corpus(site):
    """All text the AI was shown (used to verify its quotes)."""
    parts = []
    for p in site.get("pages", []):
        parts += [p.get("title", ""), p.get("description", ""), " ".join(p.get("headings", [])), p.get("text", "")]
    return " ".join(parts)

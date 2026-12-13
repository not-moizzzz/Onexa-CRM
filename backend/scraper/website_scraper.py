import requests
from config.settings import settings
from enrichment import email_selection
from scraper import website_analyzer


class WebsiteScraper:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = settings.user_agent

    def enrich(self, website, business_name=""):
        # Reuse the richer crawler used by Website Outreach: it follows actual
        # same-site contact/about links, honors the page limit, and filters
        # placeholder addresses consistently. Addresses are ranked by evidence
        # (enrichment.email_selection), never alphabetically.
        site = website_analyzer.fetch_site(website, session=self.s)
        scraped = [{"email": item["email"], "sources": ["website"], "contexts": item.get("placements") or
                    [{"url": url} for url in item.get("source_urls") or []]}
                   for item in site.get("email_candidates") or []]
        if not scraped:
            scraped = [{"email": email, "sources": ["website"], "contexts": []}
                       for email in website_analyzer.clean_emails(site.get("emails") or [])]
        ranked = email_selection.rank(scraped, website=site.get("final_url") or website, business_name=business_name)
        chosen = email_selection.best(ranked)
        phones = site.get("phones") or []
        headings = [heading for page in site.get("pages") or [] for heading in page.get("headings") or []]
        return {
            "email": chosen["email"] if chosen else "",
            "emails": [item["email"] for item in ranked if item["tier"] != "excluded"],
            "email_candidates": scraped,
            "phone": phones[0] if phones else "",
            "services": ", ".join(dict.fromkeys(headings))[:1000],
        }

    def research(self, website):
        """
        Read a prospect's public website for draft personalisation.

        Returns the visible facts (title, description, site name, services from
        page headings, a short text excerpt and the page URLs). Never raises:
        any failure is reported as {"error": ...} with reachable=False so the
        caller can route the lead without aborting a whole draft batch.
        """
        url = str(website or "").strip()
        if not url:
            return {"url": "", "reachable": False, "error": "No website."}
        try:
            site = website_analyzer.fetch_site(url, session=self.s)
        except Exception as exc:  # noqa: BLE001 - reported to the caller, never raised
            return {"url": url, "reachable": False, "error": str(exc)[:300] or exc.__class__.__name__}
        pages = [page for page in site.get("pages") or [] if isinstance(page, dict)]
        if not site.get("reachable") or not pages:
            return {"url": site.get("url") or url, "final_url": site.get("final_url") or url,
                    "reachable": False, "error": site.get("error") or "Website could not be read."}
        home = pages[0]
        headings = [str(h).strip() for page in pages for h in page.get("headings") or [] if str(h).strip()]
        text = " ".join(str(page.get("text") or "") for page in pages).strip()
        return {
            "url": site.get("url") or url,
            "final_url": site.get("final_url") or url,
            "reachable": True,
            "error": "",
            "site_name": str(site.get("site_name") or home.get("site_name") or "")[:200],
            "title": str(home.get("title") or "")[:300],
            "description": str(home.get("description") or "")[:500],
            "services": ", ".join(dict.fromkeys(headings))[:1000],
            "headings": list(dict.fromkeys(headings))[:20],
            "text_excerpt": text[:1500],
            "pages": [str(page.get("url") or "") for page in pages],
        }

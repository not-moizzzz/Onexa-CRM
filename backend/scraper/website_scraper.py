import requests
from config.settings import settings
from scraper import website_analyzer


class WebsiteScraper:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = settings.user_agent

    def enrich(self, website):
        # Reuse the richer crawler used by Website Outreach: it follows actual
        # same-site contact/about links, honors the page limit, and filters
        # placeholder addresses consistently.
        site = website_analyzer.fetch_site(website, session=self.s)
        emails = website_analyzer.clean_emails(site.get("emails") or [])
        phones = site.get("phones") or []
        headings = [heading for page in site.get("pages") or [] for heading in page.get("headings") or []]
        candidates = list(dict.fromkeys(emails))
        return {
            "email": candidates[0] if candidates else "",
            "emails": candidates,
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

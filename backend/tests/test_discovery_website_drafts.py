"""AUD-02 B3/B4: discovery leads with a website get researched WEBSITE drafts.

Isolated temporary SQLite database per test. Website research runs against a
local HTTP server or a stub; AI generation is stubbed. No SMTP, no external
network, no paid APIs.
"""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import database.db as db
import outreach
from database import outreach_db as odb
from models.lead import normalize
from scraper import website_analyzer
from scraper.website_scraper import WebsiteScraper

GOOD_RESEARCH = {
    "url": "https://site.example", "final_url": "https://site.example", "reachable": True, "error": "",
    "site_name": "Site Co", "title": "Site Co Plumbing - Austin emergency plumbers",
    "description": "24/7 residential and commercial plumbing in Austin.",
    "services": "Drain cleaning, Water heaters", "headings": ["Drain cleaning", "Water heaters"],
    "text_excerpt": "We fix pipes.", "pages": ["https://site.example"],
}


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.rstrip("/") in ("", "/"):
            body = (b"<html><head><title>Local Plumbing Co</title>"
                    b"<meta name='description' content='Family plumbing in Austin since 1990.'></head>"
                    b"<body><h1>Drain cleaning</h1><h2>Water heaters</h2><p>We fix pipes fast.</p></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        else:
            body = b"not found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class WebsiteResearchTests(unittest.TestCase):
    """B4: WebsiteScraper.research exists, reads a site, and never raises."""

    def test_research_reads_title_description_and_services_from_a_site(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/"
            with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), \
                 patch.object(website_analyzer, "_ROBOTS_CACHE", {}), \
                 patch.object(website_analyzer, "_render_dynamic_pages", return_value=([], "")):
                result = WebsiteScraper().research(url)
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(result["reachable"], result)
        self.assertEqual(result["error"], "")
        self.assertIn("Local Plumbing Co", result["title"])
        self.assertIn("Family plumbing", result["description"])
        self.assertIn("Drain cleaning", result["services"])
        self.assertIn("Drain cleaning", result["headings"])

    def test_research_reports_fetch_errors_instead_of_raising(self):
        with patch.object(website_analyzer, "fetch_site", side_effect=RuntimeError("connection reset")):
            result = WebsiteScraper().research("https://down.example")
        self.assertFalse(result["reachable"])
        self.assertIn("connection reset", result["error"])

    def test_research_reports_unreachable_site(self):
        with patch.object(website_analyzer, "fetch_site",
                          return_value={"url": "https://x.example", "reachable": False, "error": "HTTP 503", "pages": []}):
            result = WebsiteScraper().research("https://x.example")
        self.assertFalse(result["reachable"])
        self.assertEqual(result["error"], "HTTP 503")

    def test_research_blocks_private_addresses_without_raising(self):
        result = WebsiteScraper().research("http://localhost/")
        self.assertFalse(result["reachable"])
        self.assertTrue(result["error"])


class DiscoveryWebsiteDraftTests(unittest.TestCase):
    """B3: website routing in generate_drafts, plus research-failure fallback."""

    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "website-drafts.sqlite3"
        db.init_db()
        odb.init_outreach()
        self.kinds = []
        self.research_calls = []

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def add_lead(self, tag, website="", website_status=None):
        email = f"info@{tag}-b3.example.org"
        db.upsert_leads([normalize({"business_name": f"{tag} Co", "email": email, "email_status": "VALID",
                                    "website": website, "city": "Austin", "state": "Texas",
                                    "industry": "Plumbing"}, "test")])
        lead = next(row for row in db.get_all() if row["email"] == email)
        if website_status is not None:
            db.update_lead_fields(lead["id"], {"website_status": website_status})
        return lead["id"]

    def generate(self, lead_ids, channel="DISCOVERY", research=None):
        research_by_url = research or {}

        def fake_research(scraper, website):
            self.research_calls.append(website)
            return research_by_url.get(website, GOOD_RESEARCH)

        def fake_build(lead, rtype, pid, account_id, ai=None, *args, kind="bulk", **kwargs):
            self.kinds.append(kind)
            return "Subject", "Body", "template", None

        with patch.object(WebsiteScraper, "research", fake_research), \
             patch.object(outreach, "build_content", fake_build), \
             patch.object(outreach, "_ai_client", lambda factory: None), \
             patch.object(outreach.accounts, "default_account_id", lambda: None):
            return outreach.generate_drafts(lead_ids, None, None, campaign_name="B3", channel=channel)

    def ctx(self, draft_id):
        return odb.get_draft(draft_id)["context"]

    def test_accessible_website_lead_gets_a_researched_website_draft(self):
        lead = self.add_lead("accessible", "https://site.example", "accessible")  # legacy value, read as available
        result = self.generate([lead])
        self.assertEqual(result["created_count"], 1, result)
        ctx = self.ctx(result["created"][0])
        self.assertEqual(ctx["business_lead_type"], "WEBSITE")
        self.assertEqual(ctx["discovery_channel"], "WEBSITE")
        self.assertEqual(ctx["kind"], "website")
        self.assertEqual(ctx["website_status"], "available")
        self.assertEqual(ctx["website_url"], "https://site.example")
        self.assertIn("Site Co Plumbing", ctx["website_summary"])
        self.assertEqual(ctx["website"]["research"]["business_identity"]["website_status"], "available")
        self.assertEqual(self.kinds, ["website"])  # researched-website prompt is used
        self.assertEqual(self.research_calls, ["https://site.example"])
        # The saved legacy value is not rewritten just to change vocabulary.
        self.assertEqual(db.get_by_ids([lead])[0]["website_status"], "accessible")

    def test_unknown_website_status_is_researched_and_routes_to_website(self):
        lead = self.add_lead("unknown", "https://site.example")
        result = self.generate([lead])
        self.assertEqual(self.ctx(result["created"][0])["business_lead_type"], "WEBSITE")
        # Successful research confirms the website.
        self.assertEqual(db.get_by_ids([lead])[0]["website_status"], "available")

    def test_research_failure_skips_the_lead_and_batch_continues(self):
        # AUD-03: an unreadable website is inaccessible, never "without website".
        ids = [self.add_lead("first", "https://ok-one.example"),
               self.add_lead("broken", "https://broken.example"),
               self.add_lead("third", "https://ok-two.example")]
        failed = {"url": "https://broken.example", "reachable": False, "error": "HTTP 503"}
        result = self.generate(ids, research={"https://broken.example": failed})
        self.assertEqual(result["created_count"], 2, result)
        self.assertEqual([item["lead_id"] for item in result["skipped"]], [ids[1]])
        self.assertIn("Website research failed: HTTP 503", result["skipped"][0]["reason"])
        self.assertIn("inaccessible", result["skipped"][0]["reason"])
        by_lead = {odb.get_draft(i)["lead_id"]: self.ctx(i) for i in result["created"]}
        self.assertEqual(set(by_lead), {ids[0], ids[2]})
        self.assertTrue(all(ctx["business_lead_type"] == "WEBSITE" for ctx in by_lead.values()))
        self.assertEqual(self.kinds, ["website", "website"])
        self.assertEqual(db.get_by_ids([ids[1]])[0]["website_status"], "inaccessible")
        self.assertEqual(odb._rows("SELECT * FROM draft_generation_claims"), [])

    def test_saved_inaccessible_website_is_rechecked_and_never_emailed_as_without_website(self):
        down = self.add_lead("down", "https://down.example", "inaccessible")
        back = self.add_lead("back", "https://back.example", "inaccessible")
        failed = {"url": "https://down.example", "reachable": False, "error": "timed out"}
        result = self.generate([down, back], research={"https://down.example": failed})
        self.assertEqual(sorted(self.research_calls), ["https://back.example", "https://down.example"])
        self.assertEqual([item["lead_id"] for item in result["skipped"]], [down])
        self.assertEqual(self.ctx(result["created"][0])["business_lead_type"], "WEBSITE")
        self.assertEqual(db.get_by_ids([back])[0]["website_status"], "available")
        self.assertEqual(db.get_by_ids([down])[0]["website_status"], "inaccessible")

    def test_lead_without_website_url_and_no_evidence_is_not_drafted(self):
        lead = self.add_lead("nosite")
        result = self.generate([lead])
        self.assertEqual(result["created_count"], 0)
        self.assertIn("does not prove the business has no website", result["skipped"][0]["reason"])
        self.assertEqual(self.research_calls, [])

    def test_confirmed_absence_of_website_gets_an_email_draft_without_research(self):
        lead = self.add_lead("nosite", website_status="unavailable")
        result = self.generate([lead])
        ctx = self.ctx(result["created"][0])
        self.assertEqual(ctx["business_lead_type"], "EMAIL")
        self.assertEqual(ctx["website_status"], "unavailable")
        self.assertEqual(self.research_calls, [])

    def test_explicit_website_channel_drafts_accessible_lead(self):
        lead = self.add_lead("explicit", "https://site.example", "accessible")
        result = self.generate([lead], channel="WEBSITE")
        self.assertEqual(result["created_count"], 1, result)
        self.assertEqual(self.ctx(result["created"][0])["business_lead_type"], "WEBSITE")

    def test_explicit_website_channel_skips_lead_when_research_fails(self):
        lead = self.add_lead("explicitfail", "https://broken.example")
        failed = {"url": "https://broken.example", "reachable": False, "error": "HTTP 503"}
        result = self.generate([lead], channel="WEBSITE", research={"https://broken.example": failed})
        self.assertEqual(result["created_count"], 0)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertIn("Website research failed: HTTP 503", result["skipped"][0]["reason"])
        self.assertEqual(odb._rows("SELECT * FROM draft_generation_claims"), [])

    def test_explicit_email_channel_rejects_unknown_and_inaccessible_websites(self):
        unknown = self.add_lead("explicitunknown")
        down = self.add_lead("explicitdown", "https://down.example", "inaccessible")
        result = self.generate([unknown, down], channel="EMAIL")
        self.assertEqual(result["created_count"], 0)
        self.assertEqual(len(result["skipped"]), 2)
        self.assertTrue(all("routes to DISCARDED, not EMAIL" in item["reason"] for item in result["skipped"]))
        self.assertEqual(self.research_calls, [])

    def test_website_drafts_appear_in_the_website_review_list(self):
        from api.outreach_routes import discovery_drafts

        site = self.add_lead("listed", "https://site.example", "accessible")
        mail = self.add_lead("mailonly", website_status="unavailable")
        self.generate([site, mail])
        website_list = discovery_drafts(channel="WEBSITE", status=None)
        email_list = discovery_drafts(channel="EMAIL", status=None)
        self.assertEqual([d["lead_id"] for d in website_list["drafts"]], [site])
        self.assertEqual([d["lead_id"] for d in email_list["drafts"]], [mail])

    def test_website_analysis_feeds_the_website_prompt(self):
        from ai.email_generator import build_website_prompt

        lead = {"business_name": "Site Co", "website": "https://site.example", "industry": "Plumbing",
                "contact_name": "", "email": "info@site.example"}
        analysis = outreach._website_analysis(lead, GOOD_RESEARCH)
        prompt = build_website_prompt(analysis, lead, {"company": "ONEXA", "name": "Team"}, "")
        self.assertIn("24/7 residential and commercial plumbing in Austin.", prompt)
        self.assertIn("Drain cleaning", prompt)
        self.assertIn("Site Co Plumbing - Austin emergency plumbers", prompt)


if __name__ == "__main__":
    unittest.main()

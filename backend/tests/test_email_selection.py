"""AUD-03 Phase 2: business email selection and provider email preservation.

Websites are served by an in-memory fake session; qualification runs on an
isolated temporary SQLite database. No network, no SMTP, no paid APIs.
"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

import database.db as db
import pipeline
from database.discovery_db import upsert_discovered
from enrichment import email_selection as es
from scraper import contact_extractor, website_analyzer
from scraper.website_scraper import WebsiteScraper

SITE = "https://acme-dental.example"


class FakeSession:
    """Serves `pages` ({path: html}); robots.txt allows everything."""

    def __init__(self, pages):
        self.pages = pages
        self.headers = {}

    def get(self, url, **_kwargs):
        path = urlparse(url).path.rstrip("/") or "/"
        body, status, ctype = "", 404, "text/html; charset=utf-8"
        if path == "/robots.txt":
            body, status, ctype = "User-agent: *\nAllow: /", 200, "text/plain"
        elif path in self.pages:
            body, status = self.pages[path], 200
        response = type("Response", (), {})()
        response.url, response.text, response.status_code = url, body, status
        response.headers = {"content-type": ctype}
        return response


def crawl(pages, website=SITE):
    with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), \
         patch.object(website_analyzer, "_ROBOTS_CACHE", {}), \
         patch.object(website_analyzer, "_render_dynamic_pages", lambda *a, **k: ([], "")):
        return website_analyzer.fetch_site(website, session=FakeSession(pages))


def enrich(pages, business_name="Acme Dental", website=SITE):
    scraper = WebsiteScraper()
    scraper.s = FakeSession(pages)
    with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), \
         patch.object(website_analyzer, "_ROBOTS_CACHE", {}), \
         patch.object(website_analyzer, "_render_dynamic_pages", lambda *a, **k: ([], "")):
        return scraper.enrich(website, business_name=business_name)


HOME_WITH_AGENCY_FOOTER = """<html><head><title>Acme Dental | Detroit dentist</title></head><body>
<h1>Acme Dental</h1><p>Family dentistry in Detroit.</p><a href="/contact">Contact us</a>
<footer class="site-footer">Website designed by <a href="mailto:design@bluepixel.agency">BluePixel</a>
 | Hosting support: support@hostgator.com | noreply@acme-dental.example</footer></body></html>"""
CONTACT_PAGE = """<html><body><h1>Contact Acme Dental</h1>
<p>Appointments: <a href="mailto:frontdesk@acme-dental.example">frontdesk@acme-dental.example</a></p>
<p>Careers: careers@acme-dental.example</p></body></html>"""


class EvaluationRulesTests(unittest.TestCase):
    def test_third_party_web_agency_email_is_excluded(self):
        judged = es.evaluate("design@bluepixel.agency", website=SITE, business_name="Acme Dental",
                             sources=["website"], contexts=[{"url": SITE, "footer": True, "mailto": True,
                                                             "before": "Website designed by"}])
        self.assertEqual(judged["tier"], "excluded")
        self.assertIn("web agency", judged["reasons"][0])

    def test_unrelated_domain_without_credit_is_low_and_never_auto_selected(self):
        ranked = es.rank([{"email": "hello@someotherfirm.example", "sources": ["website"],
                           "contexts": [{"url": SITE + "/contact"}]}], website=SITE, business_name="Acme Dental")
        self.assertEqual(ranked[0]["tier"], "low")
        self.assertIsNone(es.best(ranked))

    def test_hosting_and_directory_operator_emails_are_excluded(self):
        for email in ("support@hostgator.com", "help@wix.com", "listings@yelp.com", "support@foursquare.com",
                      "privacy@secureserver.net"):
            self.assertEqual(es.evaluate(email, website=SITE)["tier"], "excluded", email)

    def test_no_reply_and_automated_mailboxes_are_excluded(self):
        for email in ("noreply@acme-dental.example", "no-reply@acme-dental.example", "do-not-reply@acme-dental.example",
                      "mailer-daemon@acme-dental.example", "notifications@acme-dental.example",
                      "wordpress-noreply@acme-dental.example"):
            judged = es.evaluate(email, website=SITE)
            self.assertEqual(judged["tier"], "excluded", email)
            self.assertIn("no-reply", judged["reasons"][0])

    def test_generic_provider_business_email_is_accepted(self):
        for email in ("acmedental@gmail.com", "bookings.acme@outlook.com", "frontdesk@yahoo.com"):
            judged = es.evaluate(email, website=SITE, business_name="Acme Dental")
            self.assertEqual(judged["tier"], "medium", email)
        ranked = es.rank([{"email": "acmedental@gmail.com", "sources": ["website"], "contexts": []}],
                         website=SITE, business_name="Acme Dental")
        self.assertEqual(es.best(ranked)["email"], "acmedental@gmail.com")
        # With no website at all, a Gmail address is still a usable business address.
        self.assertEqual(es.evaluate("bob.plumbing@gmail.com", business_name="Bob Plumbing")["tier"], "medium")

    def test_domain_relevance_uses_the_website_or_the_business_name(self):
        self.assertEqual(es.evaluate("info@acme-dental.example", website=SITE)["tier"], "high")
        self.assertEqual(es.evaluate("info@mail.acme-dental.example", website=SITE)["tier"], "high")
        self.assertEqual(es.evaluate("info@acmedentalgroup.example", website=SITE, business_name="Acme Dental")["tier"], "high")
        self.assertEqual(es.evaluate("info@acme.co.uk", website="https://www.acme.co.uk")["tier"], "high")

    def test_role_addresses_rank_above_admin_mailboxes_and_order_is_not_alphabetical(self):
        ranked = es.rank([
            {"email": "accounts@acme-dental.example", "sources": ["website"], "contexts": [{"url": SITE}]},
            {"email": "careers@acme-dental.example", "sources": ["website"], "contexts": [{"url": SITE}]},
            {"email": "info@acme-dental.example", "sources": ["website"], "contexts": [{"url": SITE}]},
        ], website=SITE, business_name="Acme Dental")
        self.assertEqual(ranked[0]["email"], "info@acme-dental.example")

    def test_same_email_from_several_sources_is_merged_and_scored_higher(self):
        ranked = es.rank([
            {"email": "Info@Acme-Dental.example", "sources": ["Foursquare"]},
            {"email": "info@acme-dental.example", "sources": ["website"], "contexts": [{"url": SITE + "/contact"}]},
            {"email": "mailto:info@acme-dental.example", "sources": ["OpenStreetMap"]},
        ], website=SITE)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["sources"], ["Foursquare", "website", "OpenStreetMap"])
        self.assertIn("confirmed by more than one source", ranked[0]["reasons"])
        single = es.rank([{"email": "info@acme-dental.example", "sources": ["website"],
                           "contexts": [{"url": SITE + "/contact"}]}], website=SITE)
        self.assertGreater(ranked[0]["score"], single[0]["score"])


class ProviderPrecedenceTests(unittest.TestCase):
    def scraped(self, *emails, url=SITE + "/contact"):
        return [{"email": email, "sources": ["website"], "contexts": [{"url": url, "mailto": True}]} for email in emails]

    def test_valid_foursquare_email_is_kept_over_an_unrelated_scraped_email(self):
        email, chosen, ranked, decision = es.choose_email(
            "owner@acme-dental.example", existing_source="Foursquare",
            scraped=self.scraped("design@bluepixel.agency", "hello@someotherfirm.example"),
            website=SITE, business_name="Acme Dental")
        self.assertEqual(email, "owner@acme-dental.example")
        self.assertEqual(chosen["sources"], ["Foursquare"])
        self.assertIn("kept the existing address", decision)
        provenance = es.provenance(ranked, email)
        self.assertEqual([item["email"] for item in provenance if item["selected"]], ["owner@acme-dental.example"])
        self.assertEqual({item["email"] for item in provenance},
                         {"owner@acme-dental.example", "design@bluepixel.agency", "hello@someotherfirm.example"})

    def test_usable_provider_email_is_never_replaced_even_by_a_stronger_scraped_one(self):
        email, _, _, decision = es.choose_email(
            "acmedental@gmail.com", existing_source="Foursquare",
            scraped=self.scraped("info@acme-dental.example"), website=SITE, business_name="Acme Dental")
        self.assertEqual(email, "acmedental@gmail.com")
        self.assertIn("never replaced", decision)

    def test_no_reply_provider_email_is_replaced_by_a_real_business_address(self):
        email, chosen, _, decision = es.choose_email(
            "noreply@acme-dental.example", existing_source="Overture Maps",
            scraped=self.scraped("info@acme-dental.example"), website=SITE)
        self.assertEqual(email, "info@acme-dental.example")
        self.assertEqual(chosen["tier"], "high")
        self.assertIn("not usable", decision)

    def test_unrelated_domain_provider_email_is_replaced_only_by_an_own_domain_address(self):
        weak = es.choose_email("contact@listingsco.example", existing_source="OpenStreetMap",
                               scraped=self.scraped("someone@gmail.com"), website=SITE, business_name="Acme Dental")
        self.assertEqual(weak[0], "contact@listingsco.example")  # gmail is not stronger evidence
        strong = es.choose_email("contact@listingsco.example", existing_source="OpenStreetMap",
                                 scraped=self.scraped("info@acme-dental.example"), website=SITE, business_name="Acme Dental")
        self.assertEqual(strong[0], "info@acme-dental.example")

    def test_no_discovered_email_changes_nothing(self):
        email, chosen, ranked, decision = es.choose_email("", scraped=[], website=SITE)
        self.assertEqual((email, chosen, ranked), ("", None, []))
        self.assertEqual(decision, "no usable candidate found")
        only_excluded = es.choose_email("", scraped=self.scraped("noreply@acme-dental.example"), website=SITE)
        self.assertEqual(only_excluded[0], "")

    def test_same_email_from_provider_and_website_is_one_confirmed_candidate(self):
        email, chosen, ranked, _ = es.choose_email(
            "info@acme-dental.example", existing_source="Foursquare",
            scraped=self.scraped("INFO@acme-dental.example"), website=SITE)
        self.assertEqual(email, "info@acme-dental.example")
        self.assertEqual(len(ranked), 1)
        self.assertEqual(chosen["sources"], ["Foursquare", "website"])


class WebsiteExtractionTests(unittest.TestCase):
    def test_extractor_records_placement_without_changing_the_sorted_list(self):
        found = contact_extractor.extract(HOME_WITH_AGENCY_FOOTER)
        self.assertEqual(found["emails"], sorted(found["emails"]))
        context = found["email_context"]
        self.assertEqual(context["design@bluepixel.agency"]["before"], "Website designed by")
        self.assertTrue(context["design@bluepixel.agency"]["footer"])
        self.assertTrue(context["design@bluepixel.agency"]["mailto"])
        self.assertTrue(context["support@hostgator.com"]["footer"])

    def test_multiple_emails_on_a_business_website_pick_the_contact_page_business_address(self):
        site = crawl({"/": HOME_WITH_AGENCY_FOOTER, "/contact": CONTACT_PAGE})
        candidates = {item["email"]: item for item in site["email_candidates"]}
        self.assertEqual(candidates["design@bluepixel.agency"]["tier"], "excluded")
        self.assertEqual(candidates["noreply@acme-dental.example"]["tier"], "excluded")
        self.assertEqual(candidates["support@hostgator.com"]["tier"], "excluded")
        # Alphabetically "careers@" and "design@" come first; neither is chosen.
        self.assertEqual(site["emails"][0], "frontdesk@acme-dental.example")
        self.assertNotIn("design@bluepixel.agency", site["emails"])
        self.assertNotIn("noreply@acme-dental.example", site["emails"])
        self.assertEqual(enrich({"/": HOME_WITH_AGENCY_FOOTER, "/contact": CONTACT_PAGE})["email"],
                         "frontdesk@acme-dental.example")

    def test_contact_page_email_beats_footer_email(self):
        pages = {
            "/": """<html><body><h1>Acme Dental</h1><a href="/contact">Contact</a>
                <footer>Questions? hello@acme-dental.example</footer></body></html>""",
            "/contact": """<html><body><p>Email us: <a href="mailto:office@acme-dental.example">office@acme-dental.example</a></p></body></html>""",
        }
        site = crawl(pages)
        self.assertEqual(site["emails"][:2], ["office@acme-dental.example", "hello@acme-dental.example"])
        footer = next(item for item in site["email_candidates"] if item["email"] == "hello@acme-dental.example")
        self.assertIn("appears only in the page footer", footer["reasons"])

    def test_agency_email_alone_is_not_selected(self):
        pages = {"/": """<html><body><h1>Acme Dental</h1>
            <footer>Site by <a href="mailto:studio@webcraft.example">WebCraft</a></footer></body></html>"""}
        result = enrich(pages)
        self.assertEqual(result["email"], "")
        self.assertEqual(result["emails"], [])

    def test_generic_provider_email_on_the_website_is_selected(self):
        pages = {"/": """<html><body><h1>Bob's Plumbing</h1>
            <p>Call or email: <a href="mailto:bobsplumbing@gmail.com">bobsplumbing@gmail.com</a></p></body></html>"""}
        self.assertEqual(enrich(pages, business_name="Bob's Plumbing", website="https://bobsplumbing.example")["email"],
                         "bobsplumbing@gmail.com")

    def test_site_without_any_email_returns_nothing(self):
        result = enrich({"/": "<html><body><h1>Acme Dental</h1><p>Call us.</p></body></html>"})
        self.assertEqual((result["email"], result["emails"], result["email_candidates"]), ("", [], []))


class QualificationPreservesProviderEmailTests(unittest.TestCase):
    """End to end through qualify_leads on an isolated database."""

    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "email-selection.sqlite3"
        db.init_db()

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def discover(self, name, email, website=SITE, source="Foursquare", pid="1"):
        run_id = db.start_search_run("dental", "United States", "Michigan", "Wayne", "Detroit", "", 0)
        record = {"business_name": name, "website": website, "email": email, "phone": "+13135550100",
                  "address": f"{pid} Main St, Detroit", "city": "Detroit", "state": "Michigan", "country": "US",
                  "industry": "Dentist", "source": source, "provider_ids": [f"{source.lower()}:{pid}"],
                  "field_sources": {"email": source} if email else {}}
        return upsert_discovered([record], run_id)[0][0]

    def qualify(self, pages):
        scraper = WebsiteScraper()
        scraper.s = FakeSession(pages)
        with patch.object(pipeline, "WebsiteScraper", lambda: scraper), \
             patch.object(pipeline, "load_proposals", lambda: []), \
             patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), \
             patch.object(website_analyzer, "_ROBOTS_CACHE", {}), \
             patch.object(website_analyzer, "_render_dynamic_pages", lambda *a, **k: ([], "")):
            return pipeline.qualify_leads("dentist", "Michigan", "Detroit")

    def test_foursquare_email_survives_qualification_and_provenance_is_saved(self):
        lead_id = self.discover("Acme Dental", "owner@acme-dental.example")
        self.qualify({"/": HOME_WITH_AGENCY_FOOTER, "/contact": CONTACT_PAGE})
        row = db.get_by_ids([lead_id])[0]
        self.assertEqual(row["email"], "owner@acme-dental.example")
        self.assertEqual(row["email_confidence"], "high")
        self.assertIn("kept the existing address", row["email_confidence_reason"])
        provenance = json.loads(row["email_sources"])
        selected = [item for item in provenance if item["selected"]]
        self.assertEqual([(item["email"], item["sources"]) for item in selected],
                         [("owner@acme-dental.example", ["Foursquare"])])
        by_email = {item["email"]: item for item in provenance}
        self.assertEqual(by_email["design@bluepixel.agency"]["tier"], "excluded")
        self.assertEqual(by_email["frontdesk@acme-dental.example"]["sources"], ["website"])

    def test_lead_without_provider_email_gets_the_best_scraped_address(self):
        lead_id = self.discover("Acme Dental", "")
        self.qualify({"/": HOME_WITH_AGENCY_FOOTER, "/contact": CONTACT_PAGE})
        row = db.get_by_ids([lead_id])[0]
        self.assertEqual(row["email"], "frontdesk@acme-dental.example")
        self.assertEqual(row["email_status"], "VALID")  # syntax check by the unchanged qualification rule

    def test_no_discovered_email_leaves_the_lead_without_one(self):
        lead_id = self.discover("Acme Dental", "")
        self.qualify({"/": "<html><body><h1>Acme Dental</h1></body></html>"})
        row = db.get_by_ids([lead_id])[0]
        self.assertEqual(row["email"], "")
        self.assertIn(row["lead_status"], ("REVIEW", "REJECTED"))


if __name__ == "__main__":
    unittest.main()

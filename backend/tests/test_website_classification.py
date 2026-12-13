"""AUD-03 Phase 1: one website-status model and one classification rule.

Eligible categories:
  WEBSITE (Businesses With Websites)    = usable email + website confirmed available
  EMAIL   (Businesses Without Websites) = usable email + confirmed absence (unavailable)
Everything else is DISCARDED (not eligible). A missing URL, a timeout or a
connection failure never proves that a business has no website.

Isolated temporary SQLite database per test; providers and website probes are
faked. No network, no SMTP, no paid APIs.
"""

import itertools
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

import database.db as db
import pipeline
from database import outreach_db as odb
from database.discovery_db import upsert_discovered
from leads import discovery
from leads.discovery import (AVAILABLE, INACCESSIBLE, UNAVAILABLE, UNKNOWN, classify_lead, merge_website_status,
                             website_email_section, website_status_of)
from models.lead import normalize

URL = "https://acme-dental.example"
EMAIL = "info@acme-dental.example"


def lead(website="", status=None, email=EMAIL, email_status="VALID", **extra):
    row = {"business_name": "Acme Dental", "website": website, "email": email, "email_status": email_status, **extra}
    if status is not None:
        row["website_status"] = status
    return row


class FakeResponse:
    def __init__(self, status_code, url=URL):
        self.status_code = status_code
        self.url = url

    def close(self):
        pass


class WebsiteStatusModelTests(unittest.TestCase):
    """The four states, legacy values and their classification."""

    def test_four_states_classify_into_two_eligible_categories_only(self):
        cases = [
            (URL, AVAILABLE, "WEBSITE", "WITH_WEBSITE_EMAIL"),
            ("", UNAVAILABLE, "EMAIL", "WITHOUT_WEBSITE_EMAIL"),
            (URL, INACCESSIBLE, "DISCARDED", "DISCARDED_NO_WEBSITE_EMAIL"),
            (URL, UNKNOWN, "DISCARDED", "DISCARDED_NO_WEBSITE_EMAIL"),
            ("", UNKNOWN, "DISCARDED", "DISCARDED_NO_WEBSITE_EMAIL"),
        ]
        for website, status, expected_type, expected_section in cases:
            with self.subTest(website=website, status=status):
                row = lead(website, status)
                route = classify_lead(row)
                self.assertEqual(route["business_lead_type"], expected_type)
                self.assertEqual(route["website_status"], status)
                self.assertEqual(website_email_section(row)[0], expected_section)

    def test_missing_website_url_is_unknown_not_unavailable(self):
        route = classify_lead(lead(""))
        self.assertEqual(route["website_status"], UNKNOWN)
        self.assertEqual(route["business_lead_type"], "DISCARDED")
        self.assertIn("does not prove", route["eligibility_reason"])
        self.assertNotEqual(website_email_section(lead(""))[0], "WITHOUT_WEBSITE_EMAIL")

    def test_working_website_is_available_and_eligible(self):
        route = classify_lead(lead(URL), website_status=AVAILABLE)
        self.assertEqual((route["business_lead_type"], route["website_status"]), ("WEBSITE", AVAILABLE))

    def test_valid_email_with_confirmed_absence_is_business_without_website(self):
        route = classify_lead(lead("", UNAVAILABLE))
        self.assertEqual((route["business_lead_type"], route["website_status"]), ("EMAIL", UNAVAILABLE))
        self.assertEqual(route["eligibility_reason"], "")

    def test_no_usable_email_is_discarded_in_every_website_state(self):
        for status, (email, email_status) in itertools.product(
                (AVAILABLE, UNAVAILABLE, INACCESSIBLE, UNKNOWN),
                (("", "VALID"), ("not-an-email", "VALID"), (EMAIL, "INVALID"), (EMAIL, "UNKNOWN"), ("x@example.com", "VALID"))):
            website = "" if status == UNAVAILABLE else URL
            with self.subTest(status=status, email=email, email_status=email_status):
                route = classify_lead(lead(website, status, email=email, email_status=email_status))
                self.assertEqual(route["business_lead_type"], "DISCARDED")
                self.assertEqual(route["eligibility_reason"], "No usable email address.")

    def test_phone_only_business_is_discarded(self):
        row = lead("", UNAVAILABLE, email="", phone="+1 313 555 0100")
        self.assertEqual(classify_lead(row)["business_lead_type"], "DISCARDED")
        self.assertEqual(website_email_section(row)[0], "DISCARDED_NO_WEBSITE_EMAIL")

    def test_manually_discarded_lead_stays_discarded_even_when_otherwise_eligible(self):
        for website, status in ((URL, AVAILABLE), ("", UNAVAILABLE)):
            row = lead(website, status, lead_status="DISCARDED")
            route = classify_lead(row)
            self.assertEqual(route["business_lead_type"], "DISCARDED")
            self.assertEqual(route["eligibility_reason"], "Manually discarded.")
            self.assertEqual(website_email_section(row)[0], "DISCARDED_NO_WEBSITE_EMAIL")

    def test_legacy_saved_values_are_read_without_rewriting(self):
        self.assertEqual(website_status_of(lead(URL, "accessible")), AVAILABLE)
        self.assertEqual(website_status_of(lead(URL, "inaccessible")), INACCESSIBLE)
        self.assertEqual(website_status_of(lead("", "missing")), UNKNOWN)  # "missing" was never evidence
        self.assertEqual(website_status_of(lead("", "confirmed_absent")), UNAVAILABLE)
        self.assertEqual(website_status_of(lead("", "no_website_confirmed")), UNAVAILABLE)
        self.assertEqual(website_status_of(lead(URL, "")), UNKNOWN)
        self.assertEqual(website_status_of(lead(URL, "something-else")), UNKNOWN)

    def test_status_that_contradicts_the_saved_url_is_unknown(self):
        self.assertEqual(website_status_of(lead(URL, UNAVAILABLE)), UNKNOWN)  # a URL contradicts absence
        self.assertEqual(website_status_of(lead("", AVAILABLE)), UNKNOWN)
        self.assertEqual(website_status_of(lead("", INACCESSIBLE)), UNKNOWN)
        self.assertEqual(website_status_of(lead("not a url", AVAILABLE)), UNKNOWN)
        self.assertEqual(classify_lead(lead(URL, UNAVAILABLE))["business_lead_type"], "DISCARDED")

    def test_no_unknown_or_inaccessible_business_is_ever_without_website(self):
        """Exhaustive check across URL, saved status, fresh probe and email states."""
        websites = ("", URL, "not a url")
        saved = (None, "", "available", "accessible", "unavailable", "confirmed_absent",
                 "inaccessible", "unknown", "missing", "junk")
        probes = (dict(), dict(website_status=AVAILABLE), dict(website_status=INACCESSIBLE),
                  dict(website_status=UNKNOWN), dict(website_status=UNAVAILABLE),
                  dict(website_accessible=True), dict(website_accessible=False), dict(website_accessible=None))
        emails = ((EMAIL, "VALID"), (EMAIL, "VERIFIED"), (EMAIL, "UNKNOWN"), ("", "VALID"))
        manual = ("", "DISCARDED", "QUALIFIED")
        for website, status, probe, (email, email_status), lead_status in itertools.product(
                websites, saved, probes, emails, manual):
            row = lead(website, status, email=email, email_status=email_status, lead_status=lead_status)
            route = classify_lead(row, **probe)
            effective = route["website_status"]
            self.assertIn(effective, (AVAILABLE, UNAVAILABLE, INACCESSIBLE, UNKNOWN))
            if route["business_lead_type"] == "EMAIL":
                self.assertEqual(effective, UNAVAILABLE, (row, probe))
                self.assertFalse(discovery.usable_website(website), (row, probe))
            if route["business_lead_type"] == "WEBSITE":
                self.assertEqual(effective, AVAILABLE, (row, probe))
            if effective in (UNKNOWN, INACCESSIBLE) or lead_status == "DISCARDED":
                self.assertEqual(route["business_lead_type"], "DISCARDED", (row, probe))
            section = website_email_section(row, probe.get("website_status"))[0]
            if section == "WITHOUT_WEBSITE_EMAIL":
                self.assertEqual(website_status_of(row, probe.get("website_status")), UNAVAILABLE)


class WebsiteProbeTests(unittest.TestCase):
    """check_website: failures are inaccessible, never unavailable."""

    def setUp(self):
        discovery._WEBSITE_CACHE.clear()

    def tearDown(self):
        discovery._WEBSITE_CACHE.clear()

    def probe(self, **head):
        with patch.object(discovery.requests, "head", **head) as mocked, \
             patch.object(discovery.requests, "get", side_effect=AssertionError("unexpected GET")):
            return discovery.check_website(URL), mocked

    def test_working_website_is_available(self):
        status, _ = self.probe(return_value=FakeResponse(200))
        self.assertEqual(status, AVAILABLE)
        self.assertEqual(classify_lead(lead(URL), website_status=status)["business_lead_type"], "WEBSITE")

    def test_website_timeout_is_inaccessible_and_not_without_website(self):
        status, _ = self.probe(side_effect=requests.Timeout("read timed out"))
        self.assertEqual(status, INACCESSIBLE)
        route = classify_lead(lead(URL), website_status=status)
        self.assertEqual(route["business_lead_type"], "DISCARDED")
        self.assertNotEqual(website_email_section(lead(URL), status)[0], "WITHOUT_WEBSITE_EMAIL")

    def test_connection_failure_is_inaccessible_and_not_without_website(self):
        status, _ = self.probe(side_effect=requests.ConnectionError("connection refused"))
        self.assertEqual(status, INACCESSIBLE)
        self.assertEqual(classify_lead(lead(URL), website_status=status)["business_lead_type"], "DISCARDED")

    def test_http_error_is_inaccessible(self):
        for code in (404, 500, 503):
            discovery._WEBSITE_CACHE.clear()
            status, _ = self.probe(return_value=FakeResponse(code))
            self.assertEqual(status, INACCESSIBLE, code)

    def test_missing_or_invalid_url_is_unknown_and_not_probed(self):
        for value in ("", None, "not a url"):
            with patch.object(discovery.requests, "head", side_effect=AssertionError("must not probe")):
                self.assertEqual(discovery.check_website(value), UNKNOWN)

    def test_boolean_helper_is_true_only_when_available(self):
        with patch.object(discovery.requests, "head", side_effect=requests.Timeout("slow")):
            self.assertFalse(discovery.website_accessible(URL))
        discovery._WEBSITE_CACHE.clear()
        with patch.object(discovery.requests, "head", return_value=FakeResponse(200)):
            self.assertTrue(discovery.website_accessible(URL))


class StatusPrecedenceTests(unittest.TestCase):
    """An automatic check never undoes a verified status."""

    def test_merge_rules(self):
        table = [
            # stored, observed, kept
            (UNKNOWN, AVAILABLE, AVAILABLE),
            (UNKNOWN, INACCESSIBLE, INACCESSIBLE),
            (INACCESSIBLE, AVAILABLE, AVAILABLE),
            (AVAILABLE, INACCESSIBLE, AVAILABLE),      # a timeout never undoes a confirmed website
            (AVAILABLE, UNKNOWN, AVAILABLE),
            (UNAVAILABLE, INACCESSIBLE, UNAVAILABLE),  # nor a confirmed absence
            (UNAVAILABLE, UNKNOWN, UNAVAILABLE),
            (UNAVAILABLE, AVAILABLE, AVAILABLE),       # a working website outweighs absence evidence
            ("", INACCESSIBLE, INACCESSIBLE),
            ("accessible", INACCESSIBLE, AVAILABLE),   # legacy verified value
            ("missing", INACCESSIBLE, INACCESSIBLE),
        ]
        for stored, observed, kept in table:
            with self.subTest(stored=stored, observed=observed):
                self.assertEqual(merge_website_status(stored, observed), kept)


class DiscoveryPersistenceTests(unittest.TestCase):
    """Discovery and the API apply the same rule to saved leads."""

    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "classification.sqlite3"
        db.init_db()
        odb.init_outreach()

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def saved(self, lead_id):
        return db.get_by_ids([lead_id])[0]

    def discovered(self, provider_id, website=URL, status=None, **extra):
        record = {"business_name": "Acme Dental", "address": "100 Main St, Detroit", "website": website,
                  "provider_ids": [provider_id], "email": EMAIL, **extra}
        if status is not None:
            record["website_status"] = status
        return record

    def test_rediscovery_never_overwrites_a_verified_status_with_a_failed_probe(self):
        lead_id = upsert_discovered([self.discovered("fsq:1", status=AVAILABLE)], 1)[0][0]
        upsert_discovered([self.discovered("fsq:1", status=INACCESSIBLE)], 2)
        self.assertEqual(self.saved(lead_id)["website_status"], AVAILABLE)

        absent = upsert_discovered([self.discovered("fsq:2", website="", status=UNAVAILABLE)], 3)[0][0]
        upsert_discovered([self.discovered("fsq:2", website="", status=UNKNOWN)], 4)
        self.assertEqual(self.saved(absent)["website_status"], UNAVAILABLE)

    def test_rediscovery_resolves_unknown_and_recovers_inaccessible(self):
        lead_id = upsert_discovered([self.discovered("fsq:1", status=UNKNOWN)], 1)[0][0]
        upsert_discovered([self.discovered("fsq:1", status=INACCESSIBLE)], 2)
        self.assertEqual(self.saved(lead_id)["website_status"], INACCESSIBLE)
        upsert_discovered([self.discovered("fsq:1", status=AVAILABLE)], 3)
        self.assertEqual(self.saved(lead_id)["website_status"], AVAILABLE)

    def test_probe_of_a_different_url_does_not_change_the_saved_status(self):
        lead_id = upsert_discovered([self.discovered("fsq:1", status=INACCESSIBLE)], 1)[0][0]
        upsert_discovered([self.discovered("fsq:1", website="https://other.example", status=AVAILABLE)], 2)
        row = self.saved(lead_id)
        self.assertEqual((row["website"], row["website_status"]), (URL, INACCESSIBLE))

    def test_legacy_saved_value_is_not_rewritten_when_nothing_changes(self):
        lead_id = upsert_discovered([self.discovered("fsq:1")], 1)[0][0]
        db.update_lead_fields(lead_id, {"website_status": "accessible"})
        upsert_discovered([self.discovered("fsq:1", status=INACCESSIBLE)], 2)
        self.assertEqual(self.saved(lead_id)["website_status"], "accessible")

    def run_discovery(self, records, probe):
        merged = [dict(record) for record in records]

        def fake_discover(*args, **kwargs):
            return merged, {"providers": {"Foursquare": {"status": "success"}}, "provider_errors": {},
                            "raw_total": len(merged), "returned": len(merged), "duplicates": 0,
                            "unique": len(merged), "regions_searched": 1, "partial": False, "area": {},
                            "outside_boundary": 0, "not_configured": []}

        with patch.object(pipeline.discovery_engine, "discover", fake_discover), \
             patch.object(discovery, "check_website", probe):
            result = pipeline.find_businesses("dental", "United States", "Michigan", "Wayne County", "Detroit", "", 0)
        return {row["business_name"]: row for row in result["leads"]}

    def provider_record(self, name, website, provider_id):
        return {"business_name": name, "website": website, "email": f"info@{provider_id}.example.org",
                "email_status": "VALID", "address": f"{provider_id} Main St", "latitude": 42.33, "longitude": -83.04,
                "source": "Foursquare", "provider_id": f"foursquare:{provider_id}", "provider_ids": [f"foursquare:{provider_id}"]}

    def test_find_businesses_never_puts_timeouts_or_missing_urls_in_without_websites(self):
        def probe(url, **kwargs):
            return {"https://up.example": AVAILABLE}.get(url, INACCESSIBLE)  # everything else timed out

        rows = self.run_discovery([
            self.provider_record("Up Co", "https://up.example", "up"),
            self.provider_record("Slow Co", "https://slow.example", "slow"),
            self.provider_record("No Url Co", "", "nourl"),
        ], probe)
        self.assertEqual(rows["Up Co"]["website_email_section"], "WITH_WEBSITE_EMAIL")
        self.assertEqual(rows["Up Co"]["website_status"], AVAILABLE)
        self.assertEqual(rows["Slow Co"]["website_status"], INACCESSIBLE)
        self.assertEqual(rows["No Url Co"]["website_status"], UNKNOWN)
        for name in ("Slow Co", "No Url Co"):
            self.assertEqual(rows[name]["website_email_section"], "DISCARDED_NO_WEBSITE_EMAIL", name)
            self.assertNotEqual(rows[name]["business_lead_type"], "EMAIL", name)
        self.assertEqual(self.saved(rows["Slow Co"]["id"])["website_status"], INACCESSIBLE)

    def test_find_businesses_keeps_a_confirmed_website_when_a_later_probe_times_out(self):
        record = self.provider_record("Up Co", "https://up.example", "up")
        first = self.run_discovery([record], lambda url, **k: AVAILABLE)["Up Co"]
        again = self.run_discovery([record], lambda url, **k: INACCESSIBLE)["Up Co"]
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(again["website_status"], AVAILABLE)
        self.assertEqual(again["website_email_section"], "WITH_WEBSITE_EMAIL")

    def test_existing_manually_discarded_lead_is_preserved_by_rediscovery(self):
        record = self.provider_record("Up Co", "https://up.example", "up")
        lead_id = self.run_discovery([record], lambda url, **k: AVAILABLE)["Up Co"]["id"]
        db.discard_lead(lead_id, reason="Not a fit", note="manual exclusion")
        row = self.run_discovery([record], lambda url, **k: AVAILABLE)["Up Co"]
        self.assertEqual(row["id"], lead_id)
        self.assertEqual(row["lead_status"], "DISCARDED")
        self.assertEqual(row["business_lead_type"], "DISCARDED")
        self.assertEqual(row["website_email_section"], "DISCARDED_NO_WEBSITE_EMAIL")
        saved = self.saved(lead_id)
        self.assertEqual((saved["lead_status"], saved["discard_reason"]), ("DISCARDED", "Not a fit"))
        self.assertEqual([item["reason"] for item in db.get_discard_history(lead_id)], ["Not a fit"])

    def test_api_lists_and_campaign_selection_use_the_same_rule(self):
        from api.main import _current_lead_category
        from api.outreach_routes import CampaignLeadSelection, discovery_campaign_selection, discovery_leads

        rows = [
            normalize({"business_name": "Up Co", "website": "https://up.example", "email": "info@up.example.org",
                       "email_status": "VALID", "website_status": "accessible"}, "test"),
            normalize({"business_name": "Absent Co", "email": "info@absent.example.org", "email_status": "VALID",
                       "website_status": UNAVAILABLE}, "test"),
            normalize({"business_name": "Missing Url Co", "email": "info@missing.example.org", "email_status": "VALID",
                       "website_status": "missing"}, "test"),
            normalize({"business_name": "Down Co", "website": "https://down.example", "email": "info@down.example.org",
                       "email_status": "VALID", "website_status": INACCESSIBLE}, "test"),
            normalize({"business_name": "Discarded Co", "email": "info@discarded.example.org", "email_status": "VALID",
                       "website_status": UNAVAILABLE}, "test"),
        ]
        db.upsert_leads(rows)
        ids = {row["business_name"]: row["id"] for row in db.get_all()}
        db.discard_lead(ids["Discarded Co"], reason="Not a fit")

        by_name = {row["business_name"]: row for row in (_current_lead_category(r) for r in db.get_all())}
        self.assertEqual({name: row["business_lead_type"] for name, row in by_name.items()}, {
            "Up Co": "WEBSITE", "Absent Co": "EMAIL", "Missing Url Co": "DISCARDED",
            "Down Co": "DISCARDED", "Discarded Co": "DISCARDED"})

        with patch.object(discovery, "check_website", side_effect=AssertionError("no probe in the section list")):
            without = discovery_leads(category="WITHOUT_WEBSITE_EMAIL", q="", limit=None, offset=0)
            excluded = discovery_leads(category="DISCARDED_NO_WEBSITE_EMAIL", q="", limit=None, offset=0)
        self.assertEqual([row["business_name"] for row in without["leads"]], ["Absent Co"])
        self.assertEqual(sorted(row["business_name"] for row in excluded["leads"]), ["Down Co", "Missing Url Co"])
        self.assertTrue(all(not row["draft_eligible"] for row in excluded["leads"]))

        with patch.object(discovery, "check_website", side_effect=lambda url, **k: INACCESSIBLE):
            email_route = discovery_leads(category="EMAIL", q="", limit=None, offset=0)
            website_route = discovery_leads(category="WEBSITE", q="", limit=None, offset=0)
        self.assertEqual([row["business_name"] for row in email_route["leads"]], ["Absent Co"])
        # A failed live probe does not undo the confirmed website.
        self.assertEqual([row["business_name"] for row in website_route["leads"]], ["Up Co"])

        with patch.object(discovery, "check_website", side_effect=AssertionError("no probe here")):
            selection = discovery_campaign_selection(CampaignLeadSelection(lead_ids=list(ids.values())))
        self.assertEqual(sorted(row["business_name"] for row in selection["leads"]), ["Absent Co", "Up Co"])
        rejected = {row["business_name"]: row for row in selection["rejected"]}
        self.assertEqual(sorted(rejected), ["Discarded Co", "Down Co", "Missing Url Co"])
        self.assertEqual(rejected["Missing Url Co"]["website_status"], UNKNOWN)
        self.assertEqual(rejected["Down Co"]["website_status"], INACCESSIBLE)
        self.assertEqual(rejected["Discarded Co"]["reason"], "Manually discarded.")


if __name__ == "__main__":
    unittest.main()

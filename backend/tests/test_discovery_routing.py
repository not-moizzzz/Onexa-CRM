import unittest
import os
import sys
import tempfile
import inspect
import unittest.mock
from pathlib import Path

from leads.discovery import classify_lead, information_confidence, usable_email, usable_website


class DiscoveryRoutingTests(unittest.TestCase):
    def test_outreach_module_has_verified_email_validator_for_campaign_generation(self):
        import outreach

        self.assertTrue(outreach.usable_email("hello@business.test", status="VALID", verified=True))
        self.assertFalse(outreach.usable_email("hello@business.test", status="UNKNOWN", verified=False))
        self.assertEqual(
            outreach.classify_lead(
                {"email": "hello@business.test", "email_status": "VALID"},
                email_verified=True,
            )["business_lead_type"],
            "EMAIL",
        )
        self.assertEqual(outreach.information_confidence({"business_name": "Example"}), "LOW")

    def test_campaign_generation_runtime_helpers_are_imported(self):
        import outreach

        required = ("classify_lead", "information_confidence", "usable_email", "website_accessible")
        for name in required:
            with self.subTest(helper=name):
                self.assertTrue(callable(getattr(outreach, name, None)))
        self.assertIn("information_confidence(lead, facts)", inspect.getsource(outreach.generate_drafts))

    def test_campaign_generation_keeps_website_category_for_provisional_probe(self):
        import outreach

        lead = {
            "website": "https://offline.test",
            "email": "hello@offline.test",
            "email_status": "VERIFIED",
        }
        with unittest.mock.patch.object(outreach, "website_accessible", return_value=False):
            routed = outreach.classify_lead(
                lead,
                website_accessible=False,
                email_verified=True,
            )["business_lead_type"]
        self.assertEqual(routed, "EMAIL")

    def route(self, website, email, phone, status="VALID", accessible=None):
        return classify_lead({"website": website, "email": email, "phone": phone, "email_status": status}, website_accessible=accessible)["business_lead_type"]

    def test_exact_routing_matrix(self):
        self.assertEqual(self.route("https://site.test", "a@b.test", "1", accessible=True), "WEBSITE")
        self.assertEqual(self.route("https://site.test", "a@b.test", "", accessible=True), "WEBSITE")
        self.assertEqual(self.route("https://site.test", "", "1", accessible=True), "CONTACT")
        self.assertEqual(self.route("https://site.test", "", "", accessible=True), "DISCARDED")
        self.assertEqual(self.route("", "a@b.test", "1"), "EMAIL")
        self.assertEqual(self.route("", "a@b.test", ""), "EMAIL")
        self.assertEqual(self.route("", "", "1"), "CONTACT")
        self.assertEqual(self.route("", "", ""), "DISCARDED")

    def test_invalid_email_and_failed_website_are_unavailable(self):
        self.assertEqual(self.route("https://site.test", "bad", "1"), "CONTACT")
        self.assertEqual(self.route("https://site.test", "a@b.test", "1", accessible=False), "EMAIL")
        self.assertEqual(self.route("https://site.test", "a@b.test", "1"), "EMAIL")
        self.assertFalse(usable_email("a@example.com"))
        self.assertFalse(usable_website("not a url"))
        self.assertTrue(usable_website("https://site.test"))

    def test_confidence_uses_evidence_not_score(self):
        self.assertEqual(information_confidence({"business_name": "Cafe"}), "LOW")
        self.assertEqual(information_confidence({"business_name": "Cafe", "city": "Lahore", "industry": "Cafe"}, ["Cafe listing"]), "MEDIUM")

    def test_classification_exactly_one_category_and_unverified_is_unusable(self):
        cases = [
            ({"website": "https://site.test", "email": "x@y.test", "email_status": "VALID"}, True, "WEBSITE"),
            ({"website": "", "email": "x@y.test", "email_status": "VERIFIED"}, None, "EMAIL"),
            ({"website": "https://site.test", "email": "bad", "phone": "123", "email_status": "INVALID"}, True, "CONTACT"),
            ({"email": "", "phone": ""}, None, "DISCARDED"),
            ({"email": "x@y.test", "email_status": "UNKNOWN", "phone": "123"}, None, "CONTACT"),
        ]
        for lead, accessible, expected in cases:
            result = classify_lead(lead, website_accessible=accessible)
            self.assertEqual(result["business_lead_type"], expected)

    def test_contact_history_does_not_change_classification(self):
        lead = {"website": "", "email": "a@b.test", "phone": "", "email_status": "VALID"}
        before = classify_lead(lead)
        lead["email_sent"] = 1
        lead["campaign_id"] = "old-campaign"
        self.assertEqual(classify_lead(lead), before)

    def test_existing_contact_history_does_not_hide_discovery(self):
        # Exercise the read endpoint against a private temporary SQLite DB.
        os.environ["DATABASE_PATH"] = str(Path(tempfile.mkdtemp()) / "leads.sqlite")
        os.environ["AUTH_ENABLED"] = "false"
        import config.settings as config_settings
        from fastapi.testclient import TestClient
        from api.main import app
        import database.db as db
        from models.lead import normalize

        original = config_settings.settings.database_path
        object.__setattr__(config_settings.settings, "database_path", Path(os.environ["DATABASE_PATH"]))
        original_auth = config_settings.settings.auth_enabled
        object.__setattr__(config_settings.settings, "auth_enabled", False)
        try:
            db.init_db()
            rows = [
                normalize({"business_name": "Web Co", "website": "https://web.test", "email": "web@web.test", "email_status": "VALID", "phone": "111"}, "test"),
                normalize({"business_name": "Email Co", "email": "email@email.test", "email_status": "VALID"}, "test"),
                normalize({"business_name": "Phone Co", "phone": "222"}, "test"),
                normalize({"business_name": "No Contact Co"}, "test"),
            ]
            db.upsert_leads(rows)
            with TestClient(app) as client:
                from unittest.mock import patch
                with patch("leads.discovery.website_accessible", return_value=True):
                    result = client.get("/api/discovery/leads?category=EMAIL")
                self.assertEqual(result.status_code, 200)
                self.assertEqual([row["business_name"] for row in result.json()["leads"]], ["Email Co"])
                with patch("leads.discovery.website_accessible", return_value=True):
                    all_rows = client.get("/api/discovery/leads")
                self.assertEqual(all_rows.status_code, 200)
                by_name = {row["business_name"]: row for row in all_rows.json()["leads"]}
                for name in ("Web Co", "Email Co", "Phone Co", "No Contact Co"):
                    self.assertIn(name, by_name)
                self.assertEqual(by_name["Phone Co"]["business_lead_type"], "CONTACT")
                self.assertEqual({row["business_lead_type"] for row in by_name.values()}, {"WEBSITE", "EMAIL", "CONTACT", "DISCARDED"})
                self.assertEqual(sum(1 for row in by_name.values() if row["business_lead_type"] in {"WEBSITE", "EMAIL", "CONTACT", "DISCARDED"}), len(by_name))
        finally:
            object.__setattr__(config_settings.settings, "database_path", original)
            object.__setattr__(config_settings.settings, "auth_enabled", original_auth)

    def test_campaign_selection_does_not_block_on_website_probe_for_verified_email(self):
        os.environ["DATABASE_PATH"] = str(Path(tempfile.mkdtemp()) / "leads.sqlite")
        os.environ["AUTH_ENABLED"] = "false"
        import config.settings as config_settings
        from fastapi.testclient import TestClient
        from api.main import app
        import database.db as db
        from models.lead import normalize
        from unittest.mock import patch

        original = config_settings.settings.database_path
        original_auth = config_settings.settings.auth_enabled
        object.__setattr__(config_settings.settings, "database_path", Path(os.environ["DATABASE_PATH"]))
        object.__setattr__(config_settings.settings, "auth_enabled", False)
        try:
            db.init_db()
            db.upsert_leads([
                normalize({
                    "business_name": "Verified Email Business",
                    "website": "https://slow-or-offline.test",
                    "email": "hello@business.test",
                    "email_status": "VALID",
                }, "test")
            ])
            lead_id = db.get_all()[0]["id"]
            with TestClient(app) as client, patch("leads.discovery.website_accessible", side_effect=AssertionError("unexpected website probe")) as website_probe:
                result = client.post("/api/discovery/campaign-selection", json={"lead_ids": [lead_id]})

            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["rejected"], [])
            self.assertEqual(result.json()["leads"][0]["id"], lead_id)
            website_probe.assert_not_called()
        finally:
            object.__setattr__(config_settings.settings, "database_path", original)
            object.__setattr__(config_settings.settings, "auth_enabled", original_auth)

if __name__ == "__main__":
    unittest.main()

"""Focused API coverage for directory-only Business Intelligence analysis."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from tests import fakes
fakes.ensure_genai_importable()

TMP = tempfile.mkdtemp(prefix="onexa-directory-bi-test-")
os.environ.update({
    "DATABASE_PATH": os.path.join(TMP, "leads.db"),
    "EXPORT_DIR": os.path.join(TMP, "exports"),
    "GEMINI_API_KEY": "mock-gemini-key",
    "AUTH_ENABLED": "false",
    "DRY_RUN": "true",
    "SMTP_HOST": "127.0.0.1",
    "SMTP_PORT": "1",
    "CORS_ORIGINS": "http://localhost:3000",
})

from fastapi import HTTPException
from api import workflow_routes
from api.workflow_routes import AnalyzeLeadIn, WebsiteDraftIn
from database import outreach_db as odb
import database.db as db
import outreach_workflows
fakes.patch_gemini()


class DirectoryAnalysisApiTests(unittest.TestCase):
    def setUp(self):
        fakes.FakeGemini.calls.clear()
        db.init_db()
        odb.init_outreach()

    def analyze(self, lead_id):
        return workflow_routes.directory_lead_analyze(lead_id, AnalyzeLeadIn())

    def make_lead(self, category="EMAIL", **fields):
        values = {
            "business_name": "Dayton Composite Decks",
            "industry": "Deck builder",
            "description": "They build composite decks in Dayton, Ohio.",
            "city": "Dayton", "state": "Ohio", "country": "United States", "address": "7 Main Street",
            "services": "Composite deck installation", "contact_name": "Riley Smith", "job_title": "Owner",
            "phone": "(937) 555-0198", "website": "",
            "business_lead_type": category, "website_status": "missing",
            "lead_status": "NEW", "email": "", "email_status": "UNKNOWN",
        }
        values.update(fields)
        return db.insert_lead(values)

    def test_email_and_contact_directory_leads_use_shared_pipeline_without_changing_classification(self):
        email_id = self.make_lead(email="directory@dayton.test", email_status="VALID")
        contact_id = self.make_lead(category="CONTACT")
        email_result = self.analyze(email_id)
        contact_result = self.analyze(contact_id)
        for expected, result, lead_id in (("EMAIL", email_result, email_id), ("CONTACT", contact_result, contact_id)):
            self.assertEqual(result["lead"]["id"], lead_id)
            self.assertEqual(result["intelligence"]["status"], "complete")
            self.assertEqual(result["analysis"]["business_identity"]["website_status"], "unknown")
            self.assertEqual(result["lead"]["business_lead_type"], expected)
            self.assertEqual(result["lead"]["lead_status"], "NEW")
            self.assertEqual(result["site"]["url"], "")
        prompts = fakes.FakeGemini.calls
        self.assertEqual(len(prompts), 8)
        prompt1 = next(p for p in prompts if p.startswith("You are ONEXA's Business Research"))
        prompt2 = next(p for p in prompts if "PROMPT 1 VERIFIED BUSINESS RESEARCH" in p)
        prompt3 = next(p for p in prompts if "PROMPT 2 INDEPENDENT OPPORTUNITY ASSESSMENTS" in p)
        self.assertIn("Dayton Composite Decks", prompt1)
        self.assertIn("website presence is unknown", prompt1)
        self.assertIn("Composite deck installation", prompt1)
        self.assertIn("7 Main Street", prompt1)
        self.assertIn("Riley Smith", prompt1)
        self.assertIn('"business_name": "Dayton Composite Decks"', prompt2)
        self.assertIn('"website_digital"', prompt3)
        self.assertIn('"automation"', prompt3)

    def test_contact_lead_cannot_become_email_draft_eligible_from_analysis(self):
        lead_id = self.make_lead(category="CONTACT")
        self.analyze(lead_id)
        with self.assertRaises(HTTPException) as error:
            workflow_routes.website_draft(lead_id, WebsiteDraftIn(recipient_email="contact@dayton.test"))
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("Contact Leads are not eligible", error.exception.detail)

    def test_confirmed_website_absence_and_historical_override_are_preserved(self):
        previous = {"workflow": "business_research_intelligence", "version": 1, "status": "incomplete",
                    "manual_override": {"decision": "not_relevant", "note": "Team review"},
                    "historical_analyses": [{"analyzed_at": "2025-01-01", "status": "complete"}]}
        lead_id = self.make_lead(category="CONTACT", website_status="confirmed_absent", lead_status="REVIEW", ai_analysis=previous)
        result = self.analyze(lead_id)
        self.assertEqual(result["analysis"]["business_identity"]["website_status"], "unavailable")
        self.assertEqual(result["lead"]["business_lead_type"], "CONTACT")
        self.assertEqual(result["lead"]["lead_status"], "REVIEW")
        self.assertEqual(result["intelligence"]["manual_override"]["decision"], "not_relevant")
        saved = result["lead"]["ai_analysis"]
        if isinstance(saved, str):
            import json
            saved = json.loads(saved)
        self.assertTrue(saved["historical_analyses"])
        self.assertIn("Website absence evidence: explicitly confirmed", fakes.FakeGemini.calls[0])

    def test_explicit_absence_in_directory_description_is_unavailable_not_unknown(self):
        lead_id = self.make_lead(description="This business does not have an official website.")
        result = self.analyze(lead_id)
        self.assertEqual(result["analysis"]["business_identity"]["website_status"], "unavailable")
        self.assertIn("Website absence evidence: explicitly confirmed", fakes.FakeGemini.calls[0])

    def test_insufficient_directory_details_do_not_create_final_recommendation(self):
        lead_id = self.make_lead(business_name="Unidentified Listing", industry="", description="", city="", state="", country="", phone="")
        result = self.analyze(lead_id)
        self.assertEqual(result["intelligence"]["status"], "incomplete")
        self.assertIsNone(result["intelligence"]["prospect_assessment"])
        self.assertEqual(result["lead"]["business_lead_type"], "EMAIL")

    def test_rejects_other_categories_and_leads_with_a_saved_website(self):
        website_id = self.make_lead(category="WEBSITE", website="https://dayton.example")
        discarded_id = self.make_lead(category="DISCARDED")
        for lead_id in (website_id, discarded_id):
            with self.assertRaises(HTTPException) as error:
                self.analyze(lead_id)
            self.assertEqual(error.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()

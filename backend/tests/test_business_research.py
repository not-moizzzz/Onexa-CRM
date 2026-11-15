import unittest
import json

from ai import business_research


class BusinessResearchTests(unittest.TestCase):
    def setUp(self):
        self.site = {
            "url": "https://northwind.example",
            "final_url": "https://northwind.example",
            "reachable": True,
            "pages": [{
                "url": "https://northwind.example/about",
                "title": "About Northwind",
                "description": "Architecture studio in Austin.",
                "headings": ["Residential architecture"],
                "text": "Northwind Architects designs custom homes for Austin families.",
            }],
            "site_name": "Northwind Architects",
            "text_chars": 71,
        }
        self.raw = {
            "business_identity": {
                "business_name": "Northwind Architects", "industry": "Architecture", "business_model": "Service provider",
                "location": "Austin", "website_status": "available",
            },
            "business_understanding": {
                "description": "Architecture studio.", "main_services": ["Custom home design"],
                "target_customers": ["Austin families"], "service_area": ["Austin"],
            },
            "digital_presence": {
                "website_url": "https://northwind.example", "website_features": [],
                "customer_interaction_features": [], "observed_limitations": [],
            },
            "technology_research": {
                "observable_processes": [], "potential_technology_opportunities": [],
                "unknown_information": ["Booking process"],
            },
            "evidence": [{
                "finding": "Northwind Architects designs custom homes for Austin families.",
                "source": "https://northwind.example/about", "evidence_type": "verified_fact",
            }],
            "research_quality": {"confidence": "medium", "missing_information": [], "research_complete": True},
        }

    def test_prompt_is_research_only_and_has_no_sales_decision_fields(self):
        prompt = business_research.build_prompt(self.site)
        self.assertIn("website_status must be exactly one of: available, unavailable, inaccessible, unknown", prompt)
        self.assertIn("research engine, not a sales agent", prompt)
        self.assertIn('"potential_technology_opportunities"', prompt)
        self.assertNotIn('"recommended_service_id"', prompt)
        self.assertNotIn('"prospect_suitability"', prompt)

    def test_working_website_alias_normalizes_to_available(self):
        class Client:
            def generate(inner, prompt):
                response = {**self.raw, "business_identity": {**self.raw["business_identity"], "website_status": "WORKING"}}
                return json.dumps(response)

        result = business_research.run_stage(Client(), self.site, attempts=1)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["business_identity"]["website_status"], "available")

    def test_verified_evidence_must_match_its_cited_source(self):
        result = business_research.verify(self.raw, self.site)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(business_research.validate_output(result), [])
        wrong_source = {**self.raw, "evidence": [{**self.raw["evidence"][0], "source": "https://northwind.example/contact"}]}
        self.assertEqual(business_research.verify(wrong_source, self.site)["evidence"], [])

    def test_low_information_is_incomplete_research_not_sales_rejection(self):
        minimal_site = {"url": "https://unknown.example", "final_url": "https://unknown.example", "reachable": True, "pages": [], "text_chars": 0}
        result = business_research._empty(minimal_site)
        self.assertEqual(result["business_identity"]["website_status"], "available")
        self.assertFalse(result["research_quality"]["research_complete"])
        self.assertNotIn("decision", result)
        self.assertNotIn("recommended_service_id", result)
        self.assertEqual(business_research.validate_output(result), [])

    def test_inaccessible_website_is_never_reported_as_unavailable(self):
        site = {"url": "https://northwind.example", "reachable": False, "error": "HTTP 502", "pages": []}
        result = business_research.verify(self.raw, site)
        self.assertEqual(result["business_identity"]["website_status"], "inaccessible")
        self.assertEqual(result["research_quality"]["confidence"], "low")
        self.assertFalse(result["research_quality"]["research_complete"])

    def test_prompt1_retries_schema_errors_and_reports_attempt_count(self):
        research_json = json.dumps(self.raw)
        class Client:
            def __init__(self):
                self.values = ["{}", research_json]

            def generate(inner, prompt):
                return inner.values.pop(0)

        client = Client()
        stage = business_research.run_stage(client, self.site, attempts=2)
        self.assertEqual(stage["status"], "succeeded")
        self.assertEqual(stage["attempts"], 2)

    def test_prompt1_normalizes_status_aliases_without_claiming_website_absence(self):
        class Client:
            def __init__(inner, value):
                inner.value = value

            def generate(inner, prompt):
                response = {**self.raw, "business_identity": {**self.raw["business_identity"], "website_status": inner.value}}
                return json.dumps(response)

        missing_site = {"url": "", "final_url": "", "reachable": False, "pages": []}
        missing_context = {"business_name": "Directory business", "business_description": "Local service provider"}
        result = business_research.run_stage(Client("No website URL supplied"), missing_site, missing_context, attempts=1)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["business_identity"]["website_status"], "unknown")

        explicit_context = {**missing_context, "business_description": "This business does not have an official website."}
        result = business_research.run_stage(Client("No official website"), missing_site, explicit_context, attempts=1)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["business_identity"]["website_status"], "unavailable")

    def test_invalid_website_status_reports_raw_value_and_retries_with_schema_feedback(self):
        class Client:
            def __init__(inner):
                inner.prompts = []

            def generate(inner, prompt):
                inner.prompts.append(prompt)
                response = {**self.raw, "business_identity": {**self.raw["business_identity"], "website_status": "maybe"}}
                return json.dumps(response)

        client = Client()
        stage = business_research.run_stage(client, self.site, attempts=2)
        self.assertEqual(stage["status"], "failed")
        self.assertEqual(stage["attempts"], 2)
        self.assertIn("invalid: 'maybe'", stage["error"])
        self.assertIn("SCHEMA CORRECTION REQUIRED", client.prompts[1])
        self.assertIn("available, inaccessible, unavailable, unknown", client.prompts[1])

    def test_prompt1_failure_has_no_research_recommendation(self):
        class Broken:
            def generate(self, prompt):
                raise RuntimeError("provider unavailable")

        stage = business_research.run_stage(Broken(), self.site, attempts=1)
        self.assertEqual(stage["status"], "failed")
        self.assertIsNone(stage["result"].get("recommended_service_id"))
        self.assertFalse(stage["result"]["research_quality"]["research_complete"])


if __name__ == "__main__":
    unittest.main()

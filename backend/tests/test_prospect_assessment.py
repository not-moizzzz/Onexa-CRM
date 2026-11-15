import json
import unittest

from ai import prospect_assessment, service_knowledge


class FakeClient:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def generate(self, prompt):
        self.calls += 1
        value = self.outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)


class ProspectAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.research = {"business_identity": {"business_name": "Northwind"}, "research_quality": {"research_complete": True}}
        self.opportunities = {"website_digital": {"assessment_status": "complete", "opportunities": [{"opportunity": "Quote request flow"}]},
                              "automation": {"assessment_status": "complete", "opportunities": []}}
        self.sources = {"https://northwind.example/contact", "Prompt 1 research", "Prompt 2 website_digital", "Prompt 2 automation"}
        self.sid = "onexa.workflow_automation"
        evidence = [{"finding": "A quote workflow is not visible on the supplied page.",
                     "source": "Prompt 2 website_digital", "evidence_type": "reasonable_possibility"}]
        self.dimensions = {
            "repetitive_workflows": {"score": 80, "evidence_status": "potential", "evidence": evidence},
            "automation_potential": {"score": 70, "evidence_status": "potential", "evidence": evidence},
            "manual_data_handling": {"score": None, "evidence_status": "unknown", "evidence": []},
            "communication_lead_management": {"score": 75, "evidence_status": "potential", "evidence": evidence},
            "ai_integration_opportunities": {"score": None, "evidence_status": "unknown", "evidence": []},
        }
        self.suitable = {
            "prospect_suitability": "suitable", "rationale": "A supported opportunity matches an ONEXA service.",
            "dimension_scores": self.dimensions,
            "opportunity_assessments": [{"opportunity": "Quote request flow", "score": 78, "decision": "pursue",
                "evidence": [{"finding": "A quote workflow is not visible on the supplied page.", "source": "Prompt 2 website_digital", "evidence_type": "reasonable_possibility"}]}],
            "selected_services": [{"service_id": self.sid, "reason": "Matches the supported opportunity.", "supporting_opportunities": ["Quote request flow"]}],
            "unknowns": ["An equivalent off-site system may exist."],
            "decision_evidence": [{"finding": "The site provides no visible quote workflow.", "source": "Prompt 2 website_digital", "evidence_type": "reasonable_possibility"}],
            "research_complete": True,
        }

    def test_prompt3_receives_both_upstream_stage_outputs(self):
        prompt = prospect_assessment.build_prompt(self.research, self.opportunities)
        self.assertIn('"business_name": "Northwind"', prompt)
        self.assertIn('"website_digital"', prompt)
        self.assertIn('"automation"', prompt)
        self.assertIn("Limited information alone must not produce not_suitable", prompt)
        self.assertIn("unknown dimensions are excluded", prompt)

    def test_valid_service_and_opportunity_evidence_are_retained(self):
        result = prospect_assessment.verify(self.suitable, self.research, self.opportunities, self.sources)
        self.assertEqual(result["selected_services"][0]["service_id"], self.sid)
        self.assertEqual(result["prospect_suitability"], "suitable")
        self.assertEqual(result["evidence_coverage"], 65)
        self.assertEqual(result["suitability_score"], 75)

    def test_unknown_dimensions_are_excluded_and_reported_separately(self):
        raw = {**self.suitable, "dimension_scores": {
            **self.dimensions,
            "communication_lead_management": {"score": None, "evidence_status": "unknown", "evidence": []},
            "ai_integration_opportunities": {"score": None, "evidence_status": "unknown", "evidence": []},
        }}
        result = prospect_assessment.verify(raw, self.research, self.opportunities, self.sources)
        self.assertEqual(result["evidence_coverage"], 50)
        self.assertEqual(result["suitability_score"], 75)
        self.assertIsNone(result["dimension_scores"]["manual_data_handling"]["score"])

    def test_insufficient_dimension_coverage_forces_needs_review(self):
        raw = {**self.suitable, "dimension_scores": {
            key: {"score": None, "evidence_status": "unknown", "evidence": []} for key in self.dimensions
        }}
        result = prospect_assessment.verify(raw, self.research, self.opportunities, self.sources)
        self.assertEqual(result["evidence_coverage"], 0)
        self.assertEqual(result["suitability_score"], 0)
        self.assertEqual(result["prospect_suitability"], "needs_review")
        self.assertEqual(result["selected_services"], [])

    def test_unknown_dimension_cannot_be_encoded_as_zero(self):
        raw = {**self.suitable, "dimension_scores": {
            **self.dimensions,
            "manual_data_handling": {"score": 0, "evidence_status": "unknown", "evidence": []},
        }}
        with self.assertRaisesRegex(ValueError, "must have a null score"):
            prospect_assessment.verify(raw, self.research, self.opportunities, self.sources)

    def test_unknown_service_cannot_be_selected(self):
        raw = {**self.suitable, "selected_services": [{"service_id": "not-a-service", "reason": "bad", "supporting_opportunities": []}]}
        with self.assertRaisesRegex(ValueError, "without selecting a valid service"):
            prospect_assessment.verify(raw, self.research, self.opportunities, self.sources)

    def test_limited_information_is_needs_review_not_rejection(self):
        raw = {**self.suitable, "prospect_suitability": "needs_review", "selected_services": [], "decision_evidence": [], "opportunity_assessments": []}
        result = prospect_assessment.verify(raw, self.research, self.opportunities, self.sources)
        self.assertEqual(result["prospect_suitability"], "needs_review")
        self.assertEqual(result["selected_services"], [])

    def test_invalid_output_retries(self):
        client = FakeClient([ValueError("bad json"), self.suitable])
        stage = prospect_assessment.assess(client, self.research, self.opportunities, self.sources, attempts=2)
        self.assertEqual(stage["status"], "succeeded")
        self.assertEqual(stage["attempts"], 2)


if __name__ == "__main__":
    unittest.main()

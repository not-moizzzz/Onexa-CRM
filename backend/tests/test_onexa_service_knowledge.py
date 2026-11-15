import unittest

from ai import service_knowledge


class OnexaServiceKnowledgeTests(unittest.TestCase):
    def test_onexa_catalog_has_ten_stable_prefixed_ids_and_evidence_requirements(self):
        services = service_knowledge.intelligence_services()
        self.assertEqual(len(services), 10)
        ids = [item["id"] for item in services]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(item.startswith("onexa.") for item in ids))
        self.assertTrue(set(ids).isdisjoint({item["id"] for item in service_knowledge.services()}))
        self.assertTrue(all(item["description"] and item["opportunities"] and item["use_cases"]
                            and item["evidence_requirements"] for item in services))

    def test_legacy_service_ids_and_names_still_resolve(self):
        legacy = service_knowledge.get("19")
        self.assertEqual(legacy["category"], "Full Construction Documentation Sets")
        self.assertEqual(service_knowledge.get("onexa.crm")["category"], "CRM Development & Customization")

    def test_prompt_three_catalogue_contains_onexa_services_not_legacy_services(self):
        from ai.prospect_assessment import build_prompt

        prompt = build_prompt({"business_identity": {"business_name": "Test"}}, {})
        self.assertIn("onexa.ai_agents", prompt)
        self.assertIn("onexa.web_applications", prompt)
        self.assertNotIn("Full Construction Documentation Sets", prompt)


if __name__ == "__main__":
    unittest.main()

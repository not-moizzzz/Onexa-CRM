"""AUD-02 B5: campaigns exist from the start and record every selected lead.

Isolated temporary SQLite database per test; AI generation is stubbed. No SMTP,
no network, no paid APIs.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import database.db as db
import outreach
from database import outreach_db as odb
from models.lead import normalize


class CampaignMembershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "membership.sqlite3"
        db.init_db()
        odb.init_outreach()

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def add_lead(self, tag, email_status="VALID"):
        email = f"info@{tag}-b5.example.org"
        db.upsert_leads([normalize({"business_name": f"{tag} Co", "email": email, "email_status": email_status,
                                    "city": "Austin", "state": "Texas", "industry": "Plumbing",
                                    # AUD-03: an eligible "without website" business needs confirmed absence.
                                    "website_status": "unavailable"}, "test")])
        return next(row for row in db.get_all() if row["email"] == email)["id"]

    def generate(self, lead_ids, build=None, **kwargs):
        stub = build or (lambda *a, **k: ("Subject", "Body", "template", None))
        with patch.object(outreach, "build_content", stub), \
             patch.object(outreach, "_ai_client", lambda factory: None), \
             patch.object(outreach.accounts, "default_account_id", lambda: None):
            return outreach.generate_drafts(lead_ids, None, None, channel="DISCOVERY", **kwargs)

    def members(self, cid):
        return {row["lead_id"]: row for row in odb.campaign_leads(cid)}

    def test_campaign_and_skip_reasons_exist_when_every_lead_is_skipped(self):
        bad = self.add_lead("invalid", email_status="INVALID")
        result = self.generate([bad], campaign_name="All skipped")
        self.assertIsNotNone(result["campaign_id"])
        self.assertEqual(result["created_count"], 0)
        self.assertEqual(odb.get_campaign(result["campaign_id"])["name"], "All skipped")
        row = self.members(result["campaign_id"])[bad]
        self.assertEqual(row["state"], "SKIPPED")
        self.assertIn("Email is invalid", row["reason"])
        self.assertEqual(row["business_name"], "invalid Co")

    def test_each_selected_lead_is_recorded_as_drafted_or_skipped(self):
        good = self.add_lead("good")
        bad = self.add_lead("bad", email_status="INVALID")
        missing = 999999
        result = self.generate([good, bad, missing], campaign_name="Mixed")
        members = self.members(result["campaign_id"])
        self.assertEqual(set(members), {good, bad, missing})
        self.assertEqual(members[good]["state"], "DRAFTED")
        self.assertEqual(members[good]["draft_id"], result["created"][0])
        self.assertEqual(odb.get_draft(members[good]["draft_id"])["campaign_id"], result["campaign_id"])
        self.assertEqual(members[bad]["state"], "SKIPPED")
        self.assertEqual(members[missing]["state"], "SKIPPED")
        self.assertEqual(members[missing]["reason"], "Lead not found.")

    def test_lead_with_open_draft_elsewhere_is_recorded_as_skipped(self):
        lead = self.add_lead("busy")
        first = self.generate([lead], campaign_name="First")
        second = self.generate([lead], campaign_name="Second")
        self.assertNotEqual(first["campaign_id"], second["campaign_id"])
        self.assertEqual(self.members(first["campaign_id"])[lead]["state"], "DRAFTED")
        row = self.members(second["campaign_id"])[lead]
        self.assertEqual(row["state"], "SKIPPED")
        self.assertIn("Already has an open draft", row["reason"])

    def test_membership_and_counts_survive_a_restart(self):
        good = self.add_lead("persist")
        bad = self.add_lead("persistbad", email_status="INVALID")
        result = self.generate([good, bad], campaign_name="Persisted")
        odb._ready.clear()  # simulate a fresh process opening the same database file
        detail = odb.campaign_queue_detail(result["campaign_id"])
        self.assertEqual(detail["leads_total"], 2)
        self.assertEqual(detail["leads_skipped"], 1)
        self.assertEqual({row["lead_id"]: row["state"] for row in detail["leads"]},
                         {good: "DRAFTED", bad: "SKIPPED"})

    def test_job_stopped_part_way_keeps_campaign_and_unprocessed_leads(self):
        ids = [self.add_lead("one"), self.add_lead("two"), self.add_lead("three")]
        calls = []

        def build(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("generation crashed")
            return "Subject", "Body", "template", None

        with self.assertRaises(RuntimeError):
            self.generate(ids, build=build, campaign_name="Crashed")
        campaign = next(c for c in odb.campaign_queue_overview() if c["name"] == "Crashed")
        members = self.members(campaign["id"])
        self.assertEqual(set(members), set(ids))  # no selected lead is lost
        states = sorted(row["state"] for row in members.values())
        self.assertEqual(states, ["DRAFTED", "SELECTED", "SELECTED"])
        drafted = next(row for row in members.values() if row["state"] == "DRAFTED")
        self.assertEqual(odb.get_draft(drafted["draft_id"])["campaign_id"], campaign["id"])
        self.assertEqual(odb._rows("SELECT * FROM draft_generation_claims"), [])

    def test_rerun_into_same_campaign_never_downgrades_a_drafted_lead(self):
        lead = self.add_lead("rerun")
        first = self.generate([lead], campaign_name="Rerun")
        again = self.generate([lead], campaign_id=first["campaign_id"])
        self.assertEqual(again["campaign_id"], first["campaign_id"])
        self.assertEqual(again["created_count"], 0)
        row = self.members(first["campaign_id"])[lead]
        self.assertEqual(row["state"], "DRAFTED")
        self.assertEqual(row["draft_id"], first["created"][0])

    def test_existing_campaigns_are_backfilled_from_their_drafts_once(self):
        lead = self.add_lead("legacy")
        result = self.generate([lead], campaign_name="Legacy")
        with odb.con() as c:  # simulate a database from before the table existed
            c.execute("DROP TABLE campaign_leads")
            c.commit()
        odb._ready.clear()
        odb.init_outreach()
        row = self.members(result["campaign_id"])[lead]
        self.assertEqual(row["state"], "DRAFTED")
        self.assertEqual(row["draft_id"], result["created"][0])
        drafts_before = odb._rows("SELECT COUNT(*) n FROM email_drafts")[0]["n"]
        odb._ready.clear()
        odb.init_outreach()  # second start: no duplicate rows, no data changed
        self.assertEqual(len(odb.campaign_leads(result["campaign_id"])), 1)
        self.assertEqual(odb._rows("SELECT COUNT(*) n FROM email_drafts")[0]["n"], drafts_before)

    def test_unknown_state_is_rejected(self):
        with self.assertRaises(ValueError):
            odb.set_campaign_lead("CAMPAIGN-X", 1, "LOST")


if __name__ == "__main__":
    unittest.main()

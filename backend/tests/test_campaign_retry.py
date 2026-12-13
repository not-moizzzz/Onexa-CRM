"""AUD-02 B6: a retry adds to the same campaign instead of splitting it.

Isolated temporary SQLite database per test; AI generation is stubbed. No SMTP,
no network, no paid APIs.
"""

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

import database.db as db
import outreach
from api import jobs
from api.outreach_routes import GenerateIn, campaign_prepare, drafts_generate
from database import outreach_db as odb
from models.lead import normalize

STUBS = (
    lambda: patch.object(outreach, "_ai_client", lambda factory: None),
    lambda: patch.object(outreach.accounts, "default_account_id", lambda: None),
)


def _ok(*args, **kwargs):
    return "Subject", "Body", "template", None


class CampaignRetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "retry.sqlite3"
        db.init_db()
        odb.init_outreach()

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def add_lead(self, tag):
        email = f"info@{tag}-b6.example.org"
        db.upsert_leads([normalize({"business_name": f"{tag} Co", "email": email, "email_status": "VALID",
                                    "city": "Austin", "state": "Texas", "industry": "Plumbing",
                                    # AUD-03: an eligible "without website" business needs confirmed absence.
                                    "website_status": "unavailable"}, "test")])
        return next(row for row in db.get_all() if row["email"] == email)["id"]

    def generate(self, lead_ids, build=_ok, **kwargs):
        with patch.object(outreach, "build_content", build), STUBS[0](), STUBS[1]():
            return outreach.generate_drafts(lead_ids, None, None, channel="DISCOVERY", **kwargs)

    def campaign_ids(self):
        return [c["id"] for c in odb.campaign_queue_overview()]

    def states(self, cid):
        return {row["lead_id"]: row["state"] for row in odb.campaign_leads(cid)}

    # --- generate_drafts ---

    def test_adding_recipients_keeps_one_campaign_and_skips_existing_drafts(self):
        a, b = self.add_lead("alpha"), self.add_lead("beta")
        first = self.generate([a], campaign_name="Spring")
        second = self.generate([a, b], campaign_id=first["campaign_id"], campaign_name="Ignored name")
        self.assertEqual(second["campaign_id"], first["campaign_id"])
        self.assertEqual(second["campaign_name"], "Spring")
        self.assertEqual(second["created_count"], 1)
        self.assertEqual(odb.get_draft(second["created"][0])["lead_id"], b)
        self.assertEqual(self.campaign_ids(), [first["campaign_id"]])
        self.assertEqual(self.states(first["campaign_id"]), {a: "DRAFTED", b: "DRAFTED"})
        drafts = odb.list_drafts(campaign_id=first["campaign_id"])
        self.assertEqual(sorted(d["lead_id"] for d in drafts), sorted([a, b]))  # no duplicate for alpha

    def test_retry_after_part_way_crash_finishes_in_the_same_campaign(self):
        ids = [self.add_lead("one"), self.add_lead("two"), self.add_lead("three")]
        published = []
        calls = []

        def crash_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("generation crashed")
            return _ok()

        with self.assertRaises(RuntimeError):
            self.generate(ids, build=crash_second, campaign_name="Crashed", on_campaign=published.append)
        cid = published[0]["id"]
        retry = self.generate(ids, campaign_id=cid)
        self.assertEqual(retry["campaign_id"], cid)
        self.assertEqual(retry["created_count"], 2)
        self.assertEqual(self.campaign_ids(), [cid])
        self.assertEqual(set(self.states(cid).values()), {"DRAFTED"})
        drafts = odb.list_drafts(campaign_id=cid)
        self.assertEqual(sorted(d["lead_id"] for d in drafts), sorted(ids))  # exactly one draft per lead

    def test_lead_already_sent_in_the_campaign_is_never_drafted_again(self):
        lead = self.add_lead("sent")
        first = self.generate([lead], campaign_name="Sent once")
        odb.update_draft(first["created"][0], {"status": odb.SENT})
        retry = self.generate([lead], campaign_id=first["campaign_id"])
        self.assertEqual(retry["created_count"], 0)
        self.assertEqual(retry["skipped"][0]["reason"], "Already emailed in this campaign.")
        self.assertEqual(self.states(first["campaign_id"])[lead], "DRAFTED")
        self.assertEqual(len(odb.list_drafts(campaign_id=first["campaign_id"])), 1)

    def test_campaign_is_published_before_any_lead_is_processed(self):
        published = []

        def build(*args, **kwargs):
            self.assertEqual(len(published), 1)  # known before the first draft is written
            return _ok()

        result = self.generate([self.add_lead("early")], build=build, campaign_name="Early", on_campaign=published.append)
        self.assertEqual(published[0]["id"], result["campaign_id"])
        self.assertEqual(published[0]["name"], "Early")

    def test_no_campaign_id_still_creates_a_new_campaign(self):
        first = self.generate([self.add_lead("new1")], campaign_name="One")
        second = self.generate([self.add_lead("new2")], campaign_name="Two")
        self.assertNotEqual(first["campaign_id"], second["campaign_id"])

    # --- routes ---

    def run_route_job(self, request, build=_ok):
        with patch.object(outreach, "build_content", build), STUBS[0](), STUBS[1]():
            job = drafts_generate(request)
            deadline = time.time() + 10
            while jobs.get_job(job["id"])["status"] in ("queued", "running") and time.time() < deadline:
                time.sleep(0.02)
        return jobs.get_job(job["id"])

    def test_route_adds_to_the_given_campaign(self):
        a, b = self.add_lead("routea"), self.add_lead("routeb")
        first = self.run_route_job(GenerateIn(lead_ids=[a], campaign_name="Route", discovery=False, channel="AUTO"))
        self.assertEqual(first["status"], "succeeded", first.get("error"))
        cid = first["result"]["campaign_id"]
        second = self.run_route_job(GenerateIn(lead_ids=[a, b], campaign_id=cid, channel="AUTO"))
        self.assertEqual(second["status"], "succeeded", second.get("error"))
        self.assertEqual(second["result"]["campaign_id"], cid)
        self.assertEqual(self.campaign_ids(), [cid])

    def test_failed_route_job_still_reports_its_campaign(self):
        lead = self.add_lead("routefail")

        def boom(*args, **kwargs):
            raise RuntimeError("generation crashed")

        job = self.run_route_job(GenerateIn(lead_ids=[lead], campaign_name="Failed", channel="AUTO"), build=boom)
        self.assertEqual(job["status"], "failed")
        self.assertIn(job["partial"]["campaign_id"], self.campaign_ids())
        self.assertEqual(job["partial"]["campaign_name"], "Failed")

    def test_route_rejects_unknown_and_cancelled_campaigns(self):
        lead = self.add_lead("reject")
        with self.assertRaises(HTTPException) as missing:
            drafts_generate(GenerateIn(lead_ids=[lead], campaign_id="CAMPAIGN-DOES-NOT-EXIST"))
        self.assertEqual(missing.exception.status_code, 404)
        cancelled = odb.create_campaign("Cancelled")
        odb.cancel_campaign_queue(cancelled["id"])
        with self.assertRaises(HTTPException) as gone:
            drafts_generate(GenerateIn(lead_ids=[lead], campaign_id=cancelled["id"]))
        self.assertEqual(gone.exception.status_code, 409)
        self.assertEqual(odb.list_drafts(), [])

    def test_prepare_rejects_campaign_id_outside_discovery(self):
        existing = odb.create_campaign("Existing")
        with self.assertRaises(HTTPException) as rejected:
            campaign_prepare(GenerateIn(lead_ids=[1], campaign_id=existing["id"]))
        self.assertEqual(rejected.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()

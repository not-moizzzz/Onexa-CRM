"""Queue safety tests; all send execution uses a fake and never contacts SMTP."""

import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import campaign_queue
import database.db as db
from database import outreach_db as odb


class CampaignQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "queue.sqlite3"
        odb.init_outreach()
        self.campaign = odb.create_campaign("Queue test", kind="bulk")

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def add_draft(self, email="person@example.org", cid=None):
        return odb.create_draft({
            "recipient_email": email,
            "recipient_name": "Test Person",
            "business_name": "Example Co",
            "subject": "Test subject",
            "body": "Test body",
            "status": odb.APPROVED,
            "campaign_id": cid or self.campaign["id"],
            "source": "template",
        })

    def test_enqueue_is_idempotent_per_campaign_and_recipient(self):
        self.add_draft("person@example.org")
        self.add_draft("PERSON@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        detail = odb.queue_campaign(self.campaign["id"], dry_run=True)
        self.assertEqual(detail["jobs_total"], 1)
        self.assertEqual(detail["jobs_pending"], 1)

    def test_failed_job_requires_reapproval_before_manual_retry(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        odb.finish_queue_job(job["id"], job["claim_token"], "FAILED", "SMTP rejected the message.")
        odb.update_draft(draft["id"], {"status": odb.FAILED})
        with self.assertRaises(ValueError):
            odb.queue_campaign(self.campaign["id"], dry_run=False)
        odb.update_draft(draft["id"], {"status": odb.APPROVED})
        detail = odb.queue_campaign(self.campaign["id"], dry_run=False)
        self.assertEqual(detail["jobs"][0]["status"], "PENDING")
        self.assertEqual(detail["jobs"][0]["attempts"], 0)

    def test_multiple_workers_claim_distinct_jobs(self):
        for i in range(12):
            self.add_draft(f"person{i}@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        claims = []
        lock = threading.Lock()

        def claim_all():
            while True:
                job = odb.claim_queue_job()
                if not job:
                    return
                with lock:
                    claims.append(job["id"])

        workers = [threading.Thread(target=claim_all) for _ in range(4)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(len(claims), 12)
        self.assertEqual(len(set(claims)), 12)

    def test_pause_holds_claims_and_resume_releases_them(self):
        self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        odb.pause_campaign(self.campaign["id"], "test pause")
        self.assertIsNone(odb.claim_queue_job())
        odb.resume_campaign(self.campaign["id"])
        self.assertIsNotNone(odb.claim_queue_job())

    def test_three_complete_campaign_preparations_progress_concurrently(self):
        campaigns = []
        for label, ids in (("A", list(range(1, 9))), ("B", [21, 22]), ("C", [31])):
            campaigns.append(odb.create_campaign_execution(label, {
                "lead_ids": ids,
                "campaign_name": label,
                "recipient_type": "auto",
            }))
        claims = [odb.claim_campaign_execution() for _ in campaigns]
        self.assertEqual({j["campaign_id"] for j in claims}, {c["id"] for c in campaigns})
        barrier = threading.Barrier(3)
        observed = {}

        def fake_generate(lead_ids, *, campaign_id, progress, **_kwargs):
            observed[campaign_id] = list(lead_ids)
            barrier.wait(timeout=5)
            progress(len(lead_ids), len(lead_ids), f"Prepared {len(lead_ids)}")
            return {"created_count": len(lead_ids)}

        with patch.object(campaign_queue.outreach, "generate_drafts", side_effect=fake_generate):
            workers = [threading.Thread(target=campaign_queue._prepare_campaign, args=(claim,)) for claim in claims]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=8)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        expected = {c["id"]: c["generation_total"] for c in campaigns}
        self.assertEqual(observed, {campaigns[0]["id"]: list(range(1, 9)),
                                    campaigns[1]["id"]: [21, 22], campaigns[2]["id"]: [31]})
        for campaign in campaigns:
            detail = odb.campaign_queue_detail(campaign["id"])
            self.assertEqual(detail["execution_status"], "COMPLETED")
            self.assertEqual(detail["generation_processed"], expected[campaign["id"]])

    def test_campaign_start_is_persistent_and_not_blocked_by_legacy_job_lock(self):
        from api import jobs
        from api.outreach_routes import GenerateIn, campaign_prepare

        request = GenerateIn(lead_ids=list(range(1, 9)), campaign_name="All eight", proposal_id="auto")
        self.assertTrue(jobs._write_lock.acquire(blocking=False))
        try:
            result = campaign_prepare(request)
        finally:
            jobs._write_lock.release()
        detail = odb.campaign_queue_detail(result["campaign_id"])
        self.assertEqual(result["status"], "QUEUED")
        self.assertEqual(detail["generation_total"], 8)
        self.assertEqual(detail["execution_status"], "PENDING")
        claim = odb.claim_campaign_execution()
        self.assertEqual(claim["campaign_id"], result["campaign_id"])
        self.assertEqual(claim["payload"]["lead_ids"], list(range(1, 9)))

    def test_paused_or_cancelled_preparation_does_not_block_other_campaigns(self):
        a = odb.create_campaign_execution("A", {"lead_ids": [1]})
        b = odb.create_campaign_execution("B", {"lead_ids": [2]})
        c = odb.create_campaign_execution("C", {"lead_ids": [3]})
        odb.pause_campaign(a["id"], "user pause")
        odb.cancel_campaign_queue(c["id"])
        claim = odb.claim_campaign_execution()
        self.assertEqual(claim["campaign_id"], b["id"])
        self.assertIsNone(odb.claim_campaign_execution())
        odb.resume_campaign(a["id"])
        claim2 = odb.claim_campaign_execution()
        self.assertEqual(claim2["campaign_id"], a["id"])

    def test_pause_during_generation_releases_worker_for_another_campaign(self):
        a = odb.create_campaign_execution("A", {"lead_ids": [1, 2]})
        b = odb.create_campaign_execution("B", {"lead_ids": [3]})
        claims = [odb.claim_campaign_execution(), odb.claim_campaign_execution()]
        claim_a = next(claim for claim in claims if claim["campaign_id"] == a["id"])
        claim_b = next(claim for claim in claims if claim["campaign_id"] == b["id"])
        entered = threading.Event()
        continue_a = threading.Event()

        def fake_generate(lead_ids, *, campaign_id, progress, **_kwargs):
            progress(0, len(lead_ids), "Started")
            if campaign_id == a["id"]:
                entered.set()
                continue_a.wait(timeout=5)
            progress(len(lead_ids), len(lead_ids), "Finished")

        with patch.object(campaign_queue.outreach, "generate_drafts", side_effect=fake_generate):
            worker_a = threading.Thread(target=campaign_queue._prepare_campaign, args=(claim_a,))
            worker_a.start()
            self.assertTrue(entered.wait(timeout=3))
            odb.pause_campaign(a["id"], "pause this one")
            continue_a.set()
            worker_a.join(timeout=3)
            campaign_queue._prepare_campaign(claim_b)
        self.assertFalse(worker_a.is_alive())
        self.assertEqual(odb.campaign_queue_detail(a["id"])["execution_status"], "PENDING")
        self.assertEqual(odb.campaign_queue_detail(a["id"])["status"], "PAUSED")
        self.assertEqual(odb.campaign_queue_detail(b["id"])["execution_status"], "COMPLETED")

    def test_worker_completes_dry_run_without_smtp(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        fake = {"results": [{"draft_id": draft["id"], "status": "DRY RUN"}], "skipped": []}
        with patch.object(campaign_queue.outreach, "send_drafts", return_value=fake):
            campaign_queue._process(job)
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["dry_run"], 1)
        self.assertEqual(detail["status"], "COMPLETED")

    def test_discarding_draft_cancels_its_queue_job_and_worker_skips_it(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        self.assertIsNotNone(job)

        import outreach
        cancelled = outreach.cancel(draft["id"])
        self.assertEqual(cancelled["status"], odb.CANCELLED)
        with patch.object(campaign_queue.outreach, "send_drafts") as send:
            campaign_queue._process(job)
        send.assert_not_called()
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "CANCELLED")

    def test_discarding_unclaimed_approved_draft_removes_it_from_pending_queue(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=False)

        import outreach
        outreach.cancel(draft["id"])

        self.assertIsNone(odb.claim_queue_job())
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "CANCELLED")

    def test_temporary_refusal_is_scheduled_for_retry(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        fake = {"results": [{"draft_id": draft["id"], "status": "FAILED: temporary",
                             "retryable": True, "retry_after": 60}], "skipped": []}
        with patch.object(campaign_queue.outreach, "send_drafts", return_value=fake):
            campaign_queue._process(job)
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "RETRYING")
        self.assertEqual(detail["jobs"][0]["attempts"], 1)

    def test_crash_recovery_requeues_unsent_draft_but_never_replays_sending(self):
        first = self.add_draft("safe@example.org")
        second = self.add_draft("ambiguous@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        claimed = odb.claim_queue_job()
        with odb.con() as c:
            c.execute("UPDATE campaign_queue_jobs SET claimed_at='2000-01-01T00:00:00+00:00' WHERE id=?", (claimed["id"],))
        c.close()
        odb.recover_queue_jobs()
        self.assertEqual(odb.campaign_queue_detail(self.campaign["id"])["jobs"][0]["status"], "PENDING")

        job = odb.claim_queue_job()
        odb.update_draft(first["id"], {"status": odb.SENDING})
        with odb.con() as c:
            c.execute("UPDATE campaign_queue_jobs SET claimed_at='2000-01-01T00:00:00+00:00' WHERE id=?", (job["id"],))
        c.close()
        odb.recover_queue_jobs()
        statuses = {j["draft_id"]: j["status"] for j in odb.campaign_queue_detail(self.campaign["id"])["jobs"]}
        self.assertEqual(statuses[first["id"]], "FAILED")
        self.assertEqual(statuses[second["id"]], "PENDING")


if __name__ == "__main__":
    unittest.main()

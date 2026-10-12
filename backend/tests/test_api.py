"""
End-to-end API tests for the CUIBEX CRM backend.

Runs the real FastAPI app in a real uvicorn server against a temporary
SQLite database. Only external services are faked (see tests/fakes.py).

Run from backend/:
    python -m pytest -v            (or)   python -m unittest -v tests.test_api
"""

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from tests import fakes  # noqa: E402

fakes.ensure_genai_importable()

TMP = tempfile.mkdtemp(prefix="cubix-test-")
SMTP = fakes.SMTPSink()
SITE_SERVERS, SITES = fakes.start_sites()

# --- environment for the app under test (set BEFORE importing settings) ---
os.environ.update(
    {
        "DATABASE_PATH": os.path.join(TMP, "leads.db"),
        "EXPORT_DIR": os.path.join(TMP, "exports"),
        "FOURSQUARE_API_KEY": "test-fsq-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": str(SMTP.port),
        "SMTP_USERNAME": "sender@cubix.test",
        "SMTP_PASSWORD": "secret-password",
        "SMTP_USE_TLS": "false",
        "SENDER_NAME": "Test Sender",
        "SENDER_TITLE": "Growth Lead",
        "SENDER_COMPANY": "Cubix Test LLC",
        "SENDER_WEBSITE": "www.cubix.test",
        "SENDER_EMAIL": "hello@cubix.test",
        "DRY_RUN": "true",
        "MAX_EMAILS_PER_RUN": "10",
        "CORS_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000",
    }
)

import uvicorn  # noqa: E402

from api.main import app  # noqa: E402
from config.settings import settings  # noqa: E402
import database.db as db  # noqa: E402

FSQ_CALLS = []
fakes.patch_foursquare(SITES, FSQ_CALLS)
fakes.patch_gemini()

PORT = fakes.free_port()
BASE = f"http://127.0.0.1:{PORT}"


def _start_server():
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return server
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


SERVER = _start_server()


def call(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if "json" in ctype else raw), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = raw
        return e.code, payload, dict(e.headers)


def wait_job(job_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        _, j, _ = call("GET", f"/api/jobs/{job_id}")
        if j["status"] in ("succeeded", "failed"):
            return j
        time.sleep(0.2)
    raise AssertionError("job timeout")


SEARCH = {
    "keyword": "Deck Design",
    "country": "United States",
    "state": "Georgia",
    "county": "Chatham County",
    "city": "Savannah",
    "zip_code": "",
    "limit": 20,
}


class T01Basics(unittest.TestCase):
    def test_health(self):
        s, b, _ = call("GET", "/api/health")
        self.assertEqual(s, 200)
        self.assertEqual(b["status"], "ok")
        self.assertEqual(b["database"]["path"], os.environ["DATABASE_PATH"])

    def test_config_has_no_secrets(self):
        s, b, _ = call("GET", "/api/config")
        self.assertEqual(s, 200)
        text = json.dumps(b)
        for secret in ("secret-password", "test-gemini-key", "test-fsq-key"):
            self.assertNotIn(secret, text)
        self.assertEqual(b["sender"]["name"], "Test Sender")
        self.assertTrue(b["dry_run_default"])
        self.assertTrue(b["configured"]["smtp"])

    def test_stats_shape(self):
        s, b, _ = call("GET", "/api/stats")
        self.assertEqual(s, 200)
        self.assertEqual(
            list(b.keys()),
            ["businesses_found", "unique_businesses", "emails_found", "verified_emails", "quality_leads", "ready_to_send", "emails_sent"],
        )

    def test_service_suggestions_match_original(self):
        s, b, _ = call("GET", "/api/services/suggest?q=deck")
        self.assertEqual(b["suggestions"][0], "Deck Design")

    def test_states_and_counties(self):
        _, b, _ = call("GET", "/api/locations/states")
        self.assertEqual(len(b["states"]), 50)
        _, c, _ = call("GET", "/api/locations/counties?state=Georgia")
        self.assertIn("Chatham County", c["counties"])
        s, _, _ = call("GET", "/api/locations/counties?state=Atlantis")
        self.assertEqual(s, 404)

    def test_cors(self):
        _, _, h = call("GET", "/api/health", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(h.get("access-control-allow-origin"), "http://localhost:3000")
        _, _, h = call("GET", "/api/health", headers={"Origin": "http://evil.example"})
        self.assertNotIn("access-control-allow-origin", {k.lower() for k in h})


class T02Search(unittest.TestCase):
    def test_a_validation(self):
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "keyword": "  "})
        self.assertEqual(s, 422)
        self.assertIn("Please enter a business keyword.", json.dumps(b))
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "state": ""})
        self.assertEqual(s, 422)
        self.assertEqual(b["detail"], "Please select a U.S. State.")
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "county": "Nowhere"})
        self.assertEqual(s, 422)
        self.assertEqual(b["detail"], "Please select a County.")
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "limit": 51})
        self.assertEqual(s, 422)

    def test_b_upstream_error_is_reported(self):
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "keyword": "__fail__"})
        self.assertEqual(s, 502)
        self.assertIn("Foursquare API failed (HTTP 401)", b["detail"])

    def test_c_search_saves_and_dedupes(self):
        s, b, _ = call("POST", "/api/leads/search", SEARCH)
        self.assertEqual(s, 200, b)
        self.assertEqual(b["raw_count"], 4)
        self.assertEqual(b["unique_count"], 3)  # duplicate website removed
        names = {l["business_name"] for l in b["leads"]}
        self.assertEqual(names, {"Acme Deck Design", "Bayside Deck Design Co", "Quiet Builders"})
        self.assertEqual(b["stats"]["businesses_found"], 3)
        # Original Foursquare request shape
        p = FSQ_CALLS[-1]["params"]
        self.assertEqual(p["near"], "Savannah, Chatham County, Georgia, United States")
        self.assertEqual(p["query"], "Deck Design")
        self.assertEqual(FSQ_CALLS[-1]["headers"]["Authorization"], "Bearer test-fsq-key")
        _, all_leads, _ = call("GET", "/api/leads")
        self.assertEqual(len(all_leads["leads"]), 3)
        self.assertTrue(all(l["lead_status"] == "NEW" for l in all_leads["leads"]))


class T03Qualify(unittest.TestCase):
    def test_qualify_pipeline(self):
        _, before, _ = call("GET", "/api/leads")
        ids_before = sorted(l["id"] for l in before["leads"])
        s, job, _ = call("POST", "/api/leads/qualify", {"keyword": "Deck Design", "state": "Georgia", "city": "Savannah"})
        self.assertEqual(s, 202)
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))
        res = j["result"]
        by = {l["business_name"]: l for l in res["leads"]}

        acme = by["Acme Deck Design"]
        self.assertEqual(acme["email"], "hello@acmedecks.test")  # scraped from /contact
        self.assertEqual(acme["email_status"], "VALID")
        self.assertEqual(acme["lead_score"], 90)
        self.assertEqual(acme["lead_status"], "QUALIFIED")
        self.assertTrue(acme["ai_analysis"]["relevant"])  # Gemini ran (score >= 60)
        self.assertIn("proposal_lead_quality", acme)
        self.assertIn("recommended_proposal", acme)

        self.assertEqual(by["Bayside Deck Design Co"]["lead_status"], "QUALIFIED")
        quiet = by["Quiet Builders"]
        self.assertEqual(quiet["lead_status"], "REJECTED")
        self.assertEqual(quiet["ai_analysis"], "")  # no AI below 60

        _, q, _ = call("GET", "/api/leads/qualified")
        self.assertEqual({l["business_name"] for l in q["leads"]}, {"Acme Deck Design", "Bayside Deck Design Co"})
        # AI analysis persisted as JSON text
        self.assertTrue(json.loads(q["leads"][0]["ai_analysis"])["relevant"])

        # Enrichment found new emails: rows are replaced in place, not duplicated
        _, after, _ = call("GET", "/api/leads")
        self.assertEqual(sorted(l["id"] for l in after["leads"]), ids_before)

        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["businesses_found"], 3)
        self.assertEqual(st["quality_leads"], 2)
        self.assertEqual(st["verified_emails"], 2)
        self.assertEqual(st["ready_to_send"], 2)


class T04Export(unittest.TestCase):
    def _wb(self, path):
        import openpyxl

        s, raw, h = call("GET", path)
        self.assertEqual(s, 200, raw)
        self.assertEqual(h["content-type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn("attachment; filename=", h["content-disposition"])
        self.assertTrue(raw[:2] == b"PK")  # real zip-based xlsx, not CSV
        wb = openpyxl.load_workbook(io.BytesIO(raw))
        return wb, h

    def test_qualified_export(self):
        wb, h = self._wb("/api/leads/export?scope=qualified")
        ws = wb.active
        self.assertEqual(wb.sheetnames, ["Sheet1"])
        header = [c.value for c in ws[1]]
        self.assertEqual(header, ["id"] + db.FIELDS)
        names = {ws.cell(r, 2).value for r in range(2, ws.max_row + 1)}
        self.assertEqual(names, {"Acme Deck Design", "Bayside Deck Design Co"})
        self.assertEqual(h["x-export-rows"], "2")
        self.assertRegex(h["content-disposition"], r"cuibex_qualified_leads_\d{8}-\d{6}\.xlsx")

    def test_all_export_matches_original(self):
        wb, h = self._wb("/api/leads/export?scope=all")
        self.assertEqual(h["x-export-rows"], "3")
        # Original on-disk file is also written
        self.assertTrue((Path(os.environ["EXPORT_DIR"]) / "qualified_leads.xlsx").exists())

    def test_selected_export(self):
        _, q, _ = call("GET", "/api/leads/qualified")
        lid = q["leads"][0]["id"]
        wb, h = self._wb(f"/api/leads/export?scope=qualified&ids={lid}")
        self.assertEqual(h["x-export-rows"], "1")
        self.assertEqual(wb.active.cell(2, 1).value, lid)

    def test_bad_scope(self):
        s, _, _ = call("GET", "/api/leads/export?scope=bogus")
        self.assertEqual(s, 422)


class T05SendRules(unittest.TestCase):
    """get_sendable() must keep the strict original rules."""

    def test_sendable_rules(self):
        from models.lead import normalize

        db.upsert_leads(
            [normalize(x, "Test") for x in [
                {"business_name": "R1 invalid email", "email": "x@r1.test", "email_status": "INVALID", "lead_status": "QUALIFIED", "lead_score": 99},
                {"business_name": "R2 review", "email": "x@r2.test", "email_status": "VALID", "lead_status": "REVIEW", "lead_score": 99},
                {"business_name": "R3 rejected", "email": "x@r3.test", "email_status": "VALID", "lead_status": "REJECTED", "lead_score": 99},
                {"business_name": "R4 no email", "email": "", "email_status": "VALID", "lead_status": "QUALIFIED", "lead_score": 99, "website": "https://r4.test"},
                {"business_name": "R5 already sent", "email": "x@r5.test", "email_status": "VALID", "lead_status": "QUALIFIED", "lead_score": 99, "email_sent": 1},
                {"business_name": "R6 ready+verified", "email": "x@r6.test", "email_status": "VERIFIED", "lead_status": "READY", "lead_score": 70},
            ]]
        )
        _, b, _ = call("GET", "/api/leads/sendable")
        names = [l["business_name"] for l in b["leads"]]
        # ordered by lead_score DESC (Acme and Bayside tie at 90)
        self.assertEqual(set(names[:2]), {"Acme Deck Design", "Bayside Deck Design Co"})
        self.assertEqual(names[2:], ["R6 ready+verified"])


class T06Send(unittest.TestCase):
    def test_a_legacy_live_send_requires_review(self):
        s, b, _ = call("POST", "/api/campaigns/send", {"dry_run": False, "max_send": 3, "confirm_live_send": True})
        self.assertEqual(s, 400)
        self.assertIn("review", b["detail"])
        self.assertEqual(SMTP.connections, 0)

    def test_b_max_send_bounds(self):
        s, _, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 11})
        self.assertEqual(s, 422)
        s, _, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 0})
        self.assertEqual(s, 422)

    def test_c_insufficient_sends_nothing(self):
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 10})
        j = wait_job(job["id"])
        self.assertEqual(j["result"]["outcome"], "insufficient")
        self.assertIn("Only 3 leads are currently available.", j["result"]["message"])
        self.assertEqual(SMTP.connections, 0)
        self.assertEqual(len(j["result"]["debug"]), 9)

    def test_d_dry_run_sends_nothing(self):
        FakeGemini = fakes.FakeGemini
        FakeGemini.calls.clear()
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 3})
        self.assertEqual(s, 202)
        j = wait_job(job["id"])
        r = j["result"]
        self.assertEqual(r["outcome"], "completed")
        self.assertEqual(r["summary"], {"sent": 0, "dry_run": 3, "failed": 0})
        self.assertEqual(SMTP.connections, 0)
        self.assertEqual(SMTP.messages, [])
        body = r["results"][0]["body"]
        self.assertTrue(
            body.endswith("Best regards,\n\nTest Sender,\nGrowth Lead | Cubix Test LLC\nWeb: www.cubix.test\nEmail: hello@cubix.test"),
            body,
        )
        self.assertNotIn("Someone Else", body)
        self.assertNotIn("Mason Caldwell", body)
        prompt = FakeGemini.calls[-1]
        self.assertIn("The sender is Test Sender of Cubix Test LLC", prompt)
        self.assertNotIn("BuildAxis", prompt)
        # Nothing marked as sent (1 = the R5 row seeded as already sent)
        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["emails_sent"], 1)
        self.assertEqual(st["ready_to_send"], 3)
        _, h, _ = call("GET", "/api/campaigns/history")
        self.assertEqual(sum(1 for x in h["log"] if x["status"] == "DRY RUN"), 3)

    def test_e_review_approve_send(self):
        # The .env SMTP account is listed (no password exposed) and is the default.
        s, acc, _ = call("GET", "/api/sender-accounts")
        self.assertEqual(s, 200)
        self.assertNotIn("secret-password", json.dumps(acc))
        env = [a for a in acc["accounts"] if a["source"] == "env"][0]
        self.assertEqual(acc["default_id"], env["id"])
        self.assertTrue(env["has_password"])
        # No waiting between test sends.
        s, _, _ = call("PATCH", f"/api/sender-accounts/{env['id']}", {"min_delay_seconds": 0})
        self.assertEqual(s, 200)
        s, b, _ = call("PATCH", f"/api/sender-accounts/{env['id']}", {"password": "x"})
        self.assertEqual(s, 400)  # .env account credentials can't be changed here

        _, sendable, _ = call("GET", "/api/leads/sendable")
        ids = [l["id"] for l in sendable["leads"]]
        self.assertEqual(len(ids), 3)

        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": ids})
        self.assertEqual(s, 202, job)
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["created_count"], 3, res)

        # Generating again does not create duplicates.
        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": ids})
        res2 = wait_job(job["id"])["result"]
        self.assertEqual(res2["created_count"], 0)
        self.assertTrue(all("open draft" in x["reason"] for x in res2["skipped"]))

        _, dl, _ = call("GET", "/api/drafts?status=AWAITING_REVIEW")
        drafts = {d["recipient_email"]: d for d in dl["drafts"]}
        self.assertEqual(len(drafts), 3)
        acme = drafts["hello@acmedecks.test"]
        bay = drafts["info@baysidedeck.test"]
        self.assertTrue(acme["body"].startswith("Hi "), acme["body"])
        self.assertEqual(acme["recipient_type"], "general")  # hello@ is a general mailbox
        self.assertEqual(acme["contact_state"], "new")
        self.assertEqual(acme["sender_account_id"], env["id"])

        # Unapproved drafts are never sent.
        s, job, _ = call("POST", "/api/drafts/send", {"draft_ids": [acme["id"]], "dry_run": False, "confirm_live_send": True})
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["summary"]["sent"], 0)
        self.assertEqual(r["summary"]["skipped"], 1)
        self.assertEqual(SMTP.connections, 0)

        # Editing keeps the generated original.
        s, d, _ = call("PATCH", f"/api/drafts/{acme['id']}", {"subject": "Edited subject"})
        self.assertEqual(s, 200)
        self.assertEqual(d["subject"], "Edited subject")
        self.assertEqual(d["generated_subject"], acme["generated_subject"])
        self.assertEqual(d["edited"], 1)
        s, d, _ = call("PATCH", f"/api/drafts/{acme['id']}", {"subject": ""})
        self.assertEqual(s, 400)

        # Regenerate / alternative version.
        s, d, _ = call("POST", f"/api/drafts/{bay['id']}/regenerate", {"alternative": True})
        self.assertEqual(s, 200, d)
        self.assertEqual(d["variant"], 2)
        self.assertIn("clearly DIFFERENT version", fakes.FakeGemini.calls[-1])

        # Preview shows the final message with the opt-out footer.
        _, pv, _ = call("GET", f"/api/drafts/{acme['id']}/preview")
        self.assertIn("unsubscribe", pv["body"])
        self.assertIn("sender@cubix.test", pv["from"])

        for d in (acme, bay):
            s, a, _ = call("POST", f"/api/drafts/{d['id']}/approve", {})
            self.assertEqual(s, 200, a)
            self.assertEqual(a["status"], "APPROVED")

        s, _, _ = call("POST", "/api/drafts/send", {"draft_ids": [acme["id"], bay["id"]], "dry_run": False})
        self.assertEqual(s, 400)  # live send needs confirmation

        s, job, _ = call("POST", "/api/drafts/send",
                         {"draft_ids": [acme["id"], bay["id"]], "dry_run": False, "confirm_live_send": True})
        self.assertEqual(s, 202, job)
        j = wait_job(job["id"])
        r = j["result"]
        self.assertEqual(r["summary"]["sent"], 2, j["logs"])
        self.assertEqual(len(SMTP.messages), 2)
        self.assertEqual({m["to"][0] for m in SMTP.messages}, {"hello@acmedecks.test", "info@baysidedeck.test"})
        data = SMTP.messages[0]["data"]
        self.assertIn("From: Test Sender <sender@cubix.test>", data)
        self.assertIn("Message-ID:", data)
        self.assertIn("List-Unsubscribe: <mailto:sender@cubix.test?subject=unsubscribe>", data)
        self.assertIn("Subject: Edited subject", "\n".join(m["data"] for m in SMTP.messages))

        _, d, _ = call("GET", f"/api/drafts/{acme['id']}")
        self.assertEqual(d["status"], "SENT")
        self.assertTrue(d["message_id"])
        _, sent, _ = call("GET", "/api/leads/sent")
        self.assertEqual(sum(1 for l in sent["leads"] if l["lead_status"] == "SENT" and l["campaign_id"] == r["campaign_id"]), 2)
        _, h, _ = call("GET", "/api/campaigns/history")
        logged = [x for x in h["log"] if x["campaign_id"] == r["campaign_id"]]
        self.assertTrue(all(x["message_id"] and x["sender_account_id"] == env["id"] for x in logged))

        # Sending the same drafts again sends nothing.
        s, job, _ = call("POST", "/api/drafts/send",
                         {"draft_ids": [acme["id"], bay["id"]], "dry_run": False, "confirm_live_send": True})
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["summary"]["sent"], 0)
        self.assertEqual(len(SMTP.messages), 2)

        # A new draft for an already-emailed address is refused.
        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": [acme["lead_id"]]})
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["created_count"], 0)
        self.assertIn("already emailed", res["skipped"][0]["reason"])

        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["emails_sent"], 3)  # 2 now + seeded R5
        self.assertEqual(st["businesses_found"], 9)

    def test_e2_selected_leads_only(self):
        # Only R6 is still eligible; selecting it plus an ineligible id previews just R6.
        _, b, _ = call("GET", "/api/leads/sendable")
        r6 = b["leads"][0]["id"]
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 1, "lead_ids": [r6, 999999]})
        self.assertEqual(s, 202, job)
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["outcome"], "completed")
        self.assertEqual([x["lead_id"] for x in r["results"]], [r6])

    def test_f_requalify_does_not_duplicate_sent(self):
        s, job, _ = call("POST", "/api/leads/qualify", {"keyword": "Deck Design", "state": "Georgia", "city": "Savannah"})
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded")
        self.assertEqual(j["result"]["skipped_sent"], 3)  # 2 sent now + R5 seeded as sent
        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["businesses_found"], 9)
        self.assertEqual(st["emails_sent"], 3)

    def test_g_suppression_cancels_and_blocks(self):
        _, dl, _ = call("GET", "/api/drafts?status=AWAITING_REVIEW")
        r6 = [d for d in dl["drafts"] if d["recipient_email"] == "x@r6.test"][0]
        s, b, _ = call("POST", "/api/suppression", {"value": "not-an-email"})
        self.assertEqual(s, 400)
        s, b, _ = call("POST", "/api/suppression", {"value": "@R6.test", "reason": "asked to unsubscribe"})
        self.assertEqual(s, 200, b)
        _, d, _ = call("GET", f"/api/drafts/{r6['id']}")
        self.assertEqual(d["status"], "CANCELLED")
        s, d, _ = call("POST", f"/api/drafts/{r6['id']}/reopen")
        self.assertEqual(s, 200)
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/approve", {})
        self.assertEqual(s, 400)
        self.assertIn("suppression list", b["detail"])
        call("DELETE", "/api/suppression?value=@r6.test")
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/approve", {})
        self.assertEqual(s, 200, b)
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/cancel")
        self.assertEqual(b["status"], "CANCELLED")


class T07Concurrency(unittest.TestCase):
    def test_second_job_rejected_while_running(self):
        import pipeline

        gate = threading.Event()
        original = pipeline.qualify_leads

        def slow(*a, **k):
            gate.wait(10)
            return {"processed": 0, "skipped_sent": 0, "ai_enabled": False, "status_counts": {}, "leads": []}

        pipeline.qualify_leads = slow
        try:
            s1, j1, _ = call("POST", "/api/leads/qualify", {"keyword": "x"})
            self.assertEqual(s1, 202)
            s2, b2, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 1})
            self.assertEqual(s2, 409)
            self.assertEqual(b2["active_job"]["id"], j1["id"])
            s3, _, _ = call("POST", "/api/leads/search", SEARCH)
            self.assertEqual(s3, 409)
        finally:
            gate.set()
            wait_job(j1["id"])
            pipeline.qualify_leads = original


class T08Units(unittest.TestCase):
    def test_template_fallback_fills_placeholders(self):
        import pipeline
        from mailer.templates import load_template

        subj, body = pipeline._template_email(load_template(), {"business_name": "Acme", "city": "Savannah", "contact_name": "Jane Roe"})
        self.assertEqual(subj, "Quick question for Acme")
        self.assertTrue(body.startswith("Hi Jane,"))
        self.assertNotIn("{{", body)
        _, body2 = pipeline._template_email(load_template(), {"business_name": "Acme", "city": "X"})
        self.assertTrue(body2.startswith("Hi Acme team,"))

    def test_ai_email_greets_recipient_not_sender(self):
        from ai.email_generator import generate_email

        class SenderGreeter:
            def generate(self, prompt):
                return json.dumps({"subject": "s", "body": "Hi David,\n\nWe help builders.\n\nWould a call help?"})

        lead = {"business_name": "Acme", "contact_name": "Jane Roe"}
        _, body = generate_email(SenderGreeter(), lead, {"subject": "x", "body": "Hi {{first_name}}"}, sender_name="David Sam")
        self.assertTrue(body.startswith("Hi Jane,\n\nWe help builders."), body)
        _, body = generate_email(SenderGreeter(), {"business_name": "Acme"}, None, sender_name="David Sam")
        self.assertTrue(body.startswith("Hi Acme team,"), body)

    def test_settings_paths_absolute(self):
        self.assertTrue(Path(settings.database_path).is_absolute())
        self.assertTrue(Path(settings.export_dir).is_absolute())

    def test_scorer_unchanged(self):
        from leads.scorer import score

        lead = {"business_name": "Deck Co", "state": "Georgia", "website": "w", "email": "a@b.co", "services": "x"}
        self.assertEqual(score(lead, "deck", "Georgia", ""), (90, "QUALIFIED"))
        self.assertEqual(score({"business_name": "x"}, "deck"), (0, "REJECTED"))

    def test_scorer_matches_state_code(self):
        from leads.scorer import score

        # Foursquare stores "AL"; the UI sends "Alabama".
        lead = {"business_name": "Deck Co", "state": "AL", "city": "Loxley", "website": "w", "email": "a@b.co", "services": "x"}
        self.assertEqual(score(dict(lead), "deck", "Alabama", "")[0], 90)
        self.assertEqual(score(dict(lead), "deck", "AL", "")[0], 90)
        self.assertEqual(score(dict(lead), "deck", "California", "")[0], 70)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class T09Outreach(unittest.TestCase):
    def test_recipient_type_evidence(self):
        from ai.recipient_strategy import decide, suggest_from_evidence

        self.assertEqual(suggest_from_evidence("info@acme.com")[0], "general")
        self.assertEqual(suggest_from_evidence("Sales@acme.com")[0], "sales")
        self.assertEqual(suggest_from_evidence("projects@acme.com")[0], "technical")
        self.assertEqual(suggest_from_evidence("x@acme.com", "Owner & Founder")[0], "owner")
        # A personal address is not evidence of a role.
        self.assertEqual(suggest_from_evidence("jane.roe@acme.com"), (None, ""))
        # User choice wins; AI needs evidence; otherwise the default is used and flagged.
        self.assertEqual(decide({"recipient_type": "sales", "recipient_type_source": "user", "email": "info@a.com"})[:2], ("sales", "user"))
        self.assertEqual(decide({"email": "jane@a.com"}, {"recipient_type": "owner", "recipient_type_evidence": ""})[:2], ("general", "default"))
        self.assertEqual(decide({"email": "jane@a.com"}, {"recipient_type": "owner", "recipient_type_evidence": "Signed as owner on site"})[:2], ("owner", "ai"))
        self.assertEqual(decide({"email": "jane@a.com"}, None, "technical")[:2], ("technical", "default"))

    def test_each_recipient_type_changes_prompt(self):
        from ai.email_generator import build_prompt
        from ai.recipient_strategy import RECIPIENT_TYPES

        ident = {"name": "David Sam", "company": "US Archit LLC", "website": "www.usarchit.com"}
        lead = {"business_name": "Acme Builders", "industry": "General Contractor"}
        for key, t in RECIPIENT_TYPES.items():
            p = build_prompt(lead, ident, key)
            self.assertIn(t["label"], p)
            self.assertIn(t["cta"], p)
            self.assertIn("US Archit LLC", p)
            self.assertNotIn("BuildAxis", p)
        p = build_prompt(lead, ident, "owner", prospect_fit="competitor",
                         history={"state": "previously_contacted", "last_sent_at": "2026-01-02T00:00:00+00:00"})
        self.assertIn("Possible competitor", p)
        self.assertIn("We emailed this address before (last on 2026-01-02)", p)
        p = build_prompt(lead, ident, "owner")
        self.assertIn("First email to this address", p)

    def test_ai_failure_falls_back_to_reviewable_text(self):
        import outreach

        class Broken:
            def generate(self, prompt):
                return "Sorry, I can't help with that."

        lead = {"id": 1, "business_name": "Acme", "email": "info@acme.test", "proposal_id": "1"}
        subject, body, source, err = outreach.build_content(lead, "general", "1", None, ai=Broken())
        self.assertEqual(source, "template")
        self.assertIn("AI generation failed", err)
        self.assertTrue(body.startswith("Hi Acme team,"))
        self.assertIn("Architectural", subject)  # proposal #1 subject
        self.assertNotIn("Alan Adam", body)       # proposal's own signature is not used

    def test_malformed_ai_json(self):
        from ai.json_utils import parse_json_object

        self.assertEqual(parse_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json_object('Here you go: {"a": 2} thanks'), {"a": 2})
        for bad in ("", None, "no json here", "[1, 2]", "{broken"):
            with self.assertRaises(ValueError):
                parse_json_object(bad)

    def test_settings_persist_and_validate(self):
        s, b, _ = call("PUT", "/api/settings", {"ai_max_words": 5})
        self.assertEqual(s, 400)
        self.assertIn("ai_max_words", b["detail"])
        s, b, _ = call("PUT", "/api/settings", {"bogus": 1})
        self.assertEqual(s, 400)
        s, b, _ = call("PUT", "/api/settings", {"warmup_test_recipients": "me@cubix.test, not-an-email"})
        self.assertEqual(s, 400)
        s, b, _ = call("PUT", "/api/settings", {
            "ai_max_words": 120, "company_postal_address": "1 Test St, Savannah GA",
            "sender_company": "US Archit LLC", "warmup_test_recipients": "me@cubix.test",
            "default_dry_run": True,
        })
        self.assertEqual(s, 200, b)
        _, b, _ = call("GET", "/api/settings")
        self.assertEqual(b["settings"]["ai_max_words"], 120)
        self.assertEqual(b["identity"]["company"], "US Archit LLC")
        self.assertIn("1 Test St", b["footer_preview"])
        _, cfg, _ = call("GET", "/api/config")
        self.assertEqual(cfg["sender"]["company"], "US Archit LLC")
        call("PUT", "/api/settings", {"sender_company": ""})  # back to .env value
        _, b, _ = call("GET", "/api/settings")
        self.assertEqual(b["identity"]["company"], "Cubix Test LLC")

    def test_sender_accounts_crud_and_secrets(self):
        s, b, _ = call("POST", "/api/sender-accounts", {"from_email": "bad", "smtp_host": "smtp.x.com", "password": "p"})
        self.assertEqual(s, 400)
        s, b, _ = call("POST", "/api/sender-accounts", {"from_email": "a@b.co", "smtp_host": "smtp.x.com"})
        self.assertEqual(s, 400)  # password required
        s, b, _ = call("POST", "/api/sender-accounts", {
            "provider": "gmail", "from_email": "a@b.co", "smtp_host": "smtp.x.com", "password": "p", "daily_limit": 99999})
        self.assertEqual(s, 400)  # above the provider ceiling

        s, acc, _ = call("POST", "/api/sender-accounts", {
            "label": "Sink", "provider": "custom", "from_name": "Second Sender", "from_email": "second@cubix.test",
            "smtp_host": "127.0.0.1", "smtp_port": SMTP.port, "security": "none",
            "username": "second@cubix.test", "password": "very-secret-pw", "account_age": "new",
        })
        self.assertEqual(s, 201, acc)
        self.assertTrue(acc["has_password"])
        self.assertTrue(acc["warmup_enabled"])  # new accounts start with warm-up on
        self.assertEqual(acc["effective_daily_limit"], 5)  # warm-up day 1
        _, lst, _ = call("GET", "/api/sender-accounts")
        self.assertNotIn("very-secret-pw", json.dumps(lst))
        self.assertNotIn("password_enc", json.dumps(lst))
        # Stored encrypted, never in plain text.
        raw = db.rows("SELECT password_enc FROM sender_accounts WHERE id = %d" % acc["id"])[0]["password_enc"]
        self.assertNotIn("very-secret-pw", raw)

        s, t, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test")
        self.assertTrue(t["ok"], t)
        self.assertEqual(t["account"]["status"], "ready")

        # Test emails only to authorized addresses (set in test_settings_persist_and_validate).
        call("PUT", "/api/settings", {"warmup_test_recipients": "me@cubix.test"})
        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test-email", {"to": "stranger@else.test"})
        self.assertEqual(s, 400)
        before = len(SMTP.messages)
        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test-email", {"to": "me@cubix.test"})
        self.assertEqual(s, 200, b)
        self.assertTrue(b["ok"], b)
        self.assertEqual(len(SMTP.messages), before + 1)
        self.assertEqual(b["account"]["sent_today"], 1)

        # Wrong port -> clear connection error, recorded in history.
        s, b, _ = call("PATCH", f"/api/sender-accounts/{acc['id']}", {"smtp_port": fakes.free_port()})
        self.assertIsNone(b["last_test_ok"])  # connection changed -> needs a new test
        s, t, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test")
        self.assertFalse(t["ok"])
        self.assertIn("Could not connect", t["message"])
        self.assertTrue(any(e["kind"] == "test" and e["status"] == "error" for e in t["account"]["events"]))

        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/default")
        self.assertEqual(s, 200)
        self.assertTrue(b["is_default"])
        s, b, _ = call("DELETE", f"/api/sender-accounts/{acc['id']}")
        self.assertEqual(s, 200)
        _, lst, _ = call("GET", "/api/sender-accounts")
        self.assertIsNotNone(lst["default_id"])  # another account became default

    def test_auth_error_and_quota_cooldown(self):
        import smtplib
        from mailer import accounts
        from database import outreach_db as odb

        aid = odb.insert_account({"label": "q", "source": "db", "provider": "gmail", "from_email": "q@cubix.test",
                                  "smtp_host": "127.0.0.1", "smtp_port": 1, "security": "none", "username": "q",
                                  "password_enc": __import__("utils.secret_box", fromlist=["x"]).encrypt("p"),
                                  "is_active": 1, "daily_limit": 10, "min_delay_seconds": 0, "warmup_enabled": 0})

        class BadLogin:
            def __init__(self, conn):
                pass

            def test_connection(self):
                raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

        r = accounts.test_connection(aid, mailer_factory=BadLogin)
        self.assertFalse(r["ok"])
        self.assertIn("App Password", r["message"])

        kind, msg, cd = accounts.record_send_error(
            aid, smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"))
        self.assertEqual(kind, "quota")
        self.assertIn("Paused", accounts.blocked_reason(odb.account_row(aid)))
        accounts.clear_cooldown(aid)
        self.assertIsNone(accounts.blocked_reason(odb.account_row(aid)))
        odb.delete_account_row(aid)

    def test_warmup_ramp(self):
        from datetime import date, timedelta
        from mailer.accounts import effective_daily_limit

        start = (date.today() - timedelta(days=3)).isoformat()
        row = {"daily_limit": 20, "warmup_enabled": 1, "warmup_start_date": start,
               "warmup_start_limit": 5, "warmup_daily_increase": 2}
        self.assertEqual(effective_daily_limit(row), 11)
        row["warmup_start_date"] = (date.today() - timedelta(days=60)).isoformat()
        self.assertEqual(effective_daily_limit(row), 20)  # never above the account limit
        row["warmup_enabled"] = 0
        self.assertEqual(effective_daily_limit(row), 20)

    def test_draft_claim_is_atomic(self):
        from database import outreach_db as odb

        d = odb.create_draft({"lead_id": 999, "recipient_email": "z@z.test", "subject": "s", "body": "b",
                              "status": odb.APPROVED})
        self.assertTrue(odb.update_draft(d["id"], {"status": odb.SENDING}, only_if_status=(odb.APPROVED,)))
        self.assertFalse(odb.update_draft(d["id"], {"status": odb.SENDING}, only_if_status=(odb.APPROVED,)))
        odb.update_draft(d["id"], {"status": odb.CANCELLED})

    def test_placeholder_address_blocked(self):
        import outreach

        problems, _ = outreach.check({"recipient_email": "info@example.com", "subject": "s", "body": "b",
                                      "sender_account_id": None, "context": {}})
        self.assertTrue(any("placeholder" in p for p in problems))
        self.assertTrue(any("sending account" in p for p in problems))

    def test_legacy_dbs_get_new_columns(self):
        cols = {r["name"] for r in db.rows("PRAGMA table_info(leads)")}
        self.assertTrue({"recipient_type", "prospect_fit", "proposal_id"} <= cols)
        cols = {r["name"] for r in db.rows("PRAGMA table_info(email_log)")}
        self.assertTrue({"message_id", "sender_account_id", "draft_id"} <= cols)

    def test_qualify_saves_proposal_fit_and_recipient_type(self):
        rows = db.rows("SELECT email, proposal_id, proposal_category, prospect_fit, recipient_type, "
                       "recipient_type_source FROM leads WHERE email = 'hello@acmedecks.test'")
        self.assertTrue(rows)
        r = rows[0]
        self.assertTrue(r["proposal_category"], r)
        self.assertIn(r["prospect_fit"], ("customer", "partner", "competitor", "uncertain"))
        self.assertEqual((r["recipient_type"], r["recipient_type_source"]), ("general", "rule"))

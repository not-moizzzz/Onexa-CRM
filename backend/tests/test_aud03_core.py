"""AUD-03 final core: email quality, evidence-based dedup, discard persistence,
provider fixes and the full mocked pipeline.

Every test uses its own temporary SQLite database. Business sources, website
checks, website scraping, AI and draft content are stubbed: no network, no
SMTP, no paid APIs, no external websites.

Run from backend/:  python -m pytest -q tests/test_aud03_core.py
"""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database.db as db
from config.settings import settings
import outreach
import pipeline
from database import outreach_db as odb
from database.discovery_db import upsert_discovered
from discovery.merge import merge_records, name_relation, same_place
from enrichment import email_selection as es
from leads.discovery import classify_lead, usable_email
from leads.scorer import qualify_lead
from models.lead import normalize
from scraper.website_scraper import WebsiteScraper


class IsolatedDB(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_db = db.DB
        self._saved_path = settings.database_path
        db.DB = Path(self._tmp.name) / "aud03.sqlite3"
        # The discovery cache follows settings.database_path: keep it isolated too.
        object.__setattr__(settings, "database_path", db.DB)
        db.init_db()
        odb.init_outreach()

    def tearDown(self):
        db.DB = self._saved_db
        object.__setattr__(settings, "database_path", self._saved_path)
        self._tmp.cleanup()


# ---------------------------------------------------------------------------
# Part 2 / 9: email quality
# ---------------------------------------------------------------------------

class EmailQualityTests(unittest.TestCase):
    def lead(self, email, website="", website_status="available", **extra):
        return {"business_name": "Bright Smile Dental", "industry": "Dentist", "email": email,
                "website": website, "website_status": website_status, "state": "Michigan",
                "city": "Detroit", **extra}

    def test_valid_business_email_on_own_domain_qualifies(self):
        lead = self.lead("info@brightsmile.test", "https://brightsmile.test")
        self.assertTrue(usable_email(lead["email"], status="VALID"))
        self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "QUALIFIED")
        self.assertIn("mailbox not verified", lead["qualification_reason"])
        self.assertEqual(classify_lead(lead)["business_lead_type"], "WEBSITE")
        self.assertEqual(es.evaluate(lead["email"], website=lead["website"])["tier"], "high")

    def test_gmail_and_outlook_are_not_rejected(self):
        for email in ("brightsmiledental@gmail.com", "frontdesk@outlook.com", "smile@yahoo.com"):
            with self.subTest(email=email):
                lead = self.lead(email, "https://brightsmile.test")
                self.assertEqual(es.quality_problem(email), "")
                self.assertTrue(usable_email(email, status="VALID"))
                self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "QUALIFIED")
                self.assertEqual(es.evaluate(email, website=lead["website"])["tier"], "medium")

    def test_noreply_and_automated_addresses_never_qualify(self):
        for email in ("noreply@brightsmile.test", "no-reply@brightsmile.test", "donotreply@brightsmile.test",
                      "do-not-reply@brightsmile.test", "notifications@brightsmile.test",
                      "mailer-daemon@brightsmile.test", "alerts@brightsmile.test"):
            with self.subTest(email=email):
                lead = self.lead(email, "https://brightsmile.test")
                self.assertEqual(es.quality_problem(email), "automated or no-reply mailbox")
                self.assertFalse(usable_email(email, status="VALID"))
                self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "REJECTED")
                self.assertIn("automated or no-reply", lead["qualification_reason"])
                self.assertEqual(classify_lead(lead)["business_lead_type"], "DISCARDED")

    def test_malformed_addresses_never_qualify(self):
        for email in ("info@", "@brightsmile.test", "info@@brightsmile.test", "info@brightsmile",
                      "in fo@brightsmile.test", "info..desk@brightsmile.test", "info.@brightsmile.test"):
            with self.subTest(email=email):
                self.assertEqual(es.quality_problem(email), "malformed email address")
                self.assertFalse(usable_email(email, status="VALID"))
                lead = self.lead(email, "https://brightsmile.test")
                self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "REJECTED")

    def test_platform_and_placeholder_addresses_never_qualify(self):
        for email in ("support@wix.com", "info@example.com", "owner@yelp.com"):
            with self.subTest(email=email):
                self.assertTrue(es.quality_problem(email))
                self.assertFalse(usable_email(email, status="VALID"))
        # A real business sub-domain under a reserved name is not a placeholder.
        self.assertEqual(es.quality_problem("info@clinic.example.org"), "")

    def test_agency_email_is_not_mistaken_for_the_business(self):
        ranked = es.rank([
            {"email": "hello@pixelagency.test", "sources": ["website"],
             "contexts": [{"url": "https://brightsmile.test/", "footer": True, "before": "Website designed by"}]},
            {"email": "info@brightsmile.test", "sources": ["website"],
             "contexts": [{"url": "https://brightsmile.test/contact", "mailto": True}]},
        ], website="https://brightsmile.test", business_name="Bright Smile Dental")
        by_email = {item["email"]: item for item in ranked}
        self.assertEqual(by_email["hello@pixelagency.test"]["tier"], "excluded")
        self.assertEqual(es.best(ranked)["email"], "info@brightsmile.test")
        # An agency address that is the only candidate is still never selected.
        email, chosen, _, _ = es.choose_email("", scraped=[ranked_item for ranked_item in [
            {"email": "hello@pixelagency.test", "sources": ["website"],
             "contexts": [{"url": "https://brightsmile.test/", "before": "Site by"}]}]],
            website="https://brightsmile.test", business_name="Bright Smile Dental")
        self.assertEqual((email, chosen), ("", None))

    def test_multiple_candidates_pick_the_strongest_not_alphabetical(self):
        email, chosen, ranked, _ = es.choose_email("", scraped=[
            {"email": "admin@brightsmile.test", "sources": ["website"], "contexts": [{"url": "https://brightsmile.test/"}]},
            {"email": "appointments@brightsmile.test", "sources": ["website"],
             "contexts": [{"url": "https://brightsmile.test/contact-us", "mailto": True}]},
            {"email": "noreply@brightsmile.test", "sources": ["website"], "contexts": []},
        ], website="https://brightsmile.test", business_name="Bright Smile Dental")
        self.assertEqual(email, "appointments@brightsmile.test")
        prov = es.provenance(ranked, email)
        chosen_row = next(item for item in prov if item["selected"])
        self.assertEqual(chosen_row["origin"], "Contact page")
        self.assertEqual(next(item for item in prov if item["email"].startswith("noreply"))["tier"], "excluded")

    def test_provider_email_is_not_replaced_by_a_weaker_scraped_one(self):
        email, chosen, ranked, decision = es.choose_email(
            "brightsmiledental@gmail.com", existing_source="Foursquare",
            scraped=[{"email": "office@unrelated-supplier.test", "sources": ["website"],
                      "contexts": [{"url": "https://brightsmile.test/contact"}]}],
            website="https://brightsmile.test", business_name="Bright Smile Dental")
        self.assertEqual(email, "brightsmiledental@gmail.com")
        self.assertIn("kept the existing address", decision)
        self.assertEqual(es.provenance(ranked, email)[0]["origin"], "Foursquare")

    def test_invalid_provider_email_is_replaced_by_a_usable_scraped_one(self):
        email, *_ = es.choose_email(
            "noreply@brightsmile.test", existing_source="OpenStreetMap",
            scraped=[{"email": "info@brightsmile.test", "sources": ["website"],
                      "contexts": [{"url": "https://brightsmile.test/contact"}]}],
            website="https://brightsmile.test", business_name="Bright Smile Dental")
        self.assertEqual(email, "info@brightsmile.test")

    def test_missing_email_or_phone_only_is_never_eligible(self):
        lead = self.lead("", "https://brightsmile.test", phone="313-555-0100")
        self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "REJECTED")
        self.assertIn("No business email", lead["qualification_reason"])
        self.assertEqual(classify_lead(lead)["business_lead_type"], "DISCARDED")

    def test_excluded_confidence_blocks_eligibility(self):
        lead = self.lead("office@brightsmile.test", "https://brightsmile.test", email_confidence="excluded")
        self.assertEqual(classify_lead(lead)["business_lead_type"], "DISCARDED")
        self.assertEqual(qualify_lead(lead, "dental", "Michigan", "Detroit"), "REJECTED")

    def test_syntax_check_never_claims_deliverability(self):
        lead = self.lead("info@brightsmile.test", "https://brightsmile.test")
        qualify_lead(lead, "dental", "Michigan", "Detroit")
        self.assertEqual(lead["email_status"], "VALID")  # format only
        self.assertNotIn("deliverable", lead["qualification_reason"].lower())
        self.assertNotEqual(lead["email_status"], "VERIFIED")

    def test_provenance_categories(self):
        self.assertEqual(es.origin(["Foursquare"]), "Foursquare")
        self.assertEqual(es.origin(["website"], ["https://a.test/"]), "Website")
        self.assertEqual(es.origin(["website"], ["https://a.test/contact"]), "Contact page")
        self.assertEqual(es.origin(["OpenStreetMap"]), "Business directory")
        self.assertEqual(es.origin(["Overture Maps"]), "Business directory")
        self.assertEqual(es.origin(["manual"]), "Manual entry")
        self.assertEqual(es.origin(["saved"]), "Other provider")


# ---------------------------------------------------------------------------
# Part 3 / 9: evidence-based deduplication
# ---------------------------------------------------------------------------

def rec(pid, name, lat=None, lon=None, **fields):
    source = {"foursquare": "Foursquare", "osm": "OpenStreetMap", "overture": "Overture Maps"}[pid.split(":")[0]]
    return {"provider_id": pid, "source": source, "business_name": name, "latitude": lat, "longitude": lon,
            **fields}


class DedupTests(unittest.TestCase):
    def merged(self, *records):
        out, removed = merge_records(list(records))
        return out, removed

    def test_same_business_from_three_providers_merges_and_keeps_all_ids(self):
        out, removed = self.merged(
            rec("foursquare:a", "Bright Smile Dental", 42.3300, -83.0400, phone="(313) 555-0100",
                website="https://brightsmile.test"),
            rec("osm:node/1", "Bright Smile Dental", 42.3301, -83.0401, phone="+1 313 555 0100"),
            rec("overture:x", "Bright Smile Dental", 42.3302, -83.0399, email="info@brightsmile.test"),
        )
        self.assertEqual((len(out), removed), (1, 2))
        self.assertEqual(set(out[0]["provider_ids"]), {"foursquare:a", "osm:node/1", "overture:x"})
        self.assertEqual(out[0]["email"], "info@brightsmile.test")  # gaps filled from other sources

    def test_slightly_different_names_merge_only_with_evidence(self):
        a = rec("foursquare:a", "Acme Dental", 42.33, -83.04, phone="313-555-0101")
        b = rec("osm:node/2", "Acme Dental Clinic", 42.3301, -83.0401, phone="313 555 0101")
        self.assertEqual(name_relation(a["business_name"], b["business_name"]), "same")
        self.assertEqual(len(self.merged(a, b)[0]), 1)
        c = rec("foursquare:c", "Smile Dental Clinic", 42.33, -83.04)
        d = rec("osm:node/3", "Dental Clinic", 42.3301, -83.0401)
        self.assertEqual(len(self.merged(c, d)[0]), 2)  # overlap only, nothing corroborating
        d_phone = {**d, "phone": "313-555-0199"}
        c_phone = {**c, "phone": "313-555-0199"}
        self.assertEqual(len(self.merged(c_phone, d_phone)[0]), 1)  # same phone corroborates

    def test_same_name_at_different_addresses_stays_separate(self):
        out, _ = self.merged(
            rec("foursquare:a", "Bright Smile Dental", address="120 Main St, Detroit", street="120 Main St"),
            rec("osm:node/4", "Bright Smile Dental", address="480 Main St, Detroit", street="480 Main St"),
        )
        self.assertEqual(len(out), 2)

    def test_nearby_businesses_with_similar_names_stay_separate(self):
        out, _ = self.merged(
            rec("foursquare:a", "Smile Dental", 42.3300, -83.0400),
            rec("osm:node/5", "Pearl Dental Studio", 42.3302, -83.0402),
            rec("overture:y", "Bright Smile Dental", 42.3301, -83.0401),
        )
        self.assertEqual(len(out), 3)

    def test_branches_of_one_chain_stay_separate(self):
        out, _ = self.merged(
            rec("foursquare:k1", "KFC", 31.5000, 74.3000, website="https://kfc.test", phone="111-532-532"),
            rec("foursquare:k2", "KFC", 31.5004, 74.3004, website="https://kfc.test", phone="111-532-532"),
            rec("osm:node/6", "KFC", 31.5300, 74.3300, website="https://kfc.test", phone="111-532-532"),
        )
        self.assertEqual(len(out), 3)

    def test_conflicting_website_phone_or_email_domain_keeps_records_apart(self):
        base = rec("foursquare:a", "Bright Smile Dental", 42.3300, -83.0400)
        for field, mine, theirs in (("website", "https://brightsmile.test", "https://brightsmile-dearborn.test"),
                                    ("phone", "313-555-0100", "313-555-0177"),
                                    ("email", "info@brightsmile.test", "info@othersmile.test")):
            with self.subTest(field=field):
                a = {**base, field: mine}
                b = {**rec("osm:node/7", "Bright Smile Dental", 42.3301, -83.0401), field: theirs}
                self.assertFalse(same_place(a, b))
                self.assertEqual(len(self.merged(a, b)[0]), 2)
        # Generic mail providers say nothing about which business it is.
        a = {**base, "email": "smile1@gmail.com"}
        b = {**rec("osm:node/8", "Bright Smile Dental", 42.3301, -83.0401), "email": "smile2@gmail.com"}
        self.assertEqual(len(self.merged(a, b)[0]), 1)

    def test_missing_coordinates(self):
        same_addr = self.merged(
            rec("foursquare:a", "Bright Smile Dental", address="120 Main St, Detroit, MI 48226"),
            rec("osm:node/9", "Bright Smile Dental", address="120 Main St, Detroit, MI 48226"),
        )[0]
        self.assertEqual(len(same_addr), 1)
        no_evidence = self.merged(rec("foursquare:a", "Bright Smile Dental"),
                                  rec("osm:node/9", "Bright Smile Dental"))[0]
        self.assertEqual(len(no_evidence), 2)  # a name alone is not enough
        one_coord = self.merged(rec("foursquare:a", "Bright Smile Dental", 42.33, -83.04, phone="313-555-0100"),
                                rec("osm:node/9", "Bright Smile Dental", phone="313-555-0100"))[0]
        self.assertEqual(len(one_coord), 2)  # unknown location: not merged on phone alone

    def test_missing_phones(self):
        out, _ = self.merged(rec("foursquare:a", "Bright Smile Dental", 42.3300, -83.0400),
                             rec("osm:node/9", "Bright Smile Dental", 42.3301, -83.0401))
        self.assertEqual(len(out), 1)  # same name, ~14 m apart, nothing contradicts
        far, _ = self.merged(rec("foursquare:a", "Bright Smile Dental", 42.3300, -83.0400),
                             rec("osm:node/9", "Bright Smile Dental", 42.3320, -83.0400))
        self.assertEqual(len(far), 2)  # ~220 m with no corroborating identifier

    def test_cluster_never_absorbs_a_record_that_contradicts_a_member(self):
        out, _ = self.merged(
            rec("foursquare:a", "Bright Smile Dental", 42.3300, -83.0400, phone="313-555-0100"),
            rec("osm:node/1", "Bright Smile Dental", 42.3301, -83.0401),
            rec("overture:x", "Bright Smile Dental", 42.3302, -83.0402, phone="313-555-0177"),
        )
        self.assertEqual(len(out), 2)


# ---------------------------------------------------------------------------
# Part 4 / 9: discard persistence
# ---------------------------------------------------------------------------

REPORT_KEYS = dict(returned=0, raw_total=0, duplicates=0, unique=0, regions_searched=1, partial=False,
                   area={"label": "Detroit"}, outside_boundary=0, not_configured=[], provider_errors={})


def fake_discover(raw_records):
    def discover(keyword, country, state, county, city, zip_code, **kwargs):
        merged, dupes = merge_records([dict(r) for r in raw_records])
        sources = {r["source"] for r in raw_records}
        report = {**REPORT_KEYS, "returned": len(raw_records), "raw_total": len(raw_records),
                  "duplicates": dupes, "unique": len(merged),
                  "providers": {s: {"status": "success"} for s in sources} or {"Foursquare": {"status": "success"}}}
        return merged, report
    return discover


SITES = {"https://brightsmile.test": "available", "https://down-dental.test": "inaccessible",
         "https://notify-dental.test": "available", "https://old-dental.test": "available"}


def fake_check(url, **kwargs):
    return SITES.get(str(url).rstrip("/"), "unknown")


def find(raw):
    with patch.object(pipeline.discovery_engine, "discover", fake_discover(raw)), \
         patch("leads.discovery.check_website", fake_check):
        return pipeline.find_businesses("dental", "United States", "Michigan", "Wayne", "Detroit", "", None)


OLD = rec("foursquare:old", "Old Dental", 42.3400, -83.0500, website="https://old-dental.test",
          email="hello@old-dental.test", address="9 Elm St, Detroit", city="Detroit", state="Michigan",
          industry="Dentist")


class DiscardPersistenceTests(IsolatedDB):
    def lead_by_name(self, name):
        return next(row for row in db.get_all() if row["business_name"] == name)

    def test_discard_survives_rediscovery_provider_update_restart_and_refresh(self):
        first = find([OLD])
        lead_id = first["leads"][0]["id"]
        self.assertEqual(first["leads"][0]["lead_status"], "NEW")
        db.discard_lead(lead_id, reason="Not a fit")

        # Rediscovered: same record, plus a new provider record for the same
        # place with updated data (a phone that was missing).
        updated = [OLD, rec("overture:old-v2", "Old Dental", 42.34005, -83.05005, phone="313-555-0123",
                            website="https://old-dental.test")]
        again = find(updated)
        self.assertEqual([row["id"] for row in again["leads"]], [lead_id])  # one business, same id
        self.assertEqual(again["leads"][0]["lead_status"], "DISCARDED")
        self.assertEqual(again["leads"][0]["business_lead_type"], "DISCARDED")
        self.assertEqual(again["provider_summary"]["with_website_email"], 0)

        # A provider listing the same place under a brand-new id is matched by evidence.
        moved = find([rec("osm:node/old-new", "Old Dental", 42.34001, -83.05001, website="https://old-dental.test")])
        self.assertEqual([row["id"] for row in moved["leads"]], [lead_id])
        row = db.get_by_ids([lead_id])[0]
        self.assertEqual(row["lead_status"], "DISCARDED")
        self.assertEqual(row["phone"], "313-555-0123")  # provider data still refreshed
        self.assertIn("osm:node/old-new", json.loads(row["provider_ids"]))

        # Restart: fresh module state, schema checks run again.
        db._migrated.discard(str(db.DB))
        odb._ready.discard(str(db.DB))
        db.init_db()
        odb.init_outreach()
        self.assertEqual(db.get_by_ids([lead_id])[0]["lead_status"], "DISCARDED")
        # Refresh: the lists the screens read.
        self.assertIn(lead_id, [row["id"] for row in db.get_discarded()])
        self.assertEqual(len([row for row in db.get_all() if row["business_name"] == "Old Dental"]), 1)

    def test_qualify_never_revives_a_discard(self):
        find([OLD])
        lead_id = self.lead_by_name("Old Dental")["id"]
        db.discard_lead(lead_id, reason="Not a fit")
        with patch.object(WebsiteScraper, "enrich", lambda self, url, **k: {}), \
             patch.object(pipeline, "GeminiClient", lambda: None):
            pipeline.qualify_leads("dental", "Michigan", "Detroit")
        self.assertEqual(db.get_by_ids([lead_id])[0]["lead_status"], "DISCARDED")

    def test_discard_made_while_qualify_runs_is_kept(self):
        find([OLD])
        lead_id = self.lead_by_name("Old Dental")["id"]

        def enrich(scraper, url, **kwargs):
            db.discard_lead(lead_id, reason="Discarded by the user mid-run")
            return {}

        with patch.object(WebsiteScraper, "enrich", enrich), patch.object(pipeline, "GeminiClient", lambda: None):
            pipeline.qualify_leads("dental", "Michigan", "Detroit")
        row = db.get_by_ids([lead_id])[0]
        self.assertEqual(row["lead_status"], "DISCARDED")
        self.assertEqual(row["discard_reason"], "Discarded by the user mid-run")

    def test_legacy_email_upsert_never_deletes_discarded_or_campaign_rows(self):
        db.upsert_leads([normalize({"business_name": "Old Dental", "email": "hello@old-dental.test"}, "test")])
        old = self.lead_by_name("Old Dental")
        db.discard_lead(old["id"], reason="Not a fit")
        db.upsert_leads([normalize({"business_name": "Old Dental Group", "email": "hello@old-dental.test"}, "test")])
        rows = [row for row in db.get_all() if row["email"] == "hello@old-dental.test"]
        self.assertEqual([row["id"] for row in rows], [old["id"]])  # refreshed in place, same id
        self.assertEqual(rows[0]["lead_status"], "DISCARDED")
        self.assertEqual(rows[0]["discard_reason"], "Not a fit")

        db.upsert_leads([normalize({"business_name": "Camp Co", "email": "team@camp.test"}, "test")])
        camp = self.lead_by_name("Camp Co")
        campaign = odb.create_campaign("C", "bulk", "", "")
        odb.add_campaign_leads(campaign["id"], [camp["id"]])
        db.upsert_leads([normalize({"business_name": "Camp Co (new)", "email": "team@camp.test"}, "test")])
        self.assertIn(camp["id"], [row["id"] for row in db.get_all()])  # campaign relationship kept

    def test_duplicate_sharing_a_discarded_email_is_excluded_and_restore_is_respected(self):
        find([OLD])
        db.discard_lead(self.lead_by_name("Old Dental")["id"], reason="Not a fit")
        # Another provider record that is not provably the same place (different
        # name, ~1 km away) but uses the discarded business's address.
        dup_record = rec("foursquare:odg", "Old Dental Group", 42.3500, -83.0500, email="Hello@Old-Dental.test ",
                         city="Detroit", state="Michigan", industry="Dentist")
        found = find([dup_record])
        dup = self.lead_by_name("Old Dental Group")
        self.assertEqual(dup["lead_status"], "DISCARDED")  # excluded automatically during discovery
        self.assertIn("Same email as discarded lead", dup["discard_reason"])
        self.assertEqual(found["leads"][0]["business_lead_type"], "DISCARDED")
        history = db.get_discard_history(dup["id"])
        self.assertEqual(history[0]["note"], db.EMAIL_DISCARD_NOTE)  # audited, restorable

        db.restore_lead(dup["id"])  # the user overrides the automatic exclusion
        find([dup_record])
        self.assertEqual(db.apply_email_exclusions([dup["id"]]), [])
        self.assertNotEqual(db.get_by_ids([dup["id"]])[0]["lead_status"], "DISCARDED")

    def test_restore_returns_a_lead_to_its_previous_status(self):
        find([OLD])
        lead = self.lead_by_name("Old Dental")
        db.update_lead_fields(lead["id"], {"lead_status": "QUALIFIED", "email_status": "VALID"})
        db.discard_lead(lead["id"], reason="Oops")
        restored = db.restore_lead(lead["id"])
        self.assertEqual(restored["lead_status"], "QUALIFIED")
        again = find([OLD])
        self.assertEqual(again["leads"][0]["lead_status"], "QUALIFIED")
        self.assertEqual(again["leads"][0]["business_lead_type"], "WEBSITE")


# ---------------------------------------------------------------------------
# Part 7: migration on an existing (older-schema) database copy
# ---------------------------------------------------------------------------

BASE_COLUMNS = ("business_name TEXT, website TEXT, industry TEXT, description TEXT, contact_name TEXT, "
                "job_title TEXT, email TEXT, phone TEXT, address TEXT, city TEXT, county TEXT, state TEXT, "
                "country TEXT, zip_code TEXT, linkedin_url TEXT, source TEXT, lead_score INTEGER DEFAULT 0, "
                "lead_status TEXT DEFAULT 'NEW', email_status TEXT DEFAULT 'UNKNOWN', email_sent INTEGER DEFAULT 0, "
                "sender_name TEXT, campaign_id TEXT, created_at TEXT, updated_at TEXT, sent_at TEXT, "
                "ai_analysis TEXT, services TEXT, discard_reason TEXT, discarded_at TEXT, previous_status TEXT, "
                "website_status TEXT")


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_db = db.DB
        self.original = Path(self._tmp.name) / "existing.sqlite3"
        with sqlite3.connect(self.original) as c:
            c.execute(f"CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, {BASE_COLUMNS})")
            c.execute("INSERT INTO leads (id, business_name, email, lead_status, email_sent, discard_reason, "
                      "website_status, campaign_id) VALUES (7, 'Kept Co', 'a@kept.test', 'QUALIFIED', 0, '', "
                      "'accessible', 'camp-1'), (12, 'Gone Co', 'b@gone.test', 'DISCARDED', 0, 'Not a fit', '', ''), "
                      "(40, 'Sent Co', 'c@sent.test', 'SENT', 1, '', 'available', 'camp-2')")
        self.copy = Path(self._tmp.name) / "copy.sqlite3"
        shutil.copy(self.original, self.copy)

    def tearDown(self):
        db.DB = self._saved_db
        self._tmp.cleanup()

    def snapshot(self, path):
        with sqlite3.connect(path) as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(
                "SELECT id, business_name, email, lead_status, email_sent, discard_reason, website_status, campaign_id "
                "FROM leads ORDER BY id")]

    def test_upgrade_adds_columns_only_and_keeps_rows_ids_and_values(self):
        before = self.snapshot(self.copy)
        original_bytes = self.original.read_bytes()
        db.DB = self.copy
        db._migrated.discard(str(self.copy))
        db.init_db()
        odb.init_outreach()
        db._migrated.discard(str(self.copy))
        db.init_db()  # idempotent second run
        with sqlite3.connect(self.copy) as c:
            columns = {r[1] for r in c.execute("PRAGMA table_info(leads)")}
            emails = c.execute("SELECT COUNT(*) FROM leads WHERE email_sources IS NOT NULL").fetchone()[0]
        self.assertTrue({"email_sources", "email_confidence", "business_lead_type", "provider_ids"} <= columns)
        self.assertEqual(self.snapshot(self.copy), before)  # same ids, statuses, campaigns
        self.assertEqual(emails, 0)  # new columns are empty, nothing rewritten
        self.assertEqual(self.original.read_bytes(), original_bytes)  # the original is untouched
        # Reversible: the added columns can be dropped and the old data reads the same.
        with sqlite3.connect(self.copy) as c:
            c.execute("ALTER TABLE leads DROP COLUMN email_sources")
        self.assertEqual(self.snapshot(self.copy), before)


# ---------------------------------------------------------------------------
# Part 5: provider fixes (B11, B12, B13, Overture ordering)
# ---------------------------------------------------------------------------

class ProviderTests(IsolatedDB):
    def test_osm_non_business_elements_are_skipped_and_query_requires_a_category(self):
        import providers.business_provider as osm

        class Resp:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"elements": [
                    {"type": "node", "id": 1, "lat": 42.33, "lon": -83.04, "tags": {"name": "Dental Street"}},
                    {"type": "node", "id": 2, "lat": 42.33, "lon": -83.04,
                     "tags": {"name": "Bright Smile Dental", "healthcare": "dentist"}},
                ]}

        osm._limiter.min_interval = 0
        sent = []
        with patch.object(osm.requests, "post", lambda url, data=None, **k: sent.append(data["data"]) or Resp()):
            found = osm.OSMOverpassProvider().search("dental", "United States", bbox=(42.3, -83.1, 42.4, -83.0))
        self.assertEqual([r["provider_id"] for r in found], ["osm:node/2"])
        self.assertIn('[~"^(amenity|shop|office|craft|tourism|healthcare|leisure)$"~"."]', sent[0])

    def test_overpass_network_timeout_fails_over_instead_of_splitting(self):
        import requests

        import providers.business_provider as osm
        from config.settings import settings

        osm._limiter.min_interval = 0
        posts = []

        def post(url, data=None, **kwargs):
            posts.append(url)
            raise requests.Timeout("read timed out")

        with patch.object(osm.requests, "post", post), patch.object(osm.time, "sleep", lambda s: None):
            with self.assertRaises(RuntimeError) as ctx:
                osm.OSMOverpassProvider().search("dental", "US", bbox=(42.3, -83.1, 42.4, -83.0), max_retries=2)
        self.assertNotIsInstance(ctx.exception, osm.OverpassAreaTooLarge)
        self.assertIn("timed out", str(ctx.exception))
        self.assertEqual(len(posts), 3)
        if len(settings.overpass_urls) > 1:
            self.assertGreater(len(set(posts)), 1)  # another endpoint was tried

    def test_foursquare_does_not_copy_the_searched_county(self):
        import providers.foursquare_provider as fp

        class R:
            status_code = 200
            headers = {}

            def json(self):
                return {"results": [{"fsq_place_id": "z", "name": "Bright Smile Dental", "latitude": 42.3,
                                     "longitude": -83.0, "location": {"locality": "Dearborn", "region": "MI",
                                                                      "country": "US"}}]}

        req = type("Req", (), {"get": staticmethod(lambda url, headers=None, params=None, timeout=None: R()),
                               "RequestException": Exception})
        with patch.object(fp, "requests", req), patch.dict(os.environ, {"FOURSQUARE_API_KEY": "k"}):
            rows = fp.search_foursquare("dental", "United States", "Michigan", "Wayne", "Detroit", "", 10)
        self.assertEqual(rows[0]["county"], "")

    def test_country_codes_are_normalized(self):
        self.assertEqual(normalize({"business_name": "A", "country": "US"}, "t")["country"], "United States")
        self.assertEqual(normalize({"business_name": "A", "country": "PK"}, "t")["country"], "Pakistan")
        self.assertEqual(normalize({"business_name": "A", "country": "Canada"}, "t")["country"], "Canada")

    def test_overture_orders_by_confidence_and_reports_truncation(self):
        try:
            import duckdb
        except ImportError:
            self.skipTest("duckdb not installed")
        from config.settings import settings
        from providers.overture_provider import OverturePlacesProvider

        path = os.path.join(self._tmp.name, "places.parquet")
        con = duckdb.connect()
        con.execute("""CREATE TABLE places (id VARCHAR, names STRUCT("primary" VARCHAR), taxonomy STRUCT("primary" VARCHAR),
            brand STRUCT(names STRUCT("primary" VARCHAR)),
            addresses STRUCT(freeform VARCHAR, locality VARCHAR, region VARCHAR, postcode VARCHAR, country VARCHAR)[],
            websites VARCHAR[], phones VARCHAR[], emails VARCHAR[], confidence DOUBLE,
            bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE))""")
        for pid, conf in (("low", 0.2), ("high", 0.95), ("mid", 0.6)):
            con.execute("INSERT INTO places VALUES (?, {'primary': ?}, {'primary': 'dentist'}, NULL, "
                        "[{'freeform': '1 Main', 'locality': 'Detroit', 'region': 'MI', 'postcode': '', 'country': 'US'}], "
                        "[], [], [], ?, {'xmin': -83.04, 'xmax': -83.04, 'ymin': 42.33, 'ymax': 42.33})",
                        [pid, f"Dental {pid}", conf])
        con.execute(f"COPY places TO '{path}' (FORMAT PARQUET)")
        con.close()
        saved = (settings.overture_places_path, settings.overture_max_rows)
        object.__setattr__(settings, "overture_places_path", path)
        object.__setattr__(settings, "overture_max_rows", 2)
        try:
            provider = OverturePlacesProvider()
            found = provider.search("dental", "United States", bbox=(42.3, -83.1, 42.4, -83.0))
        finally:
            object.__setattr__(settings, "overture_places_path", saved[0])
            object.__setattr__(settings, "overture_max_rows", saved[1])
        self.assertEqual([r["provider_id"] for r in found], ["overture:high", "overture:mid"])
        self.assertTrue(provider.truncated)
        self.assertEqual(provider.row_limit, 2)


# ---------------------------------------------------------------------------
# Part 9: full mocked pipeline
# Discovery -> Normalization -> Dedup -> Email extraction -> Validation ->
# Website classification -> Eligibility -> Business research -> Campaign selection
# ---------------------------------------------------------------------------

RAW = [
    # Bright Smile: three provider records of one business (merged).
    rec("foursquare:bs", "Bright Smile Dental", 42.3300, -83.0400, website="https://brightsmile.test",
        phone="313-555-0100", address="120 Main St, Detroit", city="Detroit", state="Michigan", country="US",
        industry="Dentist"),
    rec("osm:node/bs", "Bright Smile Dental", 42.3301, -83.0401, phone="+1 313 555 0100", state="Michigan"),
    rec("overture:bs", "Bright Smile Dental", 42.3302, -83.0399, website="https://brightsmile.test"),
    # A second Bright Smile branch elsewhere: separate business.
    rec("foursquare:bs2", "Bright Smile Dental", 42.3900, -83.1000, phone="313-555-0200",
        address="9 Oak Ave, Detroit", city="Detroit", state="Michigan", industry="Dentist"),
    # Gmail, confirmed no website (set below as user/research evidence).
    rec("foursquare:lake", "Lake Dental Care", 42.3500, -83.0600, email="lakedentalcare@gmail.com",
        city="Detroit", state="Michigan", industry="Dentist"),
    # Gmail, but no evidence about a website: unknown -> not eligible.
    rec("foursquare:nosite", "Riverside Dental", 42.3550, -83.0650, email="riversidedental@gmail.com",
        city="Detroit", state="Michigan", industry="Dentist"),
    # Phone only.
    rec("foursquare:corner", "Corner Dental", 42.3600, -83.0700, phone="313-555-0300", city="Detroit",
        state="Michigan", industry="Dentist"),
    # Only an automated address on its site.
    rec("foursquare:notify", "Notify Dental", 42.3650, -83.0750, website="https://notify-dental.test",
        city="Detroit", state="Michigan", industry="Dentist"),
    # Valid email, website down.
    rec("foursquare:down", "Down Dental", 42.3700, -83.0800, website="https://down-dental.test",
        email="info@down-dental.test", city="Detroit", state="Michigan", industry="Dentist"),
    # Valid, eligible, then manually discarded by the user.
    OLD,
]

SCRAPED = {
    "https://brightsmile.test": [
        {"email": "hello@pixelagency.test", "sources": ["website"],
         "contexts": [{"url": "https://brightsmile.test/", "footer": True, "before": "Website designed by"}]},
        {"email": "info@brightsmile.test", "sources": ["website"],
         "contexts": [{"url": "https://brightsmile.test/contact", "mailto": True}]},
    ],
    "https://notify-dental.test": [
        {"email": "noreply@notify-dental.test", "sources": ["website"],
         "contexts": [{"url": "https://notify-dental.test/"}]},
    ],
}

RESEARCH = {"url": "", "final_url": "", "reachable": True, "error": "", "site_name": "Site", "title": "Dentist",
            "description": "Family dentistry.", "services": "Cleaning", "headings": ["Cleaning"],
            "text_excerpt": "We care.", "pages": []}


class FullPipelineTests(IsolatedDB):
    def test_only_eligible_leads_reach_campaign_selection(self):
        found = find(RAW)
        by_name = {}
        for row in found["leads"]:
            by_name.setdefault(row["business_name"], []).append(row)
        self.assertEqual(len(by_name["Bright Smile Dental"]), 2)  # 3 records merged into 1, branch kept apart
        self.assertEqual(found["provider_summary"]["duplicates"], 2)
        self.assertEqual(len({row["id"] for row in found["leads"]}), len(found["leads"]))  # no duplicate prospects
        ids = {name: [row["id"] for row in rows] for name, rows in by_name.items()}
        main_bs = next(row for row in by_name["Bright Smile Dental"] if "foursquare:bs" in row["provider_ids"])
        self.assertEqual(set(main_bs["provider_ids"]), {"foursquare:bs", "osm:node/bs", "overture:bs"})
        self.assertEqual(main_bs["country"], "United States")  # normalized
        self.assertEqual(main_bs["website_status"], "available")

        # Evidence of no website for Lake Dental (recorded by the user / research).
        db.update_lead_fields(ids["Lake Dental Care"][0], {"website_status": "unavailable"})
        db.discard_lead(ids["Old Dental"][0], reason="Not a fit")

        def enrich(scraper, url, **kwargs):
            return {"email_candidates": SCRAPED.get(url.rstrip("/"), [])}

        with patch.object(WebsiteScraper, "enrich", enrich), patch.object(pipeline, "GeminiClient", lambda: None):
            result = pipeline.qualify_leads("dental", "Michigan", "Detroit")
        self.assertEqual(result["skipped_sent"], 1)  # the discarded lead is left alone

        rows = {row["id"]: row for row in db.get_all()}
        bright = rows[main_bs["id"]]
        self.assertEqual(bright["email"], "info@brightsmile.test")  # not the agency address
        self.assertEqual(json.loads(bright["email_sources"])[0]["origin"], "Contact page")
        self.assertEqual(bright["lead_status"], "QUALIFIED")
        self.assertEqual(rows[ids["Notify Dental"][0]]["email"], "")  # noreply never selected
        self.assertEqual(rows[ids["Corner Dental"][0]]["lead_status"], "REJECTED")

        expected = {
            main_bs["id"]: "WEBSITE",
            ids["Lake Dental Care"][0]: "EMAIL",
        }
        for lead_id, row in rows.items():
            with self.subTest(business=row["business_name"], id=lead_id):
                self.assertEqual(classify_lead(row)["business_lead_type"], expected.get(lead_id, "DISCARDED"))
                self.assertEqual(row["business_lead_type"], expected.get(lead_id, "DISCARDED"))

        # Campaign selection over every lead: only the two eligible ones get drafts.
        research_calls = []

        def research(scraper, website):
            research_calls.append(website)
            if SITES.get(website.rstrip("/")) != "available":
                return {"url": website, "reachable": False, "error": "timed out"}
            return {**RESEARCH, "url": website, "final_url": website}

        with patch.object(WebsiteScraper, "research", research), \
             patch.object(outreach, "build_content", lambda *a, **k: ("Subject", "Body", "template", None)), \
             patch.object(outreach, "_ai_client", lambda factory: None), \
             patch.object(outreach.accounts, "default_account_id", lambda: None), \
             patch("leads.discovery.check_website", side_effect=AssertionError("no live probe")):
            drafts = outreach.generate_drafts(list(rows), None, None, campaign_name="AUD03", channel="DISCOVERY")
        drafted = sorted(odb.get_draft(d)["lead_id"] for d in drafts["created"])
        self.assertEqual(drafted, sorted(expected))
        # Business research runs for the website lead, and re-checks the
        # inaccessible site (which still fails, so that lead is skipped).
        self.assertEqual(sorted(research_calls), ["https://brightsmile.test", "https://down-dental.test"])
        skipped = {item["lead_id"]: item["reason"] for item in drafts["skipped"]}
        self.assertEqual(set(skipped), set(rows) - set(expected))
        self.assertTrue(all(reason for reason in skipped.values()))
        self.assertIn("inaccessible", skipped[ids["Down Dental"][0]])
        self.assertEqual(db.get_by_ids([ids["Down Dental"][0]])[0]["website_status"], "inaccessible")

    def test_campaign_selection_endpoint_rejects_ineligible_leads(self):
        os.environ.setdefault("AUTH_ENABLED", "false")
        from config.settings import settings
        from fastapi.testclient import TestClient

        from api.main import app

        found = find(RAW)
        ids = [row["id"] for row in found["leads"]]
        old_id = next(row["id"] for row in found["leads"] if row["business_name"] == "Old Dental")
        db.discard_lead(old_id, reason="Not a fit")
        for row in found["leads"]:
            if row["email"] and row["business_name"] in ("Old Dental", "Down Dental"):
                db.update_lead_fields(row["id"], {"email_status": "VALID"})
        saved_auth = settings.auth_enabled
        object.__setattr__(settings, "auth_enabled", False)
        try:
            with TestClient(app) as client, patch("leads.discovery.check_website", fake_check):
                response = client.post("/api/discovery/campaign-selection", json={"lead_ids": ids})
        finally:
            object.__setattr__(settings, "auth_enabled", saved_auth)
        self.assertEqual(response.status_code, 200, response.text)
        accepted = {row["id"] for row in response.json()["leads"]}
        self.assertNotIn(old_id, accepted)  # discarded is never eligible
        for row in response.json()["leads"]:
            self.assertIn(row["business_lead_type"], ("WEBSITE", "EMAIL"))
            self.assertTrue(usable_email(row["email"], status=row.get("email_status")))


if __name__ == "__main__":
    unittest.main()

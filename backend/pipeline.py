"""
ONEXA CRM pipeline.

These functions are the bodies of the three Streamlit buttons in the
original app.py (FIND BUSINESSES, QUALIFY LEADS, SEND 10 QUALITY EMAILS),
moved here so FastAPI can run them. Business rules are unchanged; the
only differences are:

* `st.*` output calls became `log(...)` / `progress(...)` callbacks and a
  structured return value.
* QUALIFY only processes the leads produced by the MOST RECENT FIND
  BUSINESSES run (leads.search_batch = the latest search_runs.id) instead
  of every row in the table. Each search starts its own batch, so the
  pipeline stays Find -> Qualify -> Send -> CRM and already-processed
  businesses are not scraped and re-scored again.
* QUALIFY also skips leads that were already emailed (email_sent = 1). In
  the original, re-qualifying a sent lead re-inserted a duplicate row
  (because upsert_leads() only deletes UNSENT rows) and overwrote its
  SENT status.
* SEND passes the configured SENDER_NAME to generate_email() (the original
  did not, so the prompt said "BuildAxis Team"), and the no-AI template
  fallback fills {{first_name}} (the original left the literal placeholder
  in the email).
* Every generated email (dry run, sent or failed) is written to the new
  email_log table for sending history.
"""

import traceback
import concurrent.futures
import math
import re
from typing import Callable, Optional

from config.settings import settings
from database.db import (
    campaign_exists,
    finish_search_run,
    get_all,
    get_by_ids,
    get_by_search_batch,
    get_sendable,
    latest_search_run,
    log_email,
    start_search_run,
    upsert_leads,
)
from scraper.website_scraper import WebsiteScraper
from leads.cleaner import deduplicate
from leads.scorer import score
from enrichment.email_verifier import validate as validate_email
from ai.gemini_client import GeminiClient
from ai.email_generator import generate_email, recipient_name
from ai.qualifier import qualify
from mailer.smtp_sender import SMTPMailer
from mailer.templates import load_template
from models.lead import normalize
from utils.helpers import campaign_id, now_iso
from proposal_engine import analyze_lead, load_proposals, select_relevant_lines
from ai import recipient_strategy
from config import app_settings
from providers.foursquare_provider import search_foursquare
from providers.business_provider import OSMOverpassProvider
from providers.overture_provider import OverturePlacesProvider


def _noop(*args, **kwargs):
    pass


class PipelineError(RuntimeError):
    """User-facing error (validation / configuration)."""


def _lead_dedupe_key(item):
    return (str(item.get("website") or "").strip().lower().rstrip("/")
            or str(item.get("email") or "").strip().lower()
            or str(item.get("phone") or "").strip()
            or str(item.get("business_name") or "").strip().lower())


def _area_bbox(country, state, county, city, zip_code):
    """Return a conservative Foursquare search center/radius if explicitly configured."""
    raw = settings.search_area_bboxes.get("|".join([country, state, county, city, zip_code]).lower())
    if not raw:
        raw = settings.search_area_bboxes.get("|".join([country, state, county, city]).lower())
    try:
        south, west, north, east = [float(value) for value in raw.split(",")]
        if south >= north or west >= east:
            return None
        lat = (south + north) / 2
        lon = (west + east) / 2
        lat_km = (north - south) * 111.0
        lon_km = (east - west) * 111.0 * max(0.1, math.cos(math.radians(lat)))
        radius = int(min(100000, max(1000, math.hypot(lat_km, lon_km) * 500)))
        return f"{lat:.6f},{lon:.6f}", radius, (south, west, north, east)
    except (AttributeError, TypeError, ValueError):
        return None


def _business_identity(record):
    name = " ".join(str(record.get("business_name") or "").casefold().split())
    address = " ".join(str(record.get("address") or "").casefold().split())
    phone = re.sub(r"\D+", "", str(record.get("phone") or ""))
    website = str(record.get("website") or "").strip().casefold().removeprefix("https://").removeprefix("http://").rstrip("/")
    lat, lon = record.get("search_latitude", record.get("latitude")), record.get("search_longitude", record.get("longitude"))
    if not name and not address and not phone and not website and (lat is None or lon is None):
        return ""
    if lat is not None and lon is not None:
        try:
            location = f"{round(float(lat), 3)}|{round(float(lon), 3)}"
        except (TypeError, ValueError):
            location = ""
    else:
        location = ""
    if name and address and location:
        return "|".join([name, address, location])
    if name and address and phone:
        return "|".join([name, address, phone])
    if name and location and website:
        return "|".join([name, location, website])
    fsq_id = str(record.get("fsq_place_id") or "").strip()
    if fsq_id:
        return f"fsq:{fsq_id}"
    if name and address:
        return "|".join([name, address])
    provider_id = str(record.get("provider_id") or "").strip()
    if provider_id:
        return provider_id
    return "|".join([name, address, phone, website, location])


def _merge_business_records(records):
    """Merge only provider-ID matches and strong physical-location identities."""
    merged = {}
    for source in records:
        identity = _business_identity(source)
        if not identity.strip("|"):
            continue
        existing = merged.get(identity)
        if existing is None:
            result = dict(source)
            result["sources"] = [source.get("source", "")]
            result["source_metadata_by_source"] = {source.get("source", "unknown"): source.get("source_metadata", {})}
            merged[identity] = result
            continue
        for key, value in source.items():
            if key in {"source_metadata", "source", "provider_id", "fsq_place_id"}:
                continue
            if value not in (None, "", [], {}) and existing.get(key) in (None, "", [], {}):
                existing[key] = value
        source_name = source.get("source", "")
        if source_name and source_name not in existing["sources"]:
            existing["sources"].append(source_name)
        existing["source_metadata_by_source"][source_name or "unknown"] = source.get("source_metadata", {})
    return list(merged.values())


# ============================================================
# FIND BUSINESSES
# ============================================================

def find_businesses(keyword, country, state, county, city, zip_code, limit,
                    log: Callable = _noop, quantity_enabled=False, sources=None):

    if not str(keyword or "").strip():
        raise PipelineError("Please enter a business keyword.")
    if not state:
        raise PipelineError("Please select a location region.")
    if not county and country not in {"Canada", "United Arab Emirates", "Pakistan"}:
        raise PipelineError("Please select a County.")

    source_names = {str(name).lower() for name in (sources or ["foursquare"])}
    area = _area_bbox(country, state, county, city, zip_code)
    bbox = area[2] if area else None
    center = area[0] if area else None
    radius = area[1] if area else None
    page_size = 50
    target = max(1, int(limit)) if quantity_enabled else None
    page_count_limit = min(100, math.ceil(target / page_size)) if target is not None else 1
    providers = {}
    provider_errors = {}

    def fetch_foursquare():
        results, offset = [], 0
        for _ in range(page_count_limit):
            wanted = page_size if target is None else min(page_size, target - len(results))
            extra = {"offset": offset} if quantity_enabled else {}
            if center:
                extra.update(ll=center, radius=radius)
            page = search_foursquare(keyword=keyword, country=country, state=state, county=county,
                                     city=city, zip_code=zip_code, limit=wanted, **extra)
            if not page:
                break
            results.extend(page)
            offset += len(page)
            if len(page) < wanted or (target is not None and len(results) >= target):
                break
        return results

    def fetch_osm():
        if not bbox:
            raise RuntimeError("No configured geographic bounding box for this area; OSM search skipped.")
        return OSMOverpassProvider().search(keyword, country, state, county, city, zip_code,
                                            limit=target or 500, bbox=bbox)

    def fetch_overture():
        if not bbox:
            raise RuntimeError("No configured geographic bounding box for this area; Overture search skipped.")
        return OverturePlacesProvider().search(keyword, country, state, county, city, zip_code,
                                               limit=target or 500, bbox=bbox)

    provider_tasks = {}
    if "foursquare" in source_names:
        provider_tasks["Foursquare"] = fetch_foursquare
    if "osm" in source_names or "openstreetmap" in source_names:
        provider_tasks["OpenStreetMap"] = fetch_osm
    if "overture" in source_names:
        provider_tasks["Overture"] = fetch_overture
    providers = {name: [] for name in provider_tasks}
    if provider_tasks:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(2, len(provider_tasks))) as pool:
            futures = {pool.submit(fn): name for name, fn in provider_tasks.items()}
            try:
                for future in concurrent.futures.as_completed(futures, timeout=50):
                    name = futures[future]
                    try:
                        providers[name] = future.result()
                    except Exception as exc:
                        provider_errors[name] = str(exc)
                for future, name in futures.items():
                    if not future.done():
                        future.cancel()
                        provider_errors[name] = "Provider timed out after 50 seconds."
            except concurrent.futures.TimeoutError:
                for future, name in futures.items():
                    if not future.done():
                        future.cancel()
                        provider_errors[name] = "Provider timed out after 50 seconds."

    raw_by_provider = {name: len(results) for name, results in providers.items()}
    for source_name in ("Foursquare", "OpenStreetMap", "Overture"):
        raw_by_provider.setdefault(source_name, 0)
    raw = [record for results in providers.values() for record in results]
    normalized = [normalize(record, record.get("source") or "Foursquare") for record in raw]
    leads = _merge_business_records(normalized) if sources else deduplicate(normalized)
    if target is not None:
        leads = leads[:target]
    dedupe_count = max(0, len(raw) - len(leads))
    for lead in leads:
        lead["search_latitude"] = lead.get("latitude")
        lead["search_longitude"] = lead.get("longitude")
        lead["provider_summary"] = {
            "returned": raw_by_provider,
            "duplicates": dedupe_count,
            "unique": len(leads),
            "regions_searched": 1 if bbox else 0,
            "provider_errors": provider_errors,
            "partial": bool(provider_errors),
        }

    if provider_errors:
        log("Some business sources were unavailable: " + "; ".join(f"{name}: {message}" for name, message in provider_errors.items()))

    # Persist each discovered business as before; existing CRM rows are updated
    # by the established upsert behavior, never excluded from this result.
    search_limit = int(limit or 0)
    run_id = start_search_run(keyword, country, state, county, city, zip_code, search_limit)
    for lead in leads:
        lead["search_batch"] = str(run_id)

    upsert_leads(leads)

    # upsert_leads intentionally drops search-only metadata and does not
    # mutate input rows with IDs. Resolve this search's saved rows by the same
    # dedupe identity so coordinates can be handed through qualification.
    saved_by_key = {_lead_dedupe_key(item): item for item in get_by_search_batch(str(run_id))}

    finish_search_run(run_id, len(raw), len(leads))

    log(f"Found {len(leads)} unique businesses.")

    # Coordinates are ephemeral search-result metadata, not lead-table fields.
    # Keep them on the live job result for the map without changing storage.
    native_coordinates = {}
    coordinate_diagnostics = {}
    for item in normalized:
        key = _lead_dedupe_key(item)
        if key and key not in native_coordinates:
            native_coordinates[key] = (item.get("search_latitude"), item.get("search_longitude"))
            coordinate_diagnostics[key] = item.get("coordinate_diagnostic", "missing")
    for lead in leads:
        key = _lead_dedupe_key(lead)
        source_latitude, source_longitude = native_coordinates.get(key, (None, None))
        saved = saved_by_key.get(_lead_dedupe_key(lead))
        if source_latitude is not None and source_longitude is not None:
            lead["search_latitude"] = source_latitude
            lead["search_longitude"] = source_longitude
        lead["coordinate_diagnostic"] = coordinate_diagnostics.get(key, "missing")
        if saved is not None:
            saved["coordinate_diagnostic"] = lead["coordinate_diagnostic"]

    if leads:
        located = sum(
            1 for lead in leads
            if lead.get("search_latitude") is not None and lead.get("search_longitude") is not None
        )
        log(f"Map coordinates: {located}/{len(leads)} businesses have valid Foursquare geocodes.")
        diagnostics = {}
        for lead in leads:
            state = lead.get("coordinate_diagnostic", "missing")
            diagnostics[state] = diagnostics.get(state, 0) + 1
        missing = diagnostics.get("missing", 0)
        invalid = diagnostics.get("invalid", 0)
        if missing or invalid:
            log(f"Foursquare coordinate details: {missing} missing, {invalid} invalid; no address-based coordinates were inferred.")

    return {
        "raw_count": len(raw),
        "unique_count": len(leads),
        "leads": leads,
        "batch": str(run_id),
        "batch_size": len(leads),
        "provider_summary": {
            "returned": raw_by_provider,
            "duplicates": dedupe_count,
            "unique": len(leads),
            "regions_searched": 1 if bbox else 0,
            "provider_errors": provider_errors,
            "partial": bool(provider_errors),
        },
    }


# ============================================================
# QUALIFY LEADS
# ============================================================

def qualify_leads(keyword, state, city,
                  progress: Callable = _noop, log: Callable = _noop,
                  stage: Callable = _noop,
                  search_coordinates: Optional[dict[int, tuple[float, float]]] = None):
    """
    Enrich, analyze proposals, score and AI-qualify the leads of the MOST
    RECENT search only.

    Roadmap: Find businesses -> qualify those businesses -> approve/send ->
    CRM. Everything already in the database from earlier searches (and
    anything already sent) is left alone, so a run costs the handful of
    websites from the last search instead of the whole table.

    `keyword`, `state` and `city` are the current search inputs, exactly as
    the Streamlit sidebar values were used by score() and qualify().
    """

    keyword = keyword or ""

    run = latest_search_run()
    if not run:
        raise PipelineError(
            "No recent search found. Run FIND BUSINESSES first — "
            "Qualify only processes the businesses from your latest search."
        )

    batch = str(run["id"])
    batch_leads = get_by_search_batch(batch)

    log(
        f"Qualifying search #{run['id']}: {run['keyword']} in "
        f"{run['city'] or run['county']}, {run['state']} ({len(batch_leads)} businesses)."
    )

    # Fix: never re-process already-sent leads (see module docstring).
    # Manually discarded leads are left alone too: a discard is a decision
    # about the business, so a later search must not silently revive it.
    leads = [
        l for l in batch_leads
        if int(l.get("email_sent") or 0) != 1
        and str(l.get("lead_status") or "").upper() != "DISCARDED"
    ]
    skipped_sent = len(batch_leads) - len(leads)

    if skipped_sent:
        log(f"Skipping {skipped_sent} lead(s) that were already emailed or discarded.")

    scraper = WebsiteScraper()

    try:
        proposals = load_proposals()
    except Exception as e:  # noqa: BLE001 - qualification still works without proposals
        log(f"Could not load proposals: {e}")
        proposals = []
    default_type = app_settings.get_all()["default_recipient_type"]

    ai = GeminiClient() if settings.gemini_api_key else None

    if ai is None:
        log("GEMINI_API_KEY not configured: AI qualification will be skipped.")

    total = len(leads)

    for i, lead in enumerate(leads, start=1):

        progress(i - 1, total, f"Processing {lead.get('business_name', '')}")

        # ------------------------------------------------
        # WEBSITE ENRICHMENT
        # ------------------------------------------------

        stage("Collecting contact information...")

        if lead.get("website"):
            try:
                previous_email = str(lead.get("email") or "").strip().lower()
                enriched = scraper.enrich(lead["website"])
                lead.update({k: v for k, v in enriched.items() if v})
                email_candidates = list(enriched.get("emails") or [])
                if enriched.get("email"):
                    email_candidates.insert(0, enriched["email"])
                existing_email = str(lead.get("email") or "").strip()
                if existing_email:
                    email_candidates.insert(0, existing_email)
                seen_emails = set()
                email_candidates = [email for email in email_candidates
                                    if email and not (email.strip().lower() in seen_emails
                                                      or seen_emails.add(email.strip().lower()))]
                valid_candidates = [email for email in email_candidates if validate_email(email) == "VALID"]
                if valid_candidates:
                    lead["email"] = valid_candidates[0]
                new_email = str(lead.get("email") or "").strip().lower()
                if new_email != previous_email:
                    lead["email_status"] = "UNKNOWN"
            except Exception as e:
                lead["last_error"] = str(e)

        # Preserve proposal context for existing email-draft workflows using
        # provider/company fields only. This metadata never affects status.
        try:
            proposal_analysis = analyze_lead(
                company_name=lead.get("business_name", ""),
                category=lead.get("industry", ""),
                description=lead.get("description", ""),
                website="",
                website_text="",
            )
            lead["proposal_lead_quality"] = proposal_analysis.get("lead_quality", "")
            lead["proposal_lead_quality_score"] = proposal_analysis.get("lead_quality_score", 0)
            lead["proposal_lead_quality_reasons"] = proposal_analysis.get("lead_quality_reasons", [])
            lead["recommended_proposal"] = proposal_analysis.get("recommended_proposal", "")
            lead["recommended_proposal_id"] = proposal_analysis.get("recommended_proposal_id", "")
            lead["proposal_relevance_score"] = proposal_analysis.get("proposal_relevance_score", 0)
            lead["relevant_proposal_lines"] = proposal_analysis.get("relevant_proposal_lines", [])
            lead["competitor_signals"] = proposal_analysis.get("competitor_signals", [])
            lead["proposal_matches"] = proposal_analysis.get("all_proposal_matches", [])
        except Exception as e:
            lead["proposal_analysis_error"] = str(e)

        # ------------------------------------------------
        # TWO-RULE LEAD QUALIFICATION
        # ------------------------------------------------

        stage("Verifying email addresses...")
        lead["lead_score"], lead["lead_status"] = score(lead, keyword, state, city)

        # Stamp when this lead became qualified, so the Recent Qualified
        # Leads list can order by "most recently qualified first" instead of
        # by an unrelated later edit.
        if lead["lead_status"] == "QUALIFIED":
            lead["qualified_at"] = now_iso()

        # AI fit/proposal analysis is descriptive metadata, not an additional
        # qualification gate. Do not spend tokens merely to decide lead status.
        stage("Qualifying leads...")
        ai_result = None
        _assign_proposal_fit_recipient(lead, ai_result, proposals, default_type)

    progress(total, total, "Saving results")

    # ----------------------------------------------------
    # SAVE ALL UPDATED LEADS
    # ----------------------------------------------------

    upsert_leads(leads)

    log("Qualification complete.")

    counts = {}
    for l in leads:
        counts[l["lead_status"]] = counts.get(l["lead_status"], 0) + 1

    # Optional ephemeral coordinate handoff used by Find & Qualify. The
    # standalone qualify endpoint deliberately has no such handoff.
    for lead in leads:
        coords = search_coordinates.get(int(lead["id"])) if search_coordinates and lead.get("id") is not None else None
        if coords:
            lead["search_latitude"], lead["search_longitude"] = coords

    return {
        "processed": total,
        "skipped_sent": skipped_sent,
        "ai_enabled": ai is not None,
        "status_counts": counts,
        "leads": leads,
        "batch": batch,
        "batch_total": len(batch_leads),
        "batch_run": run,
    }


def find_and_qualify(keyword, country, state, county, city, zip_code, limit,
                     progress: Callable = _noop, log: Callable = _noop):
    """
    One-click pipeline: FIND BUSINESSES, then QUALIFY exactly that batch.

    This is the same two steps the UI used to run as separate pages, in the
    same order and with the same functions, so scoring, verification and AI
    qualification behave identically. The only addition is the coarse stage
    reporting the single-page UI shows while the job runs.
    """

    progress(0, 5, "Searching for businesses...")
    found = find_businesses(
        keyword, country, state, county, city, zip_code, limit, log=log,
    )

    if not found["unique_count"]:
        progress(5, 5, "Preparing results...")
        return {
            "search": found,
            "summary": {
                "businesses_found": 0,
                "qualified": 0,
                "unqualified": 0,
                "needs_review": 0,
                "valid_emails": 0,
                "no_email": 0,
                "sendable": 0,
            },
            "leads": [],
            "batch": found["batch"],
            "status_counts": {},
            "ai_enabled": False,
            "processed": 0,
            "skipped_sent": 0,
        }

    # The stage callback fires at the real sub-step boundaries inside the
    # per-lead loop, so the message always describes work that is happening.
    # Stages only ever move forward: every lead repeats the same three
    # sub-steps, and letting the bar jump back would look like a restart.
    current = {"idx": 0, "stage": "Collecting contact information..."}
    stage_index = {
        "Collecting contact information...": 1,
        "Verifying email addresses...": 2,
        "Qualifying leads...": 3,
    }

    def stage(msg):
        current["stage"] = msg
        idx = stage_index.get(msg, 1)
        if idx <= current["idx"]:
            return
        current["idx"] = idx
        progress(idx, 5, msg)

    def q_progress(i, n, msg=""):
        # Keep the real stage label, append the real per-lead counter.
        progress(max(current["idx"], 1), 5, f"{current['stage']} ({i}/{n})")

    coordinates_by_id = {
        int(item["id"]): (item["search_latitude"], item["search_longitude"])
        for item in found["leads"]
        if item.get("id") is not None
        and item.get("search_latitude") is not None
        and item.get("search_longitude") is not None
    }
    result = qualify_leads(
        keyword, state, city, progress=q_progress, log=log, stage=stage,
        search_coordinates=coordinates_by_id,
    )

    progress(4, 5, "Preparing results...")

    leads = result["leads"]
    preserved = sum(1 for lead in leads if lead.get("search_latitude") is not None and lead.get("search_longitude") is not None)
    if found["unique_count"]:
        log(f"Map coordinate handoff: {preserved}/{len(leads)} coordinates present in final Find & Qualify response.")
    summary = {
        "businesses_found": found["unique_count"],
        "qualified": sum(1 for l in leads if l.get("lead_status") == "QUALIFIED"),
        "unqualified": sum(1 for l in leads if l.get("lead_status") == "REJECTED"),
        "needs_review": sum(1 for l in leads if l.get("lead_status") == "REVIEW"),
        "valid_emails": sum(
            1 for l in leads
            if str(l.get("email_status") or "").upper() in ("VALID", "VERIFIED")
        ),
        "no_email": sum(1 for l in leads if not str(l.get("email") or "").strip()),
        # Exactly the leads the Campaigns page will list: qualified, with a
        # valid email, and not already emailed (database.get_sendable rules).
        "sendable": sum(
            1 for l in leads
            if l.get("lead_status") == "QUALIFIED"
            and str(l.get("email_status") or "").upper() in ("VALID", "VERIFIED")
            and str(l.get("email") or "").strip()
            and int(l.get("email_sent") or 0) == 0
        ),
    }

    progress(5, 5, "Preparing results...")

    return {
        "search": found,
        "summary": summary,
        "leads": leads,
        "batch": result["batch"],
        "status_counts": result["status_counts"],
        "ai_enabled": result["ai_enabled"],
        "processed": result["processed"],
        "skipped_sent": result["skipped_sent"],
    }


def _assign_proposal_fit_recipient(lead, ai_result, proposals, default_type):
    """
    Save the chosen proposal, prospect fit and recipient type on the lead.

    Proposal: the AI's pick when it is a real catalogue id, otherwise the
    keyword engine's best match. Fit: the AI's judgement, otherwise
    "competitor" when the engine saw competitor signals, else "uncertain".
    """
    ai_result = ai_result if isinstance(ai_result, dict) else {}
    by_id = {str(p.get("id")): p for p in proposals}

    pid = str(ai_result.get("proposal_id") or "").strip()
    if pid not in by_id:
        pid = str(lead.get("recommended_proposal_id") or "").strip()
    proposal = by_id.get(pid)
    if proposal:
        lead["proposal_id"] = pid
        lead["proposal_category"] = proposal.get("category", "")
        if pid == str(lead.get("recommended_proposal_id") or "") and lead.get("relevant_proposal_lines"):
            lines = lead["relevant_proposal_lines"]
        else:
            text = " ".join(str(lead.get(k) or "") for k in ("business_name", "industry", "services"))
            lines = select_relevant_lines({"proposal": proposal}, text, max_lines=3)
        lead["proposal_lines"] = lines
    else:
        lead["proposal_id"] = ""
        lead["proposal_category"] = ""
        lead["proposal_lines"] = []

    fit = ai_result.get("prospect_fit")
    if fit in ("customer", "partner", "competitor", "uncertain"):
        lead["prospect_fit"] = fit
        lead["fit_reason"] = str(ai_result.get("fit_reason") or "")
    elif lead.get("competitor_signals"):
        lead["prospect_fit"] = "competitor"
        lead["fit_reason"] = "Website mentions services similar to ours: " + ", ".join(
            str(x) for x in lead["competitor_signals"][:5])
    else:
        lead["prospect_fit"] = "uncertain"
        lead["fit_reason"] = "Not enough evidence (no AI analysis)." if not ai_result else ""

    rtype, source, evidence = recipient_strategy.decide(lead, ai_result, default_type)
    lead["recipient_type"] = rtype
    lead["recipient_type_source"] = source
    lead["recipient_type_evidence"] = evidence


# ============================================================
# SEND EMAILS
# ============================================================

def _debug_rows(all_leads):
    return [
        {
            "Business": l.get("business_name", ""),
            "Email": l.get("email", ""),
            "Email Status": l.get("email_status", ""),
            "Lead Status": l.get("lead_status", ""),
            "Lead Score": l.get("lead_score", 0),
            "Email Sent": l.get("email_sent", 0),
        }
        for l in all_leads
    ]


def _template_email(template, lead):
    business_name = lead.get("business_name", "")
    first_name = recipient_name(lead)

    subject = template["subject"].replace("{{business_name}}", business_name)

    body = (
        template["body"]
        .replace("{{business_name}}", business_name)
        .replace("{{city}}", lead.get("city", ""))
        .replace("{{sender_name}}", settings.sender_name)
        .replace("{{first_name}}", first_name)
    )
    return subject, body


def send_campaign(dry: bool, max_send: int,
                  progress: Callable = _noop, log: Callable = _noop,
                  mailer_factory: Optional[Callable] = None,
                  ai_factory: Optional[Callable] = None,
                  lead_ids: Optional[list] = None):
    """
    Body of "SEND 10 QUALITY EMAILS".

    Rules preserved from the original:
    * leads = get_sendable()[:max_send]
    * no leads            -> warning, nothing sent
    * fewer than max_send -> warning "Only N leads are currently available.", nothing sent
    * dry run             -> email is generated, NOT sent, lead NOT marked sent
    * real send           -> lead updated: email_sent=1, lead_status=SENT,
                             email_status=SENT, sent_at, campaign_id
    * SMTP init failure aborts the whole run

    lead_ids (added): send exactly these leads, chosen in the UI. Each must
    still pass get_sendable() rules; ids that no longer do are skipped.
    """

    max_send = max(1, min(int(max_send), 100))

    all_leads = get_all()
    if lead_ids is not None:
        wanted = {int(i) for i in lead_ids}
        sendable = get_sendable(limit=None)
        leads = [l for l in sendable if l.get("id") in wanted][:100]
        max_send = max(1, len(leads))
    else:
        sendable = get_sendable()
        leads = sendable[:max_send]

    out = {
        "dry_run": bool(dry),
        "max_send": max_send,
        "total_leads": len(all_leads),
        "sendable_count": len(sendable),
        "debug": _debug_rows(all_leads),
        "campaign_id": None,
        "outcome": None,
        "message": "",
        "results": [],
        "summary": {"sent": 0, "dry_run": 0, "failed": 0},
    }

    if not leads:
        out["outcome"] = "no_leads"
        out["message"] = "No eligible leads are currently available."
        log(out["message"])
        return out

    if len(leads) < max_send:
        out["outcome"] = "insufficient"
        out["message"] = (
            f"Only {len(leads)} leads are currently available. "
            f"Nothing was sent. Lower 'Max emails/run' to {len(leads)} to send them."
        )
        log(out["message"])
        return out

    # Original format CAMPAIGN-YYYYmmdd-HHMMSS; suffixed if two runs start
    # within the same second so their history doesn't merge.
    cid = base_cid = campaign_id()
    n = 2
    while campaign_exists(cid):
        cid = f"{base_cid}-{n}"
        n += 1
    out["campaign_id"] = cid
    log(f"Starting campaign: {cid}")

    template = load_template()

    ai = None
    if settings.gemini_api_key:
        ai = (ai_factory or GeminiClient)()

    mailer = None
    if not dry:
        # Original behaviour: SMTP init failure stops the run (st.stop()).
        mailer = (mailer_factory or SMTPMailer)()
        log("SMTP mailer initialized.")

    results = []

    for index, lead in enumerate(leads, start=1):

        business_name = lead.get("business_name", "")
        email = lead.get("email", "")
        subject, body = "", ""

        progress(index - 1, len(leads), f"Processing {index}/{len(leads)}: {business_name} → {email}")
        log(f"Processing {index}/{len(leads)}: {business_name} → {email}")

        try:
            if not email:
                raise RuntimeError("Lead has no email address.")

            # Duplicate-send guard: re-read the row right before sending.
            current = get_by_ids([lead["id"]]) if lead.get("id") else []
            if current and int(current[0].get("email_sent") or 0) == 1:
                raise RuntimeError("Lead was already emailed (email_sent = 1).")

            if ai:
                log("Generating AI email...")
                subject, body = generate_email(
                    ai, lead, template, sender_name=settings.sender_name
                )
            else:
                log("Using template email...")
                subject, body = _template_email(template, lead)

            if not subject:
                raise RuntimeError("Generated email subject is empty.")
            if not body:
                raise RuntimeError("Generated email body is empty.")

            if dry:
                status = "DRY RUN"
                log(f"DRY RUN — not sending to {email}")
            else:
                log(f"Sending email to {email}...")
                mailer.send(email, subject, body, sender_name=settings.sender_name)

                lead.update(
                    email_sent=1,
                    lead_status="SENT",
                    email_status="SENT",
                    sent_at=now_iso(),
                    campaign_id=cid,
                )
                upsert_leads([lead])

                status = "SENT"
                log(f"Email sent successfully to {email}")

            results.append({
                "lead_id": lead.get("id"),
                "business": business_name,
                "email": email,
                "subject": subject,
                "body": body,
                "status": status,
            })
            log_email(cid, lead.get("id"), business_name, email, subject, body,
                      status, "", dry)

        except Exception as e:
            log(f"FAILED: {business_name}\n{traceback.format_exc()}")
            results.append({
                "lead_id": lead.get("id"),
                "business": business_name,
                "email": email,
                "subject": "",
                "body": "",
                "status": f"FAILED: {e}",
            })
            log_email(cid, lead.get("id"), business_name, email, subject, body,
                      f"FAILED: {e}", traceback.format_exc(), dry)

    progress(len(leads), len(leads), "Done")

    out["results"] = results
    out["outcome"] = "completed"
    out["summary"] = {
        "sent": sum(1 for r in results if r["status"] == "SENT"),
        "dry_run": sum(1 for r in results if r["status"] == "DRY RUN"),
        "failed": sum(1 for r in results if r["status"].startswith("FAILED")),
    }
    out["message"] = f"Campaign {cid} finished."
    return out

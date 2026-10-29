"""
The two manual email workflows. They are separate on purpose:

Website-Based Smart Outreach
    URL -> read the public website -> AI relevance decision with verified
    evidence -> (only if relevant, or if a team member overrides) a
    context-based email draft.

Manual Email Generator
    email address (+ optional details) -> a GENERAL introduction to US
    Archit. No website, no qualification, nothing assumed about the
    recipient.

Both reuse the existing data instead of parallel systems:
* the company / address is one row in `leads` (found again by website
  domain or email address, never duplicated), so the do-not-email list,
  contact history and "already emailed" checks keep working;
* the email is a normal row in `email_drafts` (edit, regenerate, preview,
  send exactly like campaign emails), in the standing campaign of its
  workflow (WEBSITE-OUTREACH or MANUAL-EMAILS).

The AI qualification (decision) is stored on the lead (ai_analysis) and is
independent of the email status (draft status). A manual override is
stored next to the AI's decision, never instead of it.
"""

import json
import uuid

import outreach
from ai import service_knowledge, website_relevance
from ai.email_generator import MANUAL_PURPOSES, TONES
from ai.recipient_strategy import suggest_from_evidence
from database import outreach_db as odb
from database.db import (
    find_lead_by_email,
    find_lead_by_website,
    get_by_ids,
    get_website_analyzed,
    insert_lead,
    site_key,
    update_lead_fields,
)
from enrichment.email_verifier import validate
from mailer import accounts
from outreach import OutreachError
from scraper import website_analyzer
from utils.helpers import now_iso

# Qualification status saved on the lead for each decision. An unreachable
# or thin website ("insufficient") never changes an existing lead's status.
LEAD_STATUS = {"relevant": "QUALIFIED", "not_relevant": "REJECTED", "insufficient_information": "REVIEW"}


def _lead(lead_id):
    rows = get_by_ids([int(lead_id)])
    if not rows:
        raise LookupError("Lead not found.")
    return rows[0]


def _analysis(lead):
    a = lead.get("ai_analysis")
    if isinstance(a, str):
        try:
            a = json.loads(a or "{}")
        except ValueError:
            a = {}
    if not isinstance(a, dict) or a.get("workflow") != "website":
        raise OutreachError("This company has not been analysed with Website-Based Smart Outreach.")
    return a


def _check_tone(tone):
    if tone and tone not in TONES:
        raise OutreachError(f"Tone must be one of: {', '.join(TONES)}.")
    return tone or ""


def _check_email(email):
    e = str(email or "").strip().lower()
    if validate(e) != "VALID":
        raise OutreachError("Enter a valid recipient email address (name@company.com).")
    domain = e.split("@", 1)[1]
    if domain in outreach.PLACEHOLDER_DOMAINS:
        raise OutreachError(f"{e} looks like a placeholder address, not a real recipient.")
    sup = odb.is_suppressed(e)
    if sup:
        raise OutreachError(f"{e} is on the do-not-email list ({sup['value']}).")
    return e


def _check_service(service_id, required=False):
    sid = str(service_id or "").strip()
    if not sid:
        if required:
            raise OutreachError("Choose the US Archit service to offer.")
        return "", ""
    s = service_knowledge.get(sid)
    if not s:
        raise OutreachError("Unknown service.")
    return sid, s["category"]


def _account(sender_account_id):
    if sender_account_id:
        accounts.get_account(int(sender_account_id), with_events=False)  # raises if unknown
        return int(sender_account_id)
    return accounts.default_account_id()


def _open_draft(lead_id):
    d = odb.active_draft_for_lead(lead_id)
    return {"id": d["id"], "status": d["status"]} if d else None


# ============================================================
# WEBSITE-BASED SMART OUTREACH
# ============================================================

def analyze_website(url, notes="", ai_factory=None, session=None):
    """Fetch, assess and save. Returns {"lead", "analysis", "open_draft"}."""
    try:
        site = website_analyzer.fetch_site(url, session=session)
    except website_analyzer.UrlError as e:
        raise OutreachError(str(e))
    analysis = website_relevance.assess(outreach._ai_client(ai_factory), site, notes)
    lead = _save_analysis(site, analysis)
    return {"lead": lead, "analysis": analysis, "open_draft": _open_draft(lead["id"])}


def analyze_websites(urls, ai_factory=None, session_factory=None):
    """Analyze many submitted URLs independently; one bad site never aborts the batch."""
    results, seen = [], set()
    for raw in urls:
        raw = str(raw or "").strip()
        try:
            normalized = website_analyzer.normalize_url(raw)
        except website_analyzer.UrlError:
            normalized = str(raw or "").strip()
        key = site_key(normalized) or normalized.strip().lower()
        try:
            if key in seen:
                results.append({"url": normalized, "status": "duplicate", "error": "Duplicate website URL in this batch."})
                continue
            seen.add(key)
            session = session_factory() if session_factory else None
            try:
                site = website_analyzer.fetch_site(normalized, session=session)
            finally:
                if session is not None:
                    session.close()
            analysis = website_relevance.assess(outreach._ai_client(ai_factory), site)
            lead = _save_analysis(site, analysis)
            result = {"lead": lead, "analysis": analysis, "open_draft": _open_draft(lead["id"])}
            results.append({"url": normalized, "status": "ok", **result})
        except website_analyzer.UrlError as exc:
            results.append({"url": raw, "status": "error", "error": str(exc)})
        except Exception as exc:  # independent websites should fail independently
            results.append({"url": raw, "status": "error", "error": str(exc)[:300] or type(exc).__name__})
    return {"results": results, "total": len(results),
            "relevant": sum(1 for r in results if r.get("status") == "ok" and website_relevance.effective_decision(r["analysis"]) == "relevant")}


def process_website_batch(urls, *, source="manual", source_lead_ids=None, original_sources=None, source_campaign_ids=None, source_statuses=None, progress=None, batch_id=None):
    """Process websites independently; directory imports also get real relevance assessment."""
    from scraper.website_analyzer import fetch_sites
    import threading

    def progress_state(done, row):
        if progress:
            current = sum(item is not None for item in results)
            if isinstance(row, dict):
                progress(current, len(normalized_urls),
                         f"{current}/{len(normalized_urls)} processed · {sum(bool(x and x.get('status') == 'QUALIFIED') for x in results)} qualified · {sum(bool(x and x.get('status') == 'REVIEW') for x in results)} need review · {sum(bool(x and x.get('status') in ('NO_EMAIL', 'FAILED')) for x in results)} no email/failed")

    normalized_urls = []
    source_ids = []
    original_values = []
    seen = set()
    incoming_ids = list(source_lead_ids or [])
    incoming_sources = list(original_sources or [])
    incoming_campaigns = list(source_campaign_ids or [])
    incoming_statuses = list(source_statuses or [])
    source_campaigns = []
    saved_statuses = []
    for input_index, raw in enumerate(urls):
        try:
            normalized = website_analyzer.normalize_url(raw)
        except website_analyzer.UrlError:
            normalized = str(raw or "").strip()
        key = site_key(normalized) or normalized.strip().lower()
        if key not in seen:
            seen.add(key)
            normalized_urls.append(normalized)
            source_ids.append(incoming_ids[input_index] if input_index < len(incoming_ids) else None)
            original_values.append(incoming_sources[input_index] if input_index < len(incoming_sources) else str(raw or ""))
            source_campaigns.append(incoming_campaigns[input_index] if input_index < len(incoming_campaigns) else "")
            saved_statuses.append(incoming_statuses[input_index] if input_index < len(incoming_statuses) else "")
    batch_id = batch_id or uuid.uuid4().hex[:16]
    odb.create_website_batch(batch_id, normalized_urls, source, source_ids, original_values, source_campaigns, saved_statuses)
    results = [None] * len(normalized_urls)
    position_lookup = {}
    valid_urls = []
    result_lock = threading.Lock()
    processed = 0

    def on_site_complete(current, total, site):
        nonlocal processed
        index = position_lookup.get(site.get("url"))
        if index is None:
            return
        if not site.get("reachable"):
            row = {"url": normalized_urls[index], "status": "FAILED", "error": site.get("error") or "The website could not be opened."}
            odb.update_website_batch_item(batch_id, index, status="FAILED", error=row["error"])
            if source_ids[index] is not None:
                try:
                    lead = _lead(source_ids[index])
                    analysis = {"workflow": "website", "analyzed_at": now_iso(), "decision": "insufficient_information",
                                "decision_source": "rule", "confidence": "low", "explanation": row["error"],
                                "company_name": lead.get("business_name") or site_key(row["url"]), "business_type": "",
                                "services_offered": [], "target_customers": "", "project_types": [], "evidence": [],
                                "recommended_service_id": None, "recommended_service": "", "secondary_service_id": None,
                                "service_fit_reason": "", "prospect_fit": "uncertain", "missing_information": "",
                                "checks": [], "user_notes": "", "site": {"url": row["url"], "final_url": row["url"],
                                "reachable": False, "fetch_error": row["error"], "pages": [], "failed_pages": [],
                                "text_chars": 0, "contacts": {"emails": [], "phones": []}}}
                    update_lead_fields(lead["id"], {"ai_analysis": analysis, "fit_reason": row["error"][:500]})
                    row["lead"] = _lead(lead["id"])
                    row["analysis"] = analysis
                except Exception:
                    pass
        else:
            emails = website_analyzer.clean_emails(site.get("emails") or [])
            site["emails"] = list(dict.fromkeys(emails))
            if source == "directory-leads":
                # Directory Website Extractor must run the same real relevance
                # analyzer as the individual Website Outreach workflow.
                try:
                    analysis = website_relevance.assess(outreach._ai_client(), site)
                except Exception as exc:
                    # An analyzer failure is uncertainty, not a negative fit;
                    # keep the row visible for review instead of failing batch.
                    analysis = website_relevance._empty(
                        site, "insufficient_information",
                        f"Relevance analysis failed; manual review is needed. {str(exc)[:250]}",
                        source="ai_unavailable",
                    )
            else:
                # Keep the legacy import/queue email-discovery behavior for
                # non-directory sources; only directory handoffs request AI relevance.
                analysis = {
                    "workflow": "website",
                    "analyzed_at": now_iso(),
                    "decision": "relevant" if site.get("emails") else "not_relevant",
                    "decision_source": "rule",
                    "confidence": "high" if site.get("emails") else "low",
                    "explanation": "A usable email address was found on the website." if site.get("emails") else "The website was checked successfully, but no usable email address was found.",
                    "company_name": site.get("site_name") or site_key(site.get("final_url") or site.get("url")),
                    "business_type": "", "services_offered": [], "target_customers": "", "project_types": [],
                    "evidence": [], "recommended_service_id": None, "recommended_service": "",
                    "secondary_service_id": None, "service_fit_reason": "", "prospect_fit": "uncertain",
                    "missing_information": "", "checks": [], "user_notes": "",
                    "site": {"url": site.get("url"), "final_url": site.get("final_url"),
                             "reachable": True, "fetch_error": "",
                             "pages": [{"url": p.get("url"), "title": p.get("title", "")} for p in site.get("pages", [])],
                             "failed_pages": site.get("failed_pages", []), "text_chars": site.get("text_chars", 0),
                             "contacts": {"emails": site.get("emails", []), "phones": site.get("phones", [])}},
                }
            lead = _save_analysis(site, analysis)
            decision = website_relevance.effective_decision(analysis)
            status = (
                {"relevant": "QUALIFIED", "not_relevant": "REJECTED", "insufficient_information": "REVIEW"}[decision]
                if source == "directory-leads"
                else ("QUALIFIED" if lead.get("email") else "NO_EMAIL")
            )
            row = {"url": normalized_urls[index], "status": status, "lead": lead, "analysis": analysis,
                   "open_draft": _open_draft(lead["id"])}
            odb.update_website_batch_item(batch_id, index, status=status, lead_id=lead["id"], email=lead.get("email", ""))
        with result_lock:
            results[index] = row
            processed += 1
            progress_state(processed, row)

    for index, raw in enumerate(normalized_urls):
        try:
            valid_urls.append((index, website_analyzer.normalize_url(raw)))
        except website_analyzer.UrlError as exc:
            row = {"url": raw, "status": "FAILED", "error": str(exc)}
            with result_lock:
                results[index] = row
                odb.update_website_batch_item(batch_id, index, status="FAILED", error=row["error"])
                processed += 1
                progress_state(processed, row)

    for index, url in valid_urls:
        position_lookup[url] = index
    def site_progress(_current, _total, site):
        on_site_complete(_current, _total, site)
    sites = website_analyzer.fetch_sites([url for _, url in valid_urls], progress=site_progress)
    # Defensive completion: guarantees a persisted terminal state if a fetch worker failed before callback.
    for i, row in enumerate(results):
        if row is None:
            site_position = next((j for j, (original_index, _url) in enumerate(valid_urls) if original_index == i), None)
            site = (sites[site_position] if site_position is not None and site_position < len(sites) else None) or {"error": "Website processing failed."}
            row = {"url": normalized_urls[i], "status": "FAILED", "error": site.get("error", "Website processing failed.")}
            results[i] = row
            odb.update_website_batch_item(batch_id, i, status="FAILED", error=row["error"])
    return {"batch_id": batch_id, "results": results, "total": len(results),
            "processed": sum(r is not None for r in results),
            "qualified": sum(bool(r and r.get("status") == "QUALIFIED") for r in results),
            "no_email": sum(bool(r and r.get("status") == "NO_EMAIL") for r in results),
            "rejected": sum(bool(r and r.get("status") == "REJECTED") for r in results),
            "review": sum(bool(r and r.get("status") == "REVIEW") for r in results),
            "failed": sum(bool(r and r.get("status") == "FAILED") for r in results)}


def _save_analysis(site, a):
    decision = a["decision"]
    lead = find_lead_by_website(site.get("final_url")) or find_lead_by_website(site.get("url"))
    email = (site.get("emails") or [""])[0]
    fields = {
        "ai_analysis": a,
        "prospect_fit": a.get("prospect_fit") or "uncertain",
        "fit_reason": a.get("explanation", "")[:500],
        "source": "Website Outreach",
    }
    if decision == "relevant" and a.get("recommended_service_id"):
        fields.update(proposal_id=a["recommended_service_id"], proposal_category=a.get("recommended_service", ""),
                      proposal_lines=[])

    if lead is None:
        new_id = insert_lead({
            **fields,
            "business_name": a.get("company_name") or site_key(site.get("final_url") or site.get("url")),
            "website": site.get("final_url") or site.get("url"),
            "industry": a.get("business_type", ""),
            "services": ", ".join(a.get("services_offered", []))[:1000],
            "email": email,
            "email_status": validate(email),
            "phone": (site.get("phones") or [""])[0],
            "source": "Website Outreach",
            "lead_status": LEAD_STATUS[decision],
            "lead_score": 0,
            "email_sent": 0,
        })
        return _lead(new_id)

    if decision in ("relevant", "not_relevant") and int(lead.get("email_sent") or 0) != 1:
        fields["lead_status"] = LEAD_STATUS[decision]
    # Fill only what the lead doesn't have yet; never overwrite known data.
    for key, value in (("business_name", a.get("company_name")), ("industry", a.get("business_type")),
                       ("services", ", ".join(a.get("services_offered", []))[:1000]),
                       ("phone", (site.get("phones") or [""])[0])):
        if value and not str(lead.get(key) or "").strip():
            fields[key] = value
    if email and not str(lead.get("email") or "").strip():
        fields.update(email=email, email_status=validate(email))
    update_lead_fields(lead["id"], fields)
    return _lead(lead["id"])


def get_website_lead(lead_id):
    lead = _lead(lead_id)
    return {"lead": lead, "analysis": _analysis(lead), "open_draft": _open_draft(lead["id"])}


def override_decision(lead_id, decision, note=""):
    """
    Record a team member's decision next to the AI's. decision=None removes
    the override and the AI's decision applies again.
    """
    lead = _lead(lead_id)
    a = _analysis(lead)
    if decision in (None, ""):
        a.pop("override", None)
    else:
        if decision not in ("relevant", "not_relevant"):
            raise OutreachError("Override must be 'relevant' or 'not_relevant'.")
        note = str(note or "").strip()
        if len(note) < 3:
            raise OutreachError("Add a short reason for the override (for example what you know about the company).")
        a["override"] = {"decision": decision, "note": note[:500], "at": now_iso(), "by": "team member"}
    fields = {"ai_analysis": a}
    if int(lead.get("email_sent") or 0) != 1:
        fields["lead_status"] = LEAD_STATUS[website_relevance.effective_decision(a)]
    update_lead_fields(lead["id"], fields)
    return get_website_lead(lead["id"])


def _snapshot(a):
    """The verified facts a website email may use (kept in the draft for regeneration)."""
    keys = ("company_name", "business_type", "services_offered", "target_customers", "project_types",
            "evidence", "explanation", "service_fit_reason", "decision", "override", "prospect_fit",
            "analyzed_at", "recommended_service_id")
    return {k: a.get(k) for k in keys}


def create_website_draft(lead_id, recipient_email, service_id=None, tone="", instructions="",
                         sender_account_id=None, ai_factory=None):
    lead = _lead(lead_id)
    a = _analysis(lead)
    email_only = a.get("decision_source") == "rule" and a.get("workflow") == "website" and a.get("site", {}).get("reachable") is True
    effective = website_relevance.effective_decision(a)
    if not email_only and effective == "not_relevant":
        raise OutreachError("This business was assessed as not relevant, so no sales email is written. "
                            "If you know it is a real prospect, override the decision first.")
    if not email_only and effective != "relevant":
        raise OutreachError("There is not enough information to decide whether this business is relevant. "
                            "Retry the analysis, add what you know about the company, or override the decision.")
    email = _check_email(recipient_email)
    sid, category = _check_service(service_id or a.get("recommended_service_id"))
    tone = _check_tone(tone)
    account_id = _account(sender_account_id)

    existing = odb.active_draft_for_lead(lead["id"])
    if existing:
        return {"draft": outreach.get_draft(existing["id"]), "existing": True}

    if not str(lead.get("email") or "").strip():
        update_lead_fields(lead["id"], {"email": email, "email_status": validate(email)})
        lead = _lead(lead["id"])

    instructions = str(instructions or "").strip()[:1000]
    history = odb.contact_history([email]).get(email)
    ctx = {
        "kind": "website",
        "website": _snapshot(a),
        "tone": tone,
        "instructions": instructions,
        "prospect_fit": a.get("prospect_fit") or "uncertain",
        "fit_reason": a.get("explanation", ""),
        "proposal_category": category,
        "industry": a.get("business_type", ""),
        "contact_history": history,
    }
    rtype, evidence = suggest_from_evidence(email, lead.get("job_title"))
    ctx.update(recipient_type_source="rule" if rtype else "default", recipient_type_evidence=evidence)
    subject, body, source, ai_error = outreach.build_content(
        lead, rtype or "general", sid, account_id, outreach._ai_client(ai_factory), None, instructions,
        kind="website", ctx=ctx, tone=tone, recipient_email=email)
    draft = outreach.new_draft({
        "lead_id": lead["id"],
        "recipient_email": email,
        "recipient_name": outreach.recipient_name(lead),
        "business_name": a.get("company_name") or lead.get("business_name", ""),
        "website": lead.get("website") or "",
        "recipient_type": rtype or "general",
        "proposal_id": sid,
        "proposal_category": category,
        "sender_account_id": account_id,
        "campaign_id": odb.standing_campaign("website")["id"],
        "generated_subject": subject,
        "generated_body": body,
        "subject": subject,
        "body": body,
        "source": source,
        "error": ai_error,
        "context": ctx,
    })
    return {"draft": outreach.get_draft(draft["id"]), "existing": False}


def create_verified_website_draft(lead_id, tone="", instructions="", sender_account_id=None, ai_factory=None, service_id=None):
    """Bulk helper: use only a website-found address validated as VALID."""
    lead = _lead(lead_id)
    a = _analysis(lead)
    email_only = a.get("decision_source") == "rule" and a.get("workflow") == "website" and a.get("site", {}).get("reachable") is True
    if not email_only and website_relevance.effective_decision(a) != "relevant":
        raise OutreachError("The website is not currently marked relevant.")
    raw_email = str(lead.get("email") or "").strip().lower()
    if not raw_email or str(lead.get("email_status") or "").upper() not in ("VALID", "VERIFIED"):
        raise OutreachError("No verified website email address is available.")
    email = _check_email(raw_email)
    return create_website_draft(lead_id, email, service_id or a.get("recommended_service_id"), tone,
                                instructions, sender_account_id, ai_factory)


def create_verified_website_drafts_batch(lead_ids, tone="", instructions="", sender_account_id=None, service_id=None):
    """Create one standard reviewable draft per eligible lead; isolate errors per row."""
    if len(lead_ids) > 50:
        raise OutreachError("At most 50 websites can be drafted in one batch.")
    tone = _check_tone(tone)
    results, seen = [], set()
    for lead_id in lead_ids:
        try:
            lid = int(lead_id)
            if lid in seen:
                results.append({"lead_id": lid, "status": "skipped", "reason": "Duplicate lead selection."})
                continue
            seen.add(lid)
            lead = _lead(lid)
            batch_analysis = _analysis(lead)
            batch_email = str(lead.get("email") or "").strip().lower()
            email_error = ""
            if not batch_email or str(lead.get("email_status") or "").upper() not in ("VALID", "VERIFIED"):
                email_error = "No verified website email address is available."
            else:
                try:
                    _check_email(batch_email)
                except OutreachError as exc:
                    email_error = str(exc)
            website_email_qualified = batch_analysis.get("decision_source") == "rule" and batch_analysis.get("workflow") == "website" and batch_analysis.get("site", {}).get("reachable") is True
            if not website_email_qualified and website_relevance.effective_decision(batch_analysis) != "relevant":
                results.append({"lead_id": lid, "status": "skipped", "reason": "Website is not marked relevant."})
                continue
            if email_error:
                results.append({"lead_id": lid, "status": "skipped", "reason": email_error})
                continue
            existing = odb.active_draft_for_lead(lid)
            if existing:
                if existing.get("source") in ("ai", "template") and (existing.get("context") or {}).get("kind") == "website":
                    results.append({"lead_id": lid, "status": "existing", "draft": outreach.get_draft(existing["id"])})
                else:
                    results.append({"lead_id": lid, "status": "skipped", "reason": "This lead already has an active draft from another workflow."})
                continue
            result = create_verified_website_draft(lid, tone, instructions, sender_account_id, service_id=service_id)
            results.append({"lead_id": lid, "status": "existing" if result["existing"] else "created",
                            "draft": result["draft"]})
        except Exception as exc:  # continue to other selected websites
            results.append({"lead_id": lead_id, "status": "skipped", "reason": str(exc)[:400]})
    return {"results": results,
            "created": sum(r["status"] == "created" for r in results),
            "existing": sum(r["status"] == "existing" for r in results),
            "skipped": sum(r["status"] == "skipped" for r in results)}


def recent_website(limit=50):
    out = []
    for lead in get_website_analyzed(limit):
        try:
            a = _analysis(lead)
        except OutreachError:
            continue
        out.append({
            "lead_id": lead["id"],
            "business_name": lead.get("business_name", ""),
            "website": lead.get("website", ""),
            "email": lead.get("email", ""),
            "decision": a.get("decision"),
            "effective_decision": website_relevance.effective_decision(a),
            "overridden": bool(a.get("override")),
            "recommended_service": a.get("recommended_service", ""),
            "analyzed_at": a.get("analyzed_at"),
            "email_sent": int(lead.get("email_sent") or 0),
            "open_draft": _open_draft(lead["id"]),
        })
    return out


# ============================================================
# MANUAL EMAIL GENERATOR
# ============================================================

def create_manual_draft(data, ai_factory=None):
    """
    data: email (required), name, company, industry, notes, service_id,
    purpose, tone, instructions, sender_account_id.
    """
    email = _check_email(data.get("email"))
    sid, category = _check_service(data.get("service_id"))
    tone = _check_tone(data.get("tone"))
    purpose = data.get("purpose") or "introduction"
    if purpose not in MANUAL_PURPOSES:
        raise OutreachError(f"Purpose must be one of: {', '.join(MANUAL_PURPOSES)}.")
    account_id = _account(data.get("sender_account_id"))
    known = {k: str(data.get(k) or "").strip()[:limit] for k, limit in
             (("name", 100), ("company", 120), ("industry", 120), ("notes", 1000))}

    lead = find_lead_by_email(email)
    if lead is None:
        lead = _lead(insert_lead({
            "business_name": known["company"],
            "contact_name": known["name"],
            "industry": known["industry"],
            "email": email,
            "email_status": "VALID",
            "source": "Manual email",
            "lead_status": "NEW",  # never "qualified": nothing was assessed
            "lead_score": 0,
            "email_sent": 0,
        }))
    else:
        fill = {k: v for k, v in (("contact_name", known["name"]), ("business_name", known["company"]),
                                   ("industry", known["industry"])) if v and not str(lead.get(k) or "").strip()}
        if fill:
            update_lead_fields(lead["id"], fill)
            lead = _lead(lead["id"])

    existing = odb.active_draft_for_lead(lead["id"])
    if existing:
        return {"draft": outreach.get_draft(existing["id"]), "existing": True}

    instructions = str(data.get("instructions") or "").strip()[:1000]
    history = odb.contact_history([email]).get(email)
    ctx = {
        "kind": "manual",
        "manual": {**known, "purpose": purpose},
        "tone": tone,
        "instructions": instructions,
        "proposal_category": category,
        "contact_history": history,
        "contact_name": known["name"],
    }
    rtype, evidence = suggest_from_evidence(email)
    ctx.update(recipient_type_source="rule" if rtype else "default", recipient_type_evidence=evidence)
    greet = {"contact_name": known["name"], "business_name": known["company"]}
    subject, body, source, ai_error = outreach.build_content(
        greet, rtype or "general", sid, account_id, outreach._ai_client(ai_factory), None, instructions,
        kind="manual", ctx=ctx, tone=tone, recipient_email=email)
    draft = outreach.new_draft({
        "lead_id": lead["id"],
        "recipient_email": email,
        "recipient_name": outreach.recipient_name(greet),
        "business_name": known["company"],
        "website": "",
        "recipient_type": rtype or "general",
        "proposal_id": sid,
        "proposal_category": category,
        "sender_account_id": account_id,
        "campaign_id": odb.standing_campaign("manual")["id"],
        "generated_subject": subject,
        "generated_body": body,
        "subject": subject,
        "body": body,
        "source": source,
        "error": ai_error,
        "context": ctx,
    })
    return {"draft": outreach.get_draft(draft["id"]), "existing": False}


def recent_manual(limit=50):
    return outreach.list_drafts(campaign_id=odb.STANDING_CAMPAIGNS["manual"][0])[:limit]

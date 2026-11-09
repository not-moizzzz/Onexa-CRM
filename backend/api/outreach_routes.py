"""
API for the review-before-send workflow, sending accounts, settings and
the suppression list. Included by api/main.py.

No endpoint ever returns a password: sending accounts expose only
`has_password`.
"""

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import outreach
import sqlite3
from ai import recipient_strategy
from ai.email_generator import TONES
from api import jobs
from config import app_settings
from config.settings import settings
from database import outreach_db as odb
from database.db import get_by_ids, latest_search_run, update_lead_fields
from database.db import get_all
from leads.discovery import classify_lead, information_confidence, usable_email, usable_website
from mailer import accounts
from proposal_engine import load_proposals
from utils.secret_box import SecretError

router = APIRouter()


@router.get("/api/discovery/leads")
def discovery_leads(category: Optional[str] = None, q: str = "", limit: int = Query(500, ge=1, le=5000)):
    """Discovery view is history-independent; contact/qualification never filters visibility."""
    wanted = str(category or "").upper()
    if wanted and wanted not in {"WEBSITE", "EMAIL", "WHATSAPP", "NO_CONTACT"}:
        raise HTTPException(422, "Unknown discovery section.")
    leads = get_all()
    rows = []
    for lead in leads:
        routing = classify_lead(lead)
        if wanted and routing["business_lead_type"] != wanted:
            continue
        if q and q.casefold() not in " ".join(str(lead.get(k) or "") for k in ("business_name", "industry", "city", "state", "country")).casefold():
            continue
        lead.update(routing)
        facts = [lead.get(key) for key in ("business_name", "industry", "address", "website") if lead.get(key)]
        lead["information_confidence"] = lead.get("information_confidence") or information_confidence(lead, facts)
        lead["verified_facts"] = lead.get("verified_facts") or facts
        lead["inferred_opportunities"] = lead.get("inferred_opportunities") or []
        lead["unknowns"] = [key for key in ("website", "email", "phone", "industry", "description") if not lead.get(key)]
        rows.append(lead)
        if len(rows) >= limit:
            break
    return {"leads": rows, "counts": {key: sum(1 for row in rows if row["business_lead_type"] == key) for key in ("WEBSITE", "EMAIL", "WHATSAPP", "NO_CONTACT")}}


@router.get("/api/discovery/whatsapp-drafts")
def whatsapp_drafts_list():
    return {"drafts": odb.whatsapp_drafts()}


class WhatsAppDraftIn(BaseModel):
    lead_id: int
    body: str = Field(..., min_length=1, max_length=4000)


@router.post("/api/discovery/whatsapp-drafts", status_code=201)
def whatsapp_draft_create(req: WhatsAppDraftIn):
    lead_rows = get_by_ids([req.lead_id])
    if not lead_rows:
        raise HTTPException(404, "Business not found.")
    lead = lead_rows[0]
    route = classify_lead(lead)
    phone = str(lead.get("phone") or "").strip()
    if route["business_lead_type"] != "WHATSAPP" or not phone:
        raise HTTPException(422, "This business is not currently classified as a phone-only WhatsApp lead.")
    # Draft only. Phone availability is not evidence the number is WhatsApp-enabled.
    context = {"registered_status": "unknown", "information_confidence": information_confidence(lead),
               "verified_facts": [lead.get(k) for k in ("business_name", "industry", "address") if lead.get(k)],
               "unknowns": [k for k in ("website", "email", "whatsapp_registration") if not lead.get(k)]}
    return {"draft": odb.create_whatsapp_draft({"lead_id": req.lead_id, "phone": phone, "body": req.body, "context": context})}


@router.patch("/api/discovery/whatsapp-drafts/{draft_id}")
def whatsapp_draft_update(draft_id: int, patch: dict):
    if set(patch) - {"body", "status"}:
        raise HTTPException(422, "Only body and review status may be edited.")
    allowed = {"AWAITING_REVIEW", "APPROVED", "SKIPPED"}
    status = str(patch.get("status", "AWAITING_REVIEW")).upper()
    if status not in allowed:
        raise HTTPException(422, "Invalid WhatsApp draft review status.")
    body = str(patch.get("body", "")).strip()
    if "body" in patch and (not body or len(body) > 4000):
        raise HTTPException(422, "Message must be 1-4000 characters.")
    from database.db import con
    with con() as connection:
        connection.execute("UPDATE whatsapp_drafts SET body=COALESCE(?,body),status=?,updated_at=? WHERE id=?",
                           (body if "body" in patch else None, status, now_iso(), draft_id))
        connection.commit()
    draft = next((item for item in odb.whatsapp_drafts() if item["id"] == draft_id), None)
    if not draft:
        raise HTTPException(404, "WhatsApp draft not found.")
    return {"draft": draft, "send_enabled": False}


def _call(fn, *args, **kwargs):
    """Run a service call and turn its errors into HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except LookupError as e:
        raise HTTPException(404, str(e).strip("'\""))
    except (outreach.OutreachError, accounts.AccountError, SecretError, ValueError) as e:
        raise HTTPException(400, str(e))


def _busy(e):
    from api.main import _busy_response
    return _busy_response(e)


# ============================================================
# REFERENCE DATA
# ============================================================

@router.get("/api/recipient-types")
def recipient_types():
    return {"types": recipient_strategy.public_types()}


@router.get("/api/proposals")
def proposals():
    try:
        items = load_proposals()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Could not load proposals: {e}")
    return {"proposals": [{"id": str(p.get("id")), "category": p.get("category", ""),
                           "subject": p.get("subject", ""), "body": p.get("body", "")} for p in items]}


# ============================================================
# SETTINGS
# ============================================================

@router.get("/api/settings")
def get_settings():
    s = app_settings.get_all()
    s["max_emails_per_run"] = min(s["max_emails_per_run"], 100)
    return {
        "settings": s,
        "env_defaults": {
            "sender_name": settings.sender_name, "sender_title": settings.sender_title,
            "sender_company": settings.sender_company, "sender_website": settings.sender_website,
            "sender_email": settings.sender_email, "dry_run": settings.dry_run,
            "max_emails_per_run": min(settings.max_emails_per_run, 100),
        },
        "identity": app_settings.identity(),
        "footer_preview": app_settings.compliance_footer(),
    }


@router.put("/api/settings")
def put_settings(patch: dict):
    _call(app_settings.update, patch)
    return get_settings()


# ============================================================
# SUPPRESSION LIST
# ============================================================

class SuppressionIn(BaseModel):
    value: str = Field(..., max_length=254)
    reason: str = Field("", max_length=300)


@router.get("/api/suppression")
def suppression_list():
    return {"items": odb.list_suppression()}


@router.post("/api/suppression")
def suppression_add(req: SuppressionIn):
    value = _call(odb.add_suppression, req.value, req.reason)
    # Cancel open drafts to suppressed recipients.
    for d in odb.list_drafts(odb.EDITABLE_STATES):
        if odb.is_suppressed(d["recipient_email"]):
            odb.update_draft(d["id"], {"status": odb.CANCELLED, "error": "Recipient added to the suppression list."},
                             only_if_status=odb.EDITABLE_STATES)
    return {"value": value, "items": odb.list_suppression()}


@router.delete("/api/suppression")
def suppression_remove(value: str = Query(...)):
    if not odb.remove_suppression(value):
        raise HTTPException(404, "Not on the suppression list.")
    return {"items": odb.list_suppression()}


# ============================================================
# ONE-CLICK UNSUBSCRIBE (RFC 8058)
# ============================================================

def _do_unsubscribe(email):
    """Add to the central suppression list and cancel open drafts."""
    odb.add_suppression(email, "Unsubscribed via one-click link")
    for d in odb.list_drafts(odb.EDITABLE_STATES):
        if str(d.get("recipient_email") or "").strip().lower() == email:
            odb.update_draft(d["id"], {"status": odb.CANCELLED, "error": "Recipient unsubscribed."},
                             only_if_status=odb.EDITABLE_STATES)


_UNSUB_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Unsubscribed</title></head><body style="font-family:sans-serif;max-width:520px;margin:80px auto;padding:0 16px">
<h1>You have been unsubscribed</h1>
<p>{email} has been added to our do-not-email list. You will not receive further
marketing emails from us.</p></body></html>"""


@router.get("/api/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_get(token: str):
    """Human-facing unsubscribe link (also performs the opt-out)."""
    email = odb.token_email(token)
    if not email:
        return HTMLResponse(
            "<h1>Link not valid</h1><p>This unsubscribe link is unknown or has expired.</p>",
            status_code=404,
        )
    _do_unsubscribe(email)
    return HTMLResponse(_UNSUB_PAGE.format(email=email))


@router.post("/api/unsubscribe/{token}")
def unsubscribe_post(token: str):
    """One-click unsubscribe target used by mailbox providers (RFC 8058)."""
    email = odb.token_email(token)
    if not email:
        raise HTTPException(404, "Unknown unsubscribe link.")
    _do_unsubscribe(email)
    return {"ok": True, "email": email}


# ============================================================
# DELIVERABILITY MONITORING
# ============================================================

@router.get("/api/deliverability")
def deliverability():
    from datetime import datetime, timezone

    n = datetime.now(timezone.utc)
    day_start = n.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    stats = odb.deliverability_stats(day_start)
    sent = stats["sent"]
    bounces = stats["permanent_bounces"]
    attempted = int(stats.get("attempted") or 0)
    stats["bounce_rate"] = round((bounces / attempted) * 100, 3) if attempted else 0.0
    stats["thresholds"] = {
        "spam_rate_warning": 0.10,
        "spam_rate_critical": 0.30,
        "note": ("Google asks senders to keep the reported spam rate below 0.10% and to avoid "
                 "0.30% or higher. These are provider monitoring thresholds, not a guarantee of "
                 "inbox placement. Open rates alone do not measure deliverability."),
    }
    return stats


# ============================================================
# CAMPAIGN PAUSE / RESUME
# ============================================================

class CampaignPauseIn(BaseModel):
    reason: str = Field("", max_length=300)


class CampaignQueueStartIn(BaseModel):
    dry_run: Optional[bool] = None
    confirm_live_send: bool = False


@router.get("/api/campaigns/queue")
def campaigns_queue(period: str = Query("24h", pattern="^(hour|24h|month|all)$")):
    all_items = odb.campaign_queue_overview()
    items = odb.filter_campaign_queue(all_items, period)
    return {
        "campaigns": items,
        "totals": {
            "campaigns": len(items),
            "active": sum(1 for c in items if odb._campaign_is_active(c)),
            "queued": sum(int(c.get("jobs_pending") or 0) + (1 if c.get("execution_status") == "PENDING" else 0) for c in items),
            "processing": sum(int(c.get("jobs_processing") or 0) + (1 if c.get("execution_status") == "PROCESSING" else 0) for c in items),
            "processed": sum(int(c.get("processed") or 0) for c in items),
            "accepted": sum(int(c.get("accepted") or 0) for c in items),
            "delivered": 0,
            "bounced": sum(int(c.get("bounced") or 0) for c in items),
            "failed": sum(int(c.get("failed") or 0) for c in items),
        },
        "delivery_note": "SMTP acceptance is not delivery confirmation; this app has no provider delivery webhooks configured.",
        "period": period,
    }


@router.get("/api/campaigns/{cid}/queue")
def campaign_queue_detail(cid: str):
    result = odb.campaign_queue_detail(cid)
    if not result:
        raise HTTPException(404, "Campaign not found.")
    return result


@router.post("/api/campaigns/{cid}/start", status_code=202)
def campaign_queue_start(cid: str, req: CampaignQueueStartIn):
    campaign = odb.get_campaign(cid)
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    dry = app_settings.get_all()["default_dry_run"] if req.dry_run is None else req.dry_run
    if not dry and not req.confirm_live_send:
        raise HTTPException(400, "Live sending requires confirm_live_send=true.")
    try:
        return odb.queue_campaign(cid, dry_run=dry)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/api/campaigns/{cid}/cancel")
def campaign_queue_cancel(cid: str):
    result = odb.cancel_campaign_queue(cid)
    if not result:
        raise HTTPException(404, "Campaign not found.")
    return result


@router.post("/api/campaigns/{cid}/pause")
def campaign_pause(cid: str, req: CampaignPauseIn):
    campaign = odb.get_campaign(cid)
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.get("cancelled") or campaign.get("status") in ("COMPLETED", "COMPLETED_WITH_ERRORS"):
        raise HTTPException(409, "This campaign is no longer active.")
    return odb.pause_campaign(cid, req.reason or "Paused by user.")


@router.post("/api/campaigns/{cid}/resume")
def campaign_resume(cid: str, req: CampaignPauseIn):
    campaign = odb.get_campaign(cid)
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.get("cancelled"):
        raise HTTPException(409, "A cancelled campaign cannot be resumed.")
    if not campaign.get("paused"):
        raise HTTPException(409, "This campaign is not paused.")
    odb.resume_campaign(cid)
    return odb.campaign_queue_detail(cid) or odb.get_campaign(cid)


# ============================================================
# SENDING ACCOUNTS
# ============================================================

class AccountIn(BaseModel):
    label: Optional[str] = Field(None, max_length=80)
    provider: Optional[str] = None
    from_name: Optional[str] = Field(None, max_length=100)
    sender_title: Optional[str] = Field(None, max_length=100)
    from_email: Optional[str] = Field(None, max_length=254)
    smtp_host: Optional[str] = Field(None, max_length=253)
    smtp_port: Optional[int] = None
    security: Optional[str] = None
    username: Optional[str] = Field(None, max_length=254)
    password: Optional[str] = Field(None, max_length=500)
    account_age: Optional[str] = None
    is_active: Optional[bool] = None
    daily_limit: Optional[int] = None
    min_delay_seconds: Optional[int] = None
    warmup_enabled: Optional[bool] = None
    warmup_start_limit: Optional[int] = None
    warmup_daily_increase: Optional[int] = None
    dkim_selector: Optional[str] = Field(None, max_length=63)


class TestEmailIn(BaseModel):
    to: str = Field(..., max_length=254)


@router.get("/api/sender-accounts")
def accounts_list():
    return {"accounts": _call(accounts.list_accounts), "default_id": accounts.default_account_id(),
            "providers": accounts.provider_presets()}


@router.post("/api/sender-accounts", status_code=201)
def accounts_create(req: AccountIn):
    return _call(accounts.create_account, req.model_dump(exclude_none=True))


@router.get("/api/sender-accounts/{account_id}")
def accounts_get(account_id: int):
    return _call(accounts.get_account, account_id)


@router.patch("/api/sender-accounts/{account_id}")
def accounts_update(account_id: int, req: AccountIn):
    return _call(accounts.update_account, account_id, req.model_dump(exclude_none=True))


@router.delete("/api/sender-accounts/{account_id}")
def accounts_delete(account_id: int):
    _call(accounts.delete_account, account_id)
    return {"ok": True}


@router.post("/api/sender-accounts/{account_id}/default")
def accounts_default(account_id: int):
    return _call(accounts.set_default, account_id)


class ClearCooldownIn(BaseModel):
    reason: str = Field("", max_length=300)


@router.post("/api/sender-accounts/{account_id}/clear-cooldown")
def accounts_clear_cooldown(account_id: int, req: Optional[ClearCooldownIn] = None):
    return _call(accounts.clear_cooldown, account_id, (req.reason if req else ""))


@router.post("/api/sender-accounts/{account_id}/test")
def accounts_test(account_id: int):
    _call(accounts.get_account, account_id, False)
    result = accounts.test_connection(account_id)
    return {**result, "account": accounts.get_account(account_id)}


@router.post("/api/sender-accounts/{account_id}/test-email")
def accounts_test_email(account_id: int, req: TestEmailIn):
    authorized = app_settings.get_all()["warmup_test_recipients"]
    result = _call(accounts.send_test_email, account_id, req.to, authorized)
    return {**result, "account": accounts.get_account(account_id)}


@router.get("/api/sender-accounts/{account_id}/dns")
def accounts_dns(account_id: int):
    return _call(accounts.dns_check, account_id)


# ============================================================
# LEADS: recipient type override
# ============================================================

class RecipientTypeIn(BaseModel):
    recipient_type: str


@router.patch("/api/leads/{lead_id}/recipient-type")
def lead_recipient_type(lead_id: int, req: RecipientTypeIn):
    rtype = recipient_strategy.normalize_type(req.recipient_type)
    if not rtype:
        raise HTTPException(400, "Unknown recipient type.")
    if not get_by_ids([lead_id]):
        raise HTTPException(404, "Lead not found")
    update_lead_fields(lead_id, {"recipient_type": rtype, "recipient_type_source": "user",
                                 "recipient_type_evidence": "Chosen by you"})
    return get_by_ids([lead_id])[0]


# ============================================================
# DRAFTS
# ============================================================

class GenerateIn(BaseModel):
    lead_ids: List[int] = Field(..., min_length=1, max_length=100)
    sender_account_id: Optional[int] = None
    recipient_type: Optional[str] = None  # None / "auto" = per-lead suggestion
    proposal_id: Optional[str] = None  # one proposal for the whole campaign; None / "auto" = per lead
    campaign_name: str = Field("", max_length=120)
    search_criteria: Optional[dict] = None
    tone: str = ""
    channel: Optional[str] = None


@router.post("/api/campaigns/prepare", status_code=202)
def campaign_prepare(req: GenerateIn):
    """Queue one complete campaign-generation workflow and return immediately."""
    if req.recipient_type and req.recipient_type != "auto" and not recipient_strategy.normalize_type(req.recipient_type):
        raise HTTPException(400, "Unknown recipient type.")
    if req.sender_account_id:
        _call(accounts.get_account, req.sender_account_id, False)
    if req.proposal_id not in (None, "", "auto") and str(req.proposal_id) not in {str(p.get("id")) for p in load_proposals()}:
        raise HTTPException(400, "Unknown proposal.")
    if req.tone and req.tone not in TONES:
        raise HTTPException(400, f"tone must be one of {', '.join(TONES)}")
    payload = req.model_dump()
    payload["lead_ids"] = list(dict.fromkeys(payload["lead_ids"]))
    if payload.get("search_criteria") is None:
        # Older clients may not send criteria. Use them only when all requested
        # leads belong to the same saved search run; never infer a name from an
        # unrelated "latest" search.
        from database.db import con, get_by_ids
        selected = get_by_ids(payload["lead_ids"])
        batches = {str(lead.get("search_batch") or "") for lead in selected}
        if len(selected) == len(payload["lead_ids"]) and len(batches) == 1 and "" not in batches:
            try:
                batch_id = int(next(iter(batches)))
                odb.init_outreach()
                with con() as connection:
                    connection.row_factory = sqlite3.Row
                    found = connection.execute(
                        "SELECT keyword,state,county FROM search_runs WHERE id=?", (batch_id,)
                    ).fetchone()
                payload["search_criteria"] = dict(found) if found else {}
            except (TypeError, ValueError):
                payload["search_criteria"] = {}
        else:
            run = latest_search_run()
            if run and all(int(lead.get("id") or 0) in set(payload["lead_ids"]) for lead in selected):
                payload["search_criteria"] = run
            else:
                payload["search_criteria"] = {}
    search_name = outreach.campaign_name_from_criteria(payload.get("search_criteria"))
    if search_name and not str(payload.get("campaign_name") or "").strip():
        payload["campaign_name"] = search_name
    try:
        campaign = odb.create_campaign_execution(
            payload["campaign_name"], payload,
            proposal_id=payload.get("proposal_id") or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"campaign_id": campaign["id"], "status": campaign["status"],
            "created_at": campaign["created_at"], "generation_total": campaign["generation_total"]}


class DraftPatch(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None
    recipient_type: Optional[str] = None
    proposal_id: Optional[str] = None
    sender_account_id: Optional[int] = None
    allow_repeat: Optional[bool] = None


class RegenerateIn(BaseModel):
    alternative: bool = False
    instructions: str = Field("", max_length=1000)
    part: str = "all"  # all | subject | body
    tone: Optional[str] = None  # None = keep the draft's tone


class ApproveIn(BaseModel):
    allow_repeat: Optional[bool] = None


class ApproveManyIn(BaseModel):
    draft_ids: List[int] = Field(..., min_length=1, max_length=500)


class SendDraftsIn(BaseModel):
    draft_ids: List[int] = Field(..., min_length=1, max_length=100)
    dry_run: bool = True
    confirm_live_send: bool = False


@router.get("/api/drafts")
def drafts_list(status: Optional[str] = None, campaign: Optional[str] = None):
    statuses = [s.strip().upper() for s in status.split(",")] if status else None
    if statuses and any(s not in odb.ALL_STATES for s in statuses):
        raise HTTPException(422, f"status must be among {', '.join(odb.ALL_STATES)}")
    return {"drafts": outreach.list_drafts(statuses, campaign_id=campaign), "counts": odb.draft_counts()}


@router.get("/api/discovery/drafts")
def discovery_drafts(channel: str = Query(..., pattern="^(WEBSITE|EMAIL|WHATSAPP)$"), status: Optional[str] = None):
    """Review list for discovery channels; only successful, intentionally generated drafts."""
    wanted_statuses = [part.strip().upper() for part in status.split(",")] if status else None
    drafts = odb.list_drafts(wanted_statuses)
    visible = [draft for draft in drafts if (draft.get("context") or {}).get("business_lead_type") == channel]
    return {"drafts": visible, "counts": {"total": len(visible), "pending": sum(d.get("status") == odb.AWAITING_REVIEW for d in visible), "approved": sum(d.get("status") == odb.APPROVED for d in visible), "sent": sum(d.get("status") == odb.SENT for d in visible), "failed": sum(d.get("status") == odb.FAILED for d in visible)}}


@router.get("/api/discovery/drafts/{draft_id}")
def discovery_draft_detail(draft_id: int):
    draft = _call(outreach.get_draft, draft_id)
    if not (draft.get("context") or {}).get("discovery_channel"):
        raise HTTPException(404, "Discovery draft not found.")
    draft["history"] = odb.draft_history(draft_id)
    return draft


@router.post("/api/drafts/generate", status_code=202)
def drafts_generate(req: GenerateIn):
    if req.recipient_type and req.recipient_type != "auto" and not recipient_strategy.normalize_type(req.recipient_type):
        raise HTTPException(400, "Unknown recipient type.")
    if req.sender_account_id:
        _call(accounts.get_account, req.sender_account_id, False)
    if req.proposal_id not in (None, "", "auto") and req.proposal_id not in {str(p.get("id")) for p in load_proposals()}:
        raise HTTPException(400, "Unknown proposal.")
    if req.tone and req.tone not in TONES:
        raise HTTPException(400, f"tone must be one of {', '.join(TONES)}")
    try:
        return jobs.start_job(
            "drafts", req.model_dump(),
            lambda progress, log: outreach.generate_drafts(
                req.lead_ids, req.sender_account_id, req.recipient_type, progress=progress, log=log,
                proposal_id=req.proposal_id, campaign_name=req.campaign_name, tone=req.tone,
                search_criteria=req.search_criteria, channel=req.channel),
        )
    except jobs.JobBusy as e:
        return _busy(e)


@router.post("/api/discovery/drafts/generate", status_code=202)
def discovery_drafts_generate(req: GenerateIn):
    if req.channel not in {"WEBSITE", "EMAIL", "WHATSAPP"}:
        raise HTTPException(422, "Select Website Leads, Email Leads, or WhatsApp Leads.")
    if req.channel in {"WEBSITE", "EMAIL"} and not req.sender_account_id:
        raise HTTPException(422, "Choose a sending account before generating email drafts.")
    return drafts_generate(req)


class BulkReviewStartIn(BaseModel):
    draft_ids: List[int] = Field(..., min_length=1, max_length=100)
    sender_account_id: int


@router.post("/api/discovery/review-sessions", status_code=201)
def review_session_start(req: BulkReviewStartIn):
    account = _call(accounts.get_account, req.sender_account_id, False)
    drafts = [odb.get_draft(draft_id) for draft_id in dict.fromkeys(req.draft_ids)]
    if any(not draft for draft in drafts):
        raise HTTPException(404, "One or more drafts were not found.")
    session_id = f"review-{now_iso()}"
    for draft in drafts:
        if draft["status"] not in (odb.AWAITING_REVIEW, odb.DRAFT, odb.APPROVED):
            raise HTTPException(409, f"Draft {draft['id']} is not available for review.")
        context = dict(draft.get("context") or {})
        context["review_session_id"] = session_id
        odb.update_draft(draft["id"], {"sender_account_id": req.sender_account_id,
                                      "context": context,
                                      "status": odb.AWAITING_REVIEW, "approved_at": None},
                         only_if_status=odb.EDITABLE_STATES)
    return {"session_id": session_id, "sender_account": account,
            "draft_ids": [draft["id"] for draft in drafts], "total": len(drafts),
            "status": "IN_REVIEW"}


@router.get("/api/discovery/review-sessions/{session_id}")
def review_session_get(session_id: str):
    drafts = [draft for draft in odb.list_drafts() if (draft.get("context") or {}).get("review_session_id") == session_id]
    if not drafts:
        raise HTTPException(404, "Review session not found.")
    account_ids = {draft.get("sender_account_id") for draft in drafts}
    if len(account_ids) != 1:
        raise HTTPException(409, "Review session no longer has one consistent sending account.")
    account_id = next(iter(account_ids))
    account = _call(accounts.get_account, account_id, False) if account_id else None
    statuses = {"approved": sum(d.get("status") == odb.APPROVED for d in drafts),
                "pending": sum(d.get("status") == odb.AWAITING_REVIEW for d in drafts),
                "sent": sum(d.get("status") == odb.SENT for d in drafts),
                "failed": sum(d.get("status") == odb.FAILED for d in drafts),
                "skipped": sum(d.get("status") == odb.CANCELLED for d in drafts)}
    return {"session_id": session_id, "sender_account": account, "drafts": drafts,
            "total": len(drafts), "counts": statuses,
            "all_approved": statuses["approved"] + statuses["sent"] == len(drafts)}


@router.post("/api/discovery/review-sessions/{session_id}/send", status_code=202)
def review_session_send(session_id: str, req: SendDraftsIn):
    session = review_session_get(session_id)
    selected = set(req.draft_ids)
    session_drafts = [draft for draft in session["drafts"] if draft["id"] in selected]
    if not session_drafts or len(session_drafts) != len(selected):
        raise HTTPException(422, "Select only drafts in this review session.")
    if any(draft["status"] != odb.APPROVED for draft in session_drafts):
        raise HTTPException(409, "Only individually approved drafts can be sent.")
    if any(draft.get("sender_account_id") != session["sender_account"]["id"] for draft in session_drafts):
        raise HTTPException(409, "Sending account changed during review; start a new review session.")
    if not req.dry_run and not req.confirm_live_send:
        raise HTTPException(400, "Live sending requires confirm_live_send=true.")
    try:
        return jobs.start_job("send", req.model_dump(), lambda progress, log: _queue_selected_drafts(req.draft_ids, req.dry_run))
    except jobs.JobBusy as exc:
        return _busy(exc)


@router.post("/api/drafts/send", status_code=202)
def drafts_send(req: SendDraftsIn):
    if not req.dry_run and not req.confirm_live_send:
        raise HTTPException(400, "Live sending requires confirm_live_send=true.")
    max_run = app_settings.get_all()["max_emails_per_run"]
    if len(req.draft_ids) > max_run:
        raise HTTPException(400, f"At most {max_run} emails per run (Settings > Max emails per run).")
    try:
        return jobs.start_job(
            "send", req.model_dump(),
            lambda progress, log: _queue_selected_drafts(req.draft_ids, req.dry_run),
        )
    except jobs.JobBusy as e:
        return _busy(e)


def _queue_selected_drafts(draft_ids, dry_run):
    queued = odb.queue_selected_drafts(draft_ids, dry_run=dry_run)
    campaigns = queued["campaigns"]
    cids = [c["id"] for c in campaigns]
    selected = queued["queued_draft_ids"]
    skipped = queued["skipped"]
    return {
        "dry_run": bool(dry_run),
        "campaign_id": cids[0] if cids else None,
        "campaign_ids": cids,
        "draft_ids": selected,
        "results": [],
        "skipped": skipped,
        "summary": {"sent": 0, "dry_run": 0, "failed": 0, "skipped": len(skipped), "queued": len(selected)},
        "message": (f"Queued {len(selected)} email job(s) across {len(cids)} campaign(s). Track progress in Campaign Queue."
                    if selected else f"Nothing queued. {len(skipped)} draft(s) were skipped."),
    }


@router.get("/api/drafts/{draft_id}")
def drafts_get(draft_id: int):
    return _call(outreach.get_draft, draft_id)


@router.patch("/api/drafts/{draft_id}")
def drafts_update(draft_id: int, req: DraftPatch):
    return _call(outreach.update, draft_id, req.model_dump(exclude_unset=True))


@router.post("/api/drafts/{draft_id}/regenerate")
def drafts_regenerate(draft_id: int, req: RegenerateIn):
    return _call(outreach.regenerate, draft_id, req.alternative, req.instructions, part=req.part, tone=req.tone)


@router.post("/api/drafts/{draft_id}/revert")
def drafts_revert(draft_id: int):
    return _call(outreach.revert, draft_id)


@router.post("/api/drafts/{draft_id}/approve")
def drafts_approve(draft_id: int, req: ApproveIn):
    return _call(outreach.approve, draft_id, req.allow_repeat)


@router.post("/api/drafts/approve-many")
def drafts_approve_many(req: ApproveManyIn):
    return outreach.approve_many(req.draft_ids)


@router.post("/api/drafts/{draft_id}/cancel")
def drafts_cancel(draft_id: int):
    return _call(outreach.cancel, draft_id)


@router.post("/api/drafts/{draft_id}/reopen")
def drafts_reopen(draft_id: int):
    return _call(outreach.reopen, draft_id)


@router.get("/api/drafts/{draft_id}/preview")
def drafts_preview(draft_id: int):
    return _call(outreach.preview, draft_id)

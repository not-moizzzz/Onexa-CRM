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
from ai import recipient_strategy
from ai.email_generator import TONES
from api import jobs
from config import app_settings
from config.settings import settings
from database import outreach_db as odb
from database.db import get_by_ids, update_lead_fields
from mailer import accounts
from proposal_engine import load_proposals
from utils.secret_box import SecretError

router = APIRouter()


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
    stats["bounce_rate"] = round((bounces / sent) * 100, 3) if sent else 0.0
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


@router.post("/api/campaigns/{cid}/pause")
def campaign_pause(cid: str, req: CampaignPauseIn):
    if not odb.get_campaign(cid):
        raise HTTPException(404, "Campaign not found.")
    return odb.pause_campaign(cid, req.reason or "Paused by user.")


@router.post("/api/campaigns/{cid}/resume")
def campaign_resume(cid: str, req: CampaignPauseIn):
    if not odb.get_campaign(cid):
        raise HTTPException(404, "Campaign not found.")
    odb.resume_campaign(cid)
    return odb.get_campaign(cid)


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
    tone: str = ""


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
                proposal_id=req.proposal_id, campaign_name=req.campaign_name, tone=req.tone),
        )
    except jobs.JobBusy as e:
        return _busy(e)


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
            lambda progress, log: outreach.send_drafts(req.draft_ids, req.dry_run, progress=progress, log=log),
        )
    except jobs.JobBusy as e:
        return _busy(e)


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

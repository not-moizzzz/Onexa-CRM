"""
API for the two manual email workflows (see outreach_workflows.py):

    Website-Based Smart Outreach   /api/website-outreach/...
    Manual Email Generator         /api/manual-email/...

Generated emails are ordinary drafts: edit, regenerate, preview and send
them with the /api/drafts endpoints.
"""

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

import outreach_workflows as wf
from ai import service_knowledge
from ai.email_generator import MANUAL_PURPOSES, TONES
from api.outreach_routes import _call

router = APIRouter()


@router.get("/api/email-options")
def email_options():
    """Services, tones and purposes for the dropdowns."""
    return {
        "services": service_knowledge.public_list(),
        "tones": [{"key": k, "label": k.capitalize(), "description": v} for k, v in TONES.items()],
        "purposes": [{"key": k, "description": v} for k, v in MANUAL_PURPOSES.items()],
    }


# ------------------------------------------------------------
# Website-Based Smart Outreach
# ------------------------------------------------------------

class AnalyzeIn(BaseModel):
    url: str = Field(..., max_length=500)
    notes: str = Field("", max_length=2000)


class AnalyzeManyIn(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=50)


class OverrideIn(BaseModel):
    decision: Optional[Literal["relevant", "not_relevant"]] = None  # None = remove the override
    note: str = Field("", max_length=500)


class WebsiteDraftIn(BaseModel):
    recipient_email: str = Field(..., max_length=254)
    service_id: Optional[str] = None
    tone: str = ""
    instructions: str = Field("", max_length=1000)
    sender_account_id: Optional[int] = None


class BulkWebsiteDraftIn(BaseModel):
    lead_ids: list[int] = Field(..., min_length=1, max_length=50)
    tone: str = ""
    instructions: str = Field("", max_length=1000)
    sender_account_id: Optional[int] = None


@router.post("/api/website-outreach/analyze")
def website_analyze(req: AnalyzeIn):
    return _call(wf.analyze_website, req.url, req.notes)


@router.post("/api/website-outreach/analyze-batch")
def website_analyze_batch(req: AnalyzeManyIn):
    return wf.analyze_websites(req.urls)


@router.post("/api/website-outreach/drafts-batch")
def website_drafts_batch(req: BulkWebsiteDraftIn):
    return _call(wf.create_verified_website_drafts_batch,
                 req.lead_ids, req.tone, req.instructions, req.sender_account_id)


@router.get("/api/website-outreach/recent")
def website_recent():
    return {"items": wf.recent_website()}


# ------------------------------------------------------------
# Manual Email Generator
# ------------------------------------------------------------

class ManualDraftIn(BaseModel):
    email: str = Field(..., max_length=254)
    name: str = Field("", max_length=100)
    company: str = Field("", max_length=120)
    industry: str = Field("", max_length=120)
    notes: str = Field("", max_length=1000)
    service_id: Optional[str] = None
    purpose: str = "introduction"
    tone: str = ""
    instructions: str = Field("", max_length=1000)
    sender_account_id: Optional[int] = None


@router.post("/api/manual-email/draft")
def manual_draft(req: ManualDraftIn):
    return _call(wf.create_manual_draft, req.model_dump())


@router.get("/api/manual-email/recent")
def manual_recent():
    return {"drafts": wf.recent_manual()}


# Keep static/special website routes before the lead_id catch-all.
@router.get("/api/website-outreach/{lead_id}")
def website_get(lead_id: int):
    return _call(wf.get_website_lead, lead_id)


@router.post("/api/website-outreach/{lead_id}/override")
def website_override(lead_id: int, req: OverrideIn):
    return _call(wf.override_decision, lead_id, req.decision, req.note)


@router.post("/api/website-outreach/{lead_id}/draft")
def website_draft(lead_id: int, req: WebsiteDraftIn):
    return _call(wf.create_website_draft, lead_id, req.recipient_email, req.service_id, req.tone,
                 req.instructions, req.sender_account_id)

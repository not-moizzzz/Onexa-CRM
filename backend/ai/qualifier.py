"""
AI qualification of one lead.

Returns the original keys (relevant, services, personalization,
possible_pain_point, reason) plus:
    prospect_fit       customer | partner | competitor | uncertain
    fit_reason
    proposal_id        id from the candidate list, or null
    recipient_type     owner | technical | general | sales | unknown
    recipient_type_evidence
"""

import json

from ai.json_utils import parse_json_object
from ai.recipient_strategy import RECIPIENT_TYPES

FITS = ("customer", "partner", "competitor", "uncertain")


def qualify(client, lead, keyword, proposals=None, engine_hint=None):
    lead_view = {k: lead.get(k) for k in (
        "business_name", "website", "industry", "description", "services",
        "city", "state", "email", "contact_name", "job_title")}
    catalogue = "\n".join(f"{p['id']}: {p['category']}" for p in (proposals or []))
    types = "\n".join(f"{k}: {v['label']} (e.g. {v['examples']})" for k, v in RECIPIENT_TYPES.items())

    p = f"""Return JSON only with these keys:
relevant (boolean), services (array), personalization (string), possible_pain_point (string),
reason (string), prospect_fit (one of: customer, partner, competitor, uncertain), fit_reason (string),
proposal_id (number from the catalogue, or null), recipient_type (one of: owner, technical, general,
sales, unknown), recipient_type_evidence (string).

Use ONLY the supplied facts; never invent. Target service searched: {keyword}.

We are US Archit LLC: architectural drafting, structural engineering and construction documentation
services for US businesses.
- customer: would buy drafting/engineering support (contractors, builders, remodelers, developers...).
- partner: related professional who could subcontract overflow work to us or refer clients.
- competitor: sells the same drafting/design/engineering services. Keyword overlap alone is NOT proof
  of being a customer; a drafting firm is likely a competitor or partner.
- uncertain: not enough evidence.

Pick the single best proposal for what this company would need (not just matching words).
Engine suggestion (keyword based, may be wrong): {json.dumps(engine_hint or {})}
Proposal catalogue:
{catalogue or 'none'}

Recipient types:
{types}
Choose a recipient_type only if the email address or job title supports it, and say what the
evidence is. Otherwise use "unknown". Never guess a person's role from their name.

Lead: {json.dumps(lead_view, ensure_ascii=False)[:8000]}"""

    data = parse_json_object(client.generate(p))
    if data.get("prospect_fit") not in FITS:
        data["prospect_fit"] = "uncertain"
    if data.get("recipient_type") not in RECIPIENT_TYPES:
        data["recipient_type"] = "unknown"
    return data

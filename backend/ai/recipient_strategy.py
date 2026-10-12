"""
Recipient types and the email strategy for each.

This is the single place that defines:
* the four recipient types,
* how a type can be suggested from real evidence (email address / job title),
* how the email should be written for that type (tone, opening, value, CTA),
* which parts of a proposal to emphasise.

The email generator, the qualifier and the API all import from here.
"""

import re

RECIPIENT_TYPES = {
    "owner": {
        "label": "Business Owner / Decision-Maker",
        "examples": "owner, founder, president, principal, CEO",
        "tone": "Brief, respectful of their time, business-outcome focused.",
        "opening": "Get to the point in the first sentence: what US Archit can take off their plate.",
        "value_focus": "Business outcomes: faster permit-ready drawings, lower in-house drafting overhead, "
                       "flexible capacity without hiring, predictable turnaround.",
        "proposal_focus": "Use the benefit/outcome points of the proposal, not long deliverable lists.",
        "cta": "Ask for a short 10-minute call or whether they'd like a quote on an upcoming job.",
    },
    "technical": {
        "label": "Project / Technical Department",
        "examples": "project manager, engineer, estimator, design / CAD team",
        "tone": "Precise and practical, uses correct technical terms, no marketing language.",
        "opening": "Open with the specific drafting or engineering support relevant to their work.",
        "value_focus": "Concrete deliverables, file formats (native CAD, Revit, PDF), standards, QA/QC, "
                       "coordination accuracy and turnaround.",
        "proposal_focus": "Use the deliverable and technical-standard points of the proposal.",
        "cta": "Offer a sample sheet or a small pilot on one of their current drawings.",
    },
    "general": {
        "label": "General Company Email",
        "examples": "info@, contact@, office@, hello@",
        "tone": "Short and polite; the reader may not be the decision-maker.",
        "opening": "Say briefly who you are and what you offer.",
        "value_focus": "One clear sentence on the most relevant service and why it helps a company like theirs.",
        "proposal_focus": "Use only the single most relevant point of the proposal.",
        "cta": "Ask them to forward the email to whoever handles drafting, permits or design, "
               "or to reply with the right contact.",
    },
    "sales": {
        "label": "Sales / Business Development",
        "examples": "sales@, bd@, business development, partnerships",
        "tone": "Collaborative, partnership-minded.",
        "opening": "Frame US Archit as a support partner that helps them win and deliver more work.",
        "value_focus": "Extra capacity for bids and proposals, faster drawing turnaround for estimates, "
                       "white-label or referral support.",
        "proposal_focus": "Use the points that help them sell or bid (speed, capacity, presentation quality).",
        "cta": "Suggest a quick call to explore a referral or support partnership.",
    },
}

RECIPIENT_TYPE_KEYS = tuple(RECIPIENT_TYPES)

# Evidence from the mailbox name (the part before @).
_LOCAL_PART_RULES = [
    ("general", r"^(info|contact|contactus|hello|hi|office|admin|mail|email|enquiries|inquiries|"
                r"enquiry|inquiry|support|help|team|general|reception|frontdesk|service|customerservice)\d*$"),
    ("sales", r"^(sales|bd|bizdev|business|businessdevelopment|partnerships?|partners?|marketing|"
              r"growth|newbusiness)\d*$"),
    ("technical", r"^(projects?|pm|estimating|estimates?|estimator|bids?|bidding|engineering|engineer|"
                  r"design|designs|drafting|cad|tech|technical|permits?|architecture|plans)\d*$"),
    ("owner", r"^(owner|ceo|president|founder|principal)\d*$"),
]

# Evidence from a job title found on the website.
_TITLE_RULES = [
    ("owner", r"\b(owner|founder|co-founder|president|ceo|principal|managing director|proprietor)\b"),
    ("sales", r"\b(sales|business development|bd manager|partnerships?|marketing)\b"),
    ("technical", r"\b(project manager|engineer|estimator|architect|designer|drafter|cad|"
                  r"superintendent|technical|operations manager)\b"),
]


def normalize_type(value):
    """Return a valid recipient type key or None."""
    v = str(value or "").strip().lower()
    return v if v in RECIPIENT_TYPES else None


def label(key):
    return RECIPIENT_TYPES.get(key, {}).get("label", "Not set")


def suggest_from_evidence(email="", job_title=""):
    """
    Suggest a recipient type only when there is real evidence.

    Returns (type, evidence) or (None, "") when nothing supports a guess.
    A personal-looking address (jane@...) is NOT evidence of a role.
    """
    title = str(job_title or "").strip().lower()
    if title:
        for key, pattern in _TITLE_RULES:
            if re.search(pattern, title):
                return key, f'Job title on record: "{job_title.strip()}"'

    email = str(email or "").strip().lower()
    if "@" in email:
        local = re.sub(r"[._\-+]", "", email.split("@", 1)[0])
        for key, pattern in _LOCAL_PART_RULES:
            if re.match(pattern, local):
                return key, f'Mailbox name "{email.split("@", 1)[0]}@" is typically a {label(key).lower()} address'

    return None, ""


def decide(lead, ai_result=None, default_type="auto"):
    """
    Recipient type for a lead -> (type, source, evidence).

    Order: the user's own choice (kept), evidence in the email/job title,
    the AI's suggestion when it gives evidence, then the default from
    Settings ("auto" = General Company Email).
    """
    if lead.get("recipient_type_source") == "user" and normalize_type(lead.get("recipient_type")):
        return lead["recipient_type"], "user", lead.get("recipient_type_evidence") or "Chosen by you"

    key, evidence = suggest_from_evidence(lead.get("email"), lead.get("job_title"))
    if key:
        return key, "rule", evidence

    ai_result = ai_result if isinstance(ai_result, dict) else {}
    ai_key = normalize_type(ai_result.get("recipient_type"))
    ai_evidence = str(ai_result.get("recipient_type_evidence") or "").strip()
    if ai_key and ai_evidence:
        return ai_key, "ai", f"AI suggestion: {ai_evidence}"

    fallback = normalize_type(default_type) or "general"
    return fallback, "default", "No evidence of the recipient's role; default type used. Please confirm."


def strategy_text(key):
    """Instructions for the AI prompt for this recipient type."""
    t = RECIPIENT_TYPES.get(key) or RECIPIENT_TYPES["general"]
    return (
        f"Recipient type: {t['label']}\n"
        f"Tone: {t['tone']}\n"
        f"Opening: {t['opening']}\n"
        f"Value to emphasise: {t['value_focus']}\n"
        f"Proposal content: {t['proposal_focus']}\n"
        f"Call to action: {t['cta']}"
    )


def public_types():
    """For the UI."""
    return [
        {"key": k, "label": v["label"], "examples": v["examples"], "cta": v["cta"]}
        for k, v in RECIPIENT_TYPES.items()
    ]

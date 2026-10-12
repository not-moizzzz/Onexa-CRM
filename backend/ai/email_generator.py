"""
Generate a personalised outreach email for one lead.

The AI writes only the subject and the body (starting with the greeting).
Python then forces the correct greeting and adds the signature, so the
recipient's name and the sender's identity are always right.

Inputs used (only real data, nothing invented):
* lead facts (name, website, industry, location, website headings)
* the AI qualification notes saved during QUALIFY (personalization, pain point)
* the matched US Archit proposal and its most relevant lines
* the recipient type strategy (ai/recipient_strategy.py)
* contact history (new vs previously contacted)
"""

import json
import re

from ai.json_utils import parse_json_object
from ai import recipient_strategy
from config.settings import settings


def _default_identity():
    return {
        "name": settings.sender_name,
        "title": settings.sender_title,
        "company": settings.sender_company,
        "website": settings.sender_website,
        "email": settings.sender_email,
    }


def build_signature(identity=None):
    """
    Python-controlled signature built from the sender identity
    (Settings page values, falling back to SENDER_* in .env).
    """
    ident = identity or _default_identity()
    lines = [f"{ident['name']},"]

    title_line = " | ".join(x for x in [ident.get("title"), ident.get("company")] if x)
    if title_line:
        lines.append(title_line)
    if ident.get("website"):
        lines.append(f"Web: {ident['website']}")
    if ident.get("email"):
        lines.append(f"Email: {ident['email']}")

    return "\n\nBest regards,\n\n" + "\n".join(lines)


def recipient_name(lead):
    """
    Who the email is addressed to: the contact's first name when known,
    otherwise "<Business> team". Never the sender.
    """
    first = (str(lead.get("contact_name") or "").strip().split(" ") or [""])[0]
    if first:
        return first
    business_name = str(lead.get("business_name", "")).strip()
    return f"{business_name} team" if business_name else "there"


def render_template(template, lead, sender_name):
    """Fill the {{placeholders}} of email_template.json for this lead."""
    values = {
        "{{first_name}}": recipient_name(lead),
        "{{business_name}}": str(lead.get("business_name", "")).strip(),
        "{{city}}": str(lead.get("city", "")).strip(),
        "{{sender_name}}": sender_name,
    }

    def fill(text):
        for key, value in values.items():
            text = text.replace(key, value)
        return text

    if isinstance(template, dict):
        return (
            f"Subject: {fill(str(template.get('subject', '')))}\n\n"
            f"{fill(str(template.get('body', '')))}"
        )
    return fill(str(template))


def apply_greeting(body, greeting):
    """
    Force the body to open with the recipient greeting. Replaces an
    AI-written greeting line (e.g. one that wrongly names the sender)
    or adds the greeting if the AI wrote none.
    """
    lines = body.lstrip().split("\n")
    first = lines[0].strip()
    if re.match(r"^(hi|hello|hey|dear|greetings|good (morning|day|afternoon))\b", first, re.IGNORECASE) and len(first) <= 80:
        lines = lines[1:]
    return greeting + "\n\n" + "\n".join(lines).lstrip("\n")


def strip_signature(body):
    """Remove a sign-off the AI may have added (Python adds the real one)."""
    # A sign-off on its own line, followed by at most 4 short lines (name,
    # title...) up to the end of the text.
    return re.sub(
        r"\n+[ \t]*(Best regards|Best|Kind regards|Warm regards|Regards|Sincerely|Thanks|Thank you|Cheers)"
        r"[ \t,!.]*(?:\n[^\n]{0,80}){0,4}\s*$",
        "",
        "\n" + body,
        flags=re.IGNORECASE,
    ).strip()


def _ai_notes(lead):
    ai = lead.get("ai_analysis")
    if isinstance(ai, str):
        try:
            ai = json.loads(ai)
        except ValueError:
            ai = {}
    if not isinstance(ai, dict) or ai.get("error"):
        return ""
    parts = []
    for key, label in (("personalization", "Personalization note"),
                       ("possible_pain_point", "Possible need"),
                       ("reason", "Relevance reason")):
        if ai.get(key):
            parts.append(f"{label}: {ai[key]}")
    return "\n".join(parts)


def _proposal_block(proposal, lines):
    if not proposal:
        return ("No specific proposal matched. Offer the single most relevant US Archit service "
                "for this company from: architectural drafting, structural engineering & drafting, "
                "permit drawing packages, CAD conversion, 3D renderings, BIM/Revit, shop drawings, "
                "cost estimating & takeoffs.")
    lines = [l for l in (lines or []) if l][:3]
    if not lines:
        body = str(proposal.get("body", ""))
        lines = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()][:3]
    points = "\n".join(f"- {l}" for l in lines)
    return (f"Service: {proposal.get('category', '')}\n"
            f"Reference subject line: {proposal.get('subject', '')}\n"
            f"Key points you may use (use only what fits; rephrase, do not paste verbatim):\n{points}")


_FIT_GUIDANCE = {
    "customer": "Likely customer: they may need drafting/engineering support for their own projects.",
    "partner": "Possible partner: frame US Archit as overflow / white-label support for their team.",
    "competitor": ("Possible competitor (offers similar services): only pitch extra capacity / "
                   "overflow support, never imply they lack the skills."),
    "uncertain": "Fit uncertain: keep the pitch general and low-pressure.",
}


def build_prompt(lead, identity, recipient_type, proposal=None, proposal_lines=None,
                 prospect_fit="uncertain", history=None, alternative_of=None,
                 instructions="", max_words=170):
    company = identity.get("company") or "US Archit LLC"
    website = identity.get("website") or ""
    greeting = f"Hi {recipient_name(lead)},"
    history = history or {"state": "new"}

    if history.get("state") == "previously_contacted":
        history_text = (f"We emailed this address before (last on {str(history.get('last_sent_at') or '')[:10]}). "
                        "You may say we reached out previously. Never claim they replied or that "
                        "any conversation took place.")
    else:
        history_text = "First email to this address. Do not imply any previous contact or relationship."

    services_text = str(lead.get("services") or lead.get("description") or "")[:1200]

    prompt = f"""You write one short B2B outreach email on behalf of {company} ({website}),
which provides architectural drafting, structural engineering and construction
documentation services to US businesses.

PROSPECT FACTS (the only facts you may use):
Company: {lead.get('business_name', '')}
Website: {lead.get('website', '')}
Industry / category: {lead.get('industry', '')}
Location: {lead.get('city', '')}, {lead.get('state', '')}
Text found on their website (headings): {services_text or 'none'}
{_ai_notes(lead)}

PROSPECT FIT:
{_FIT_GUIDANCE.get(prospect_fit, _FIT_GUIDANCE['uncertain'])}

RECIPIENT STRATEGY:
{recipient_strategy.strategy_text(recipient_type)}

SERVICE TO OFFER:
{_proposal_block(proposal, proposal_lines)}

CONTACT HISTORY:
{history_text}

RULES:
- The sender is {identity.get('name', '')} of {company}. Never greet or address the sender.
- The body must begin with exactly this line: {greeting}
- Do not invent facts, projects, numbers, awards, clients or prior conversations.
- Do not claim you visited, reviewed or analysed their website, projects or work.
- Never use any company name for the sender other than {company}.
- Plain text, no markdown, no emojis. Short paragraphs. At most one short list using "-".
- At most {max_words} words in the body.
- One clear call to action at the end.
- Do NOT write a sign-off or signature (no "Best regards", no name). It is added automatically.
"""
    if instructions:
        prompt += f"\nADDITIONAL INSTRUCTIONS FROM THE USER:\n{instructions}\n"
    if alternative_of:
        prompt += (
            "\nWrite a clearly DIFFERENT version from the previous draft below: a different "
            "subject line, a different opening and a different angle on the same service.\n"
            f"Previous subject: {alternative_of.get('subject', '')}\n"
            f"Previous body:\n{alternative_of.get('body', '')}\n"
        )
    prompt += '\nReturn ONLY valid JSON, no code fences:\n{"subject": "...", "body": "..."}\n'
    return prompt


def generate_email(client, lead, template=None, sender_name="", *, identity=None,
                   recipient_type=None, proposal=None, proposal_lines=None,
                   prospect_fit="uncertain", history=None, alternative_of=None,
                   instructions="", max_words=170):
    """
    Returns (subject, body). body = greeting + AI text + signature.

    `template` and `sender_name` are kept for backward compatibility: when
    no proposal is given, the filled-in template is offered as a reference.
    """
    ident = dict(identity or _default_identity())
    if sender_name:
        ident["name"] = str(sender_name).strip()
    rtype = recipient_strategy.normalize_type(recipient_type) or "general"

    prompt = build_prompt(lead, ident, rtype, proposal, proposal_lines, prospect_fit,
                          history, alternative_of, instructions, max_words)
    if template and not proposal:
        prompt += ("\nReference template (adapt freely, it is already filled in):\n"
                   f"{render_template(template, lead, ident['name'])}\n")

    data = parse_json_object(client.generate(prompt))

    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "").strip()
    if not subject:
        raise ValueError(f"AI response is missing 'subject'.\nResponse:\n{data}")
    if not body:
        raise ValueError(f"AI response is missing 'body'.\nResponse:\n{data}")

    body = strip_signature(body)
    body = apply_greeting(body, f"Hi {recipient_name(lead)},")
    body += build_signature(ident)
    return subject, body


def template_email(lead, template, identity=None, proposal=None):
    """
    No-AI fallback. Uses the matched proposal's own wording when available,
    otherwise config/email_template.json.
    """
    ident = identity or _default_identity()
    greeting = f"Hi {recipient_name(lead)},"
    if proposal:
        subject = str(proposal.get("subject") or proposal.get("category") or "").strip()
        body = greeting + "\n\n" + str(proposal.get("body") or "").strip() + build_signature(ident)
        return subject, body

    business_name = lead.get("business_name", "")
    subject = template["subject"].replace("{{business_name}}", business_name)
    body = (
        template["body"]
        .replace("{{business_name}}", business_name)
        .replace("{{city}}", lead.get("city", ""))
        .replace("{{sender_name}}", ident["name"])
        .replace("{{first_name}}", recipient_name(lead))
    )
    return subject, body

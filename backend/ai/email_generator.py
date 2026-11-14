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

import hashlib
import json
import re

from ai.json_utils import parse_json_object
from ai import recipient_strategy, service_knowledge
from config.settings import settings

# Tone the user can pick when generating or regenerating.
TONES = {
    "professional": "Professional and natural: clear, warm, no hype.",
    "friendly": "Friendly and conversational, still businesslike.",
    "concise": "Very concise: 3 short paragraphs at most, no filler.",
    "formal": "Formal and polite, suitable for a senior decision-maker.",
}

# Rotated so emails don't all open the same way.
OPENING_STYLES = [
    "Open with the specific way US Archit could help them, in one sentence.",
    "Open with a short question about how they currently handle drafting, drawings or estimates.",
    "Open by naming the kind of projects they do (only if stated in the facts) and the support we offer for them.",
    "Open with who you are in one short clause, then go straight to the benefit for their team.",
    "Open with a practical problem companies like theirs often face (overflow work, permit drawings, tight bid deadlines), without claiming they have it.",
]

AVOID_PHRASES = (
    '"I hope this email finds you well", "I hope you are doing well", "I wanted to reach out", '
    '"My name is", "I am writing to", "In today\'s fast-paced world", "Look no further", '
    '"game-changer", "cutting-edge", "seamless", "synergy"'
)


def tone_text(tone):
    return TONES.get(str(tone or "").lower(), "")


def opening_style(seed):
    h = int(hashlib.sha256(str(seed).encode()).hexdigest(), 16)
    return OPENING_STYLES[h % len(OPENING_STYLES)]


def _knowledge_rules():
    return "\n".join(f"- {r}" for r in service_knowledge.email_rules())


def part_instructions(part, current):
    """Extra prompt text when only the subject or only the body is regenerated."""
    current = current or {}
    if part == "subject":
        return ("\nREGENERATE ONLY THE SUBJECT LINE. Write a new, different subject (max 9 words) that fits "
                "this exact body, which stays unchanged:\n"
                f"{current.get('body', '')}\n"
                'Return ONLY valid JSON, no code fences: {"subject": "..."}\n')
    if part == "body":
        return ("\nREGENERATE ONLY THE BODY. The subject line stays exactly: "
                f"{current.get('subject', '')}\nWrite a new body that fits that subject.\n")
    return ""


def _default_identity():
    return {
        "name": settings.sender_name,
        "title": settings.sender_title,
        "company": settings.sender_company,
        "website": settings.sender_website,
        "email": settings.sender_email,
    }


CLOSING_LINE = "Looking forward to your quick response"


def build_signature(identity=None):
    """
    Python-controlled closing and signature built from the sender identity
    (Settings page values, falling back to SENDER_* in .env):

        Looking forward to your quick response

        Best Regards,

        Sender's account name | Customer Success Specialist
        US Archit LLC

    No website or email lines (company decision: keeps cold emails short).
    """
    ident = identity or _default_identity()
    sender_name = str(ident.get("name") or "").strip()
    title = str(ident.get("title") or "").strip()
    sender_line = " | ".join(x for x in (sender_name, title) if x)
    lines = [sender_line] if sender_line else []
    if ident.get("company"):
        lines.append(ident["company"])
    return f"\n\n{CLOSING_LINE}\n\nBest Regards,\n\n" + "\n".join(lines)



def recipient_name(lead):
    """Return the recipient's first name when known."""
    if not isinstance(lead, dict):
        return "there"

    invalid_names = {
        "unknown", "n/a", "none", "null",
        "owner", "business owner", "not available", "team", "there",
    }

    for field in (
        "owner_name",
        "business_owner",
        "founder_name",
        "principal_name",
        "contact_name",
    ):
        value = str(lead.get(field) or "").strip()

        if not value or value.casefold() in invalid_names:
            continue

        # Handle names formatted as "Smith, John".
        if "," in value:
            parts = value.split(",", 1)
            if parts[1].strip():
                value = parts[1].strip()

        first = value.split()[0].strip(".,;:")

        if first and first.isalpha():
            return first

    business = str(lead.get("business_name") or "").strip()
    return f"{business} team" if business else "the company team"



# def recipient_name(lead):
#     """Prefer the business owner's name, then a known contact."""
#     if not isinstance(lead, dict):
#         return "there"

#     for field in (
#         "owner_name",
#         "business_owner",
#         "founder_name",
#         "principal_name",
#         "contact_name",
#     ):
#         value = str(lead.get(field) or "").strip()

#         if not value or value.lower() in {
#             "unknown", "n/a", "none", "null",
#             "owner", "business owner", "not available"
#         }:
#             continue

#         # Handle "Smith, John" as well as "John Smith".
#         if "," in value:
#             parts = value.split(",", 1)
#             if parts[1].strip():
#                 value = parts[1].strip()

#         first = value.split()[0].strip(".,;:")
#         if first and first.isalpha():
#             return first

#     business = str(lead.get("business_name") or "").strip()
#     return f"{business} team" if business else "there"

#     """
#     Who the email is addressed to: the contact's first name when known,
#     otherwise "<Business> team". Never the sender.
#     """
#     first = (str(lead.get("contact_name") or "").strip().split(" ") or [""])[0]
#     if first:
#         return first
#     business_name = str(lead.get("business_name", "")).strip()
#     return f"{business_name} team" if business_name else "there"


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
    body = re.sub(
        r"\n+[ \t]*(Best regards|Best|Kind regards|Warm regards|Regards|Sincerely|Thanks|Thank you|Cheers)"
        r"[ \t,!.]*(?:\n[^\n]{0,80}){0,4}\s*$",
        "",
        "\n" + body,
        flags=re.IGNORECASE,
    ).strip()
    # The closing line is added by build_signature(); drop the AI's own.
    return re.sub(r"\n+[ \t]*(I'm |I am |We're |We are |I )?(look|looking) forward[^\n]{0,80}\s*$", "",
                  "\n" + body, flags=re.IGNORECASE).strip()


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
                 instructions="", max_words=170, tone="", part="all", current=None, seed=""):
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
- Do NOT write a closing line, sign-off or signature (no "Looking forward to...", no "Best regards", no name).
  They are added automatically.
"""
    prompt += _style_block(tone, seed or lead.get("email") or lead.get("business_name"))
    return _tail(prompt, instructions, alternative_of, part, current)


def _style_block(tone, seed):
    t = tone_text(tone)
    return (
        "\nCOMPANY RULES (always apply):\n" + _knowledge_rules() + "\n"
        f"- Never use these phrases: {AVOID_PHRASES}.\n"
        f"OPENING STYLE (after the required greeting): {opening_style(seed)}\n"
        + (f"TONE (requested by the user, takes priority): {t}\n" if t else "")
    )


def _tail(prompt, instructions, alternative_of, part, current):
    """User instructions, 'different version' request and output format."""
    if instructions:
        prompt += f"\nADDITIONAL INSTRUCTIONS FROM THE USER:\n{instructions}\n"
    if alternative_of:
        prompt += (
            "\nWrite a clearly DIFFERENT version from the previous draft below: a different "
            "subject line, a different opening and a different angle on the same service.\n"
            f"Previous subject: {alternative_of.get('subject', '')}\n"
            f"Previous body:\n{alternative_of.get('body', '')}\n"
        )
    prompt += part_instructions(part, current)
    if part != "subject":
        prompt += '\nReturn ONLY valid JSON, no code fences:\n{"subject": "...", "body": "..."}\n'
    return prompt


def generate_email(client, lead, template=None, sender_name="", *, identity=None,
                   recipient_type=None, proposal=None, proposal_lines=None,
                   prospect_fit="uncertain", history=None, alternative_of=None,
                   instructions="", max_words=170, tone="", part="all", current=None):
    """
    Returns (subject, body). body = greeting + AI text + signature.

    `template` and `sender_name` are kept for backward compatibility: when
    no proposal is given, the filled-in template is offered as a reference.
    part="subject" / "body" regenerates only that part; the other one is
    taken unchanged from `current`.
    """
    ident = dict(identity or _default_identity())
    if sender_name:
        ident["name"] = str(sender_name).strip()
    rtype = recipient_strategy.normalize_type(recipient_type) or "general"

    prompt = build_prompt(lead, ident, rtype, proposal, proposal_lines, prospect_fit,
                          history, alternative_of, instructions, max_words, tone, part, current)
    if template and not proposal:
        prompt += ("\nReference template (adapt freely, it is already filled in):\n"
                   f"{render_template(template, lead, ident['name'])}\n")
    return finish(client, prompt, recipient_name(lead), ident, part, current)


def finish(client, prompt, name, identity, part="all", current=None):
    """Call the AI, then force the greeting and add the signature."""
    data = parse_json_object(client.generate(prompt))

    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "").strip()
    if part == "subject":
        if not subject:
            raise ValueError(f"AI response is missing 'subject'.\nResponse:\n{data}")
        return subject, (current or {}).get("body", "")
    if part == "body":
        subject = (current or {}).get("subject", "") or subject
    if not subject:
        raise ValueError(f"AI response is missing 'subject'.\nResponse:\n{data}")
    if not body:
        raise ValueError(f"AI response is missing 'body'.\nResponse:\n{data}")

    body = strip_signature(body)
    body = apply_greeting(body, f"Hi {name},")
    body += build_signature(identity)
    return subject, body


# ============================================================
# WEBSITE-BASED SMART OUTREACH and MANUAL EMAIL GENERATOR
# ============================================================

def _service_section(service_id, general_text):
    block = service_knowledge.service_block(service_id) if service_id else None
    return block or general_text


def _common_rules(identity, max_words):
    company = identity.get("company") or "US Archit LLC"
    return f"""RULES:
- Address the recipient using the exact greeting added by Python.
  Never greet or address the sender.
- The sender is {identity.get('name', '')} of {company}. Never greet or address the sender.
- Plain text, no markdown, no emojis. Short paragraphs. At most one short list using "-".
- At most {max_words} words in the body.
- End with one clear, low-pressure call to action, for example inviting them to send project details,
  sketches, dimensions, PDFs or drawings so the team can review them and reply with an estimated cost
  and turnaround.
- Do NOT write a closing line, sign-off or signature (no "Looking forward to...", no "Best regards", no name).
  They are added automatically.
"""


def build_website_prompt(analysis, lead, identity, service_id, history=None, tone="", instructions="",
                         alternative_of=None, max_words=170, part="all", current=None, seed=""):
    """Build an email from the staged research and opportunity evidence."""
    company = identity.get("company") or "US Archit LLC"
    a = analysis or {}
    research = a.get("research") or a
    opportunities = a.get("opportunities") or {}
    assessment = a.get("prospect_assessment") or {}
    identity_facts = research.get("business_identity") or {}
    understanding = research.get("business_understanding") or {}
    digital = research.get("digital_presence") or {}
    research_evidence = research.get("evidence") or []
    decision_evidence = assessment.get("decision_evidence") or []
    evidence_items = research_evidence + decision_evidence
    evidence = "\n".join(
        f'- [{e.get("evidence_type", "unknown")}; {e.get("source", "source unknown")}] {e.get("finding", "")}'
        for e in evidence_items if isinstance(e, dict) and e.get("finding")
    ) or "- none"
    history = history or {"state": "new"}
    if history.get("state") == "previously_contacted":
        history_text = ("We emailed this address before. You may say we reached out previously. Never claim "
                        "they replied or that any conversation took place.")
    else:
        history_text = "First email to this address. Do not imply any previous contact or relationship."
    override = (a.get("manual_override") or a.get("override") or {})
    override_text = ""
    if override.get("decision") == "relevant":
        override_text = ("NOTE: a team member made the final suitability decision. Do not present that decision "
                         "as a verified fact or claim an unverified business need.\n")

    website_op = opportunities.get("website_digital") or {}
    automation_op = opportunities.get("automation") or {}
    selected = next((s for s in assessment.get("selected_services", [])
                     if str(s.get("service_id")) == str(service_id)), {})
    selected_opportunity_names = set(selected.get("supporting_opportunities") or [])
    relevant_opportunities = [
        item for section in (website_op, automation_op)
        for item in (section.get("opportunities") or [])
        if isinstance(item, dict) and item.get("opportunity") in selected_opportunity_names
    ]
    opportunity_lines = []
    for item in relevant_opportunities:
        opportunity_lines.append(f'- Potential opportunity: {item.get("opportunity", "")} — {item.get("basis", "")}')
        opportunity_lines.extend(
            f'  Evidence [{e.get("evidence_type", "unknown")}; {e.get("source", "source unknown")}]: {e.get("finding", "")}'
            for e in item.get("evidence", []) if isinstance(e, dict) and e.get("finding")
        )
    opportunity_text = "\n".join(opportunity_lines) or "- none identified"

    prompt = f"""TASK: OUTREACH_EMAIL (website-based)
You write one short, personalised B2B outreach email on behalf of {company} ({identity.get('website', '')}).
About {company}: {service_knowledge.company().get('summary', '')}

BUSINESS RESEARCH (distinguish facts from possibilities; do not turn unknowns into claims):
Company: {identity_facts.get('business_name') or lead.get('business_name', '')}
Website: {lead.get('website', '')}
Industry: {identity_facts.get('industry', '') or 'unknown'}
Description: {understanding.get('description', '') or 'unknown'}
Services: {', '.join(understanding.get('main_services', [])) or 'unknown'}
Target customers: {', '.join(understanding.get('target_customers', [])) or 'unknown'}
Website features: {', '.join(digital.get('website_features', [])) or 'unknown'}
Evidence (type and source included):
{evidence}
{override_text}
OPPORTUNITY EVIDENCE (possibilities must be framed as possibilities):
{opportunity_text}
WHY THE SELECTED SERVICE WAS CHOSEN: {selected.get('reason', '') or 'not stated'}

SERVICE TO OFFER (focus on this one; do not switch to another service):
{_service_section(service_id, "No specific service chosen: offer outsourced drafting and design support in general terms.")}

CONTACT HISTORY:
{history_text}


PERSONALISATION:
- Begin the email with exactly: Hi {recipient_name(lead)},
- This greeting is mandatory in the final body, including when regenerating only the body.
- Use the prospect's verified website information above to personalise
  the proposal. Refer to their actual services, customers, or project
  types when those details are available.
- Explain which US Archit service is relevant to their business and
  why it could be useful to their team.
- Describe practical benefits such as additional drafting capacity,
  support with permit drawings, structural documentation, CAD
  conversion, 3D renderings, BIM/Revit, shop drawings, or cost
  estimating, but only when relevant to the selected service.
- Make a specific proposal, not a generic list of every service.
- If the prospect offers similar services, present US Archit as a
  potential overflow, subcontracting, or white-label support partner.
- Never invent a project, business need, owner name, or website detail.
- If no verified owner/contact first name is present, address the company team (never "there").
- If the website analysis contains insufficient information, keep
  the proposal relevant but general.

{_common_rules(identity, max_words)}"""
    prompt += _style_block(tone, seed or lead.get("website"))
    return _tail(prompt, instructions, alternative_of, part, current)


MANUAL_PURPOSES = {
    "introduction": "Introduce US Archit and its services.",
    "outsourcing": "Offer outsourced drafting / design capacity for busy periods and upcoming projects.",
    "upcoming_projects": "Ask whether they have upcoming projects that need drawings, renderings or estimates.",
}


def build_manual_prompt(inputs, identity, service_id, tone="", purpose="introduction", instructions="",
                        alternative_of=None, max_words=150, part="all", current=None, seed=""):
    """General introduction when we only have an email address (and maybe a few details)."""
    company = identity.get("company") or "US Archit LLC"
    i = inputs or {}
    known = [f"Email address: {i.get('email', '')}"]
    for key, label in (("name", "Name"), ("company", "Company"), ("industry", "Industry"),
                       ("notes", "Other details from our team member")):
        if str(i.get(key) or "").strip():
            known.append(f"{label}: {str(i[key]).strip()}")

    prompt = f"""TASK: OUTREACH_EMAIL (general introduction)
You write one short, general B2B introduction email on behalf of {company} ({identity.get('website', '')}).
About {company}: {service_knowledge.company().get('summary', '')}
How we work: {service_knowledge.company().get('how_we_work', '')}

WHAT WE KNOW ABOUT THE RECIPIENT (nothing else is known):
{chr(10).join(known)}

IMPORTANT - THIS IS NOT A RESEARCHED OR QUALIFIED PROSPECT:
- We have NOT looked at their website, projects or business. Do not say or imply that we did.
- Do not claim to know their company, role, projects, needs, size or location unless stated above.
- Do not write "I noticed", "I saw", "I came across", "your website", "your recent project" or similar.
- Do not assume they need our services; offer them as something that may be useful.

PURPOSE: {MANUAL_PURPOSES.get(purpose, MANUAL_PURPOSES['introduction'])}

SERVICE FOCUS:
{_service_section(service_id, "No specific service chosen: briefly mention 2-3 of our main services (architectural drafting and permit drawings, structural drafting, 3D renderings, shop drawings, CAD conversion, cost estimating).")}

{_common_rules(identity, max_words)}"""
    prompt += _style_block(tone, seed or i.get("email"))
    return _tail(prompt, instructions, alternative_of, part, current)


def general_intro_email(name, identity, service_id=None):
    """No-AI fallback for the manual generator: a neutral introduction, nothing assumed."""
    c = service_knowledge.company()
    s = service_knowledge.get(service_id) if service_id else None
    subject = f"{s['category']} support from {identity.get('company') or 'US Archit LLC'}" if s else \
        f"Drafting and design support from {identity.get('company') or 'US Archit LLC'}"
    body = (f"Hi {name},\n\n{c.get('summary', '')}\n\n"
            + (f"{s['summary']}\n\n" if s else "")
            + "If you have a project coming up, feel free to send over any sketches, dimensions, PDFs or drawings. "
              "We'll review them and reply with an estimated cost and turnaround."
            + build_signature(identity))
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
    # Same closing and signature as every other email.
    return subject, strip_signature(body) + build_signature(ident)

"""
Legacy proposal knowledge and ONEXA intelligence service knowledge.

Three files are combined (none of them is duplicated):
* proposals/proposals.json          what each service is (category, subject, body)
* proposals/proposal_keywords.json  words a matching PROSPECT uses
* proposals/service_knowledge.json  who each service suits, cautions about
                                    claims, company facts and email rules

The proposal id is the service id everywhere (drafts store it as
proposal_id), so the website workflow, the manual email generator and the
bulk campaigns all talk about services the same way.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from proposal_engine import load_proposals

_DIR = Path(__file__).resolve().parent.parent / "proposals"
_ONEXA_FILE = "onexa_services.json"


def _read(name):
    try:
        return json.loads((_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _knowledge():
    return _read("service_knowledge.json")


def company():
    return _read(_ONEXA_FILE).get("company", {"name": "ONEXA", "summary": "ONEXA provides business technology and automation services."})


def email_rules():
    return list(company().get("email_rules", []))


@lru_cache(maxsize=1)
def intelligence_services():
    """ONEXA services for the staged business intelligence workflow only."""
    data = _read(_ONEXA_FILE)
    services = data.get("services", [])
    return [dict(item) for item in services if isinstance(item, dict)]


def _split_body(body):
    """(summary paragraph, deliverable bullet lines) from a proposal body."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", str(body or "")) if p.strip()]
    summary = paragraphs[0] if paragraphs else ""
    bullets = [re.sub(r"^[\-•*]\s*", "", line).strip()
               for line in str(body or "").splitlines() if re.match(r"^\s*[\-•*]", line)]
    return summary, bullets


def services():
    """Every service with its description, fit and cautions."""
    keywords = _read("proposal_keywords.json")
    extra = _knowledge().get("services", {})
    out = []
    try:
        proposals = load_proposals()
    except Exception:  # noqa: BLE001 - a broken file must not break the UI
        proposals = []
    for p in proposals:
        sid = str(p.get("id"))
        summary, bullets = _split_body(p.get("body"))
        k = extra.get(sid, {})
        out.append({
            "id": sid,
            "category": p.get("category", ""),
            "subject": p.get("subject", ""),
            "summary": summary,
            "deliverables": bullets,
            "prospect_types": k.get("prospect_types", []),
            "use_cases": k.get("use_cases", []),
            "cautions": k.get("cautions", []),
            "keywords": keywords.get(sid, []) if isinstance(keywords.get(sid), list) else [],
        })
    return out


def get(service_id):
    sid = str(service_id or "").strip()
    legacy = next((s for s in services() if s["id"] == sid), None)
    if legacy:
        return legacy
    item = next((s for s in intelligence_services() if s["id"] == sid), None)
    if not item:
        return None
    return {**item, "category": item["name"], "summary": item["description"],
            "prospect_types": item["opportunities"], "use_cases": item["use_cases"],
            "cautions": item.get("evidence_requirements", []), "deliverables": []}


def catalogue_text():
    """Compact list for the relevance prompt: id, name and who it suits."""
    lines = []
    for s in services():
        suits = ", ".join(s["prospect_types"][:4]) or ", ".join(s["keywords"][:4])
        lines.append(f"{s['id']}: {s['category']} (suits: {suits})")
    return "\n".join(lines)


def intelligence_catalogue_text():
    """Compact ONEXA service list for Prompt 3."""
    return "\n".join(
        f"{s['id']}: {s['name']} — {s['description']} Opportunities: "
        f"{'; '.join(s['opportunities'])}. Evidence requirements: "
        f"{'; '.join(s['evidence_requirements'])}"
        for s in intelligence_services()
    )


def service_block(service_id):
    """What the email may say about one service, including its cautions."""
    s = get(service_id)
    if not s:
        return None
    lines = [f"Service: {s['category']}", f"What it is: {s['summary']}"]
    if s["deliverables"]:
        lines.append("Deliverables you may mention (pick 1-3 that fit; rephrase):")
        lines += [f"- {b}" for b in s["deliverables"][:5]]
    if s["use_cases"]:
        lines.append("Typical use: " + "; ".join(s["use_cases"]))
    if s["cautions"]:
        lines.append("Cautions for this service: " + " ".join(s["cautions"]))
    return "\n".join(lines)


def public_list():
    """Services for intelligence UI plus legacy entries for saved-record compatibility."""
    onexa = [{"id": s["id"], "category": s["name"], "summary": s["description"],
              "prospect_types": s["opportunities"]} for s in intelligence_services()]
    legacy = [{"id": s["id"], "category": s["category"], "summary": s["summary"],
               "prospect_types": s["prospect_types"]} for s in services()]
    return onexa + legacy

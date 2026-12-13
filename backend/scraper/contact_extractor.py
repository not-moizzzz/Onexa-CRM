import html
import re
from urllib.parse import unquote

from bs4 import BeautifulSoup

# Also allow common obfuscations such as "name [at] domain [dot] com" and
# address characters encoded as HTML entities. These are transformations of
# displayed website content, not guessed addresses.
EMAIL = re.compile(r"(?<![A-Z0-9._%+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![A-Z0-9.-])", re.I)
OBFUSCATED_EMAIL = re.compile(
    r"(?<![A-Z0-9._%+-])([A-Z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\s+at\s+)\s*"
    r"([A-Z0-9.-]+)\s*(?:\[dot\]|\(dot\)|\s+dot\s+)\s*([A-Z]{2,})(?![A-Z0-9.-])",
    re.I,
)
PHONE = re.compile(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]\d{4}")
# Containers whose addresses are page furniture (credits, copyright) rather than
# the business's contact details.
FOOTER_HINT = re.compile(r"footer|copyright|colophon|credits?|site-info|bottom-bar", re.I)
# Separators between unrelated phrases in one line ("Site by X | Call us ...").
_CLAUSE_SPLIT = re.compile(r"[|•·\n;]| - | – | — ")


def _in_footer(tag):
    node = tag
    while node is not None and getattr(node, "name", None) not in (None, "[document]"):
        if node.name == "footer":
            return True
        marker = " ".join(list(node.get("class") or []) + [str(node.get("id") or "")])
        if marker.strip() and FOOTER_HINT.search(marker):
            return True
        node = node.parent
    return False


def _text_before(block, needle):
    """The clause of `block` text that immediately precedes `needle`."""
    text = re.sub(r"\s+", " ", block.get_text(" ", strip=True)) if block is not None else ""
    index = text.lower().find(needle.lower()) if needle else -1
    if index < 0:
        return ""
    before = text[max(0, index - 80):index]
    return _CLAUSE_SPLIT.split(before)[-1].strip()[-60:]


def _context(soup, html_text, emails, mailto_anchors):
    """Where each address appears: mailto link, footer, the words just before it,
    and its first position in the page (document order, not alphabetical)."""
    lowered = html_text.lower()
    found = {}
    for email in emails:
        position = lowered.find(email)
        found[email] = {"mailto": False, "footer": False, "before": "",
                        "position": position if position >= 0 else len(lowered) + len(found)}
    for address, anchor in mailto_anchors:
        item = found.get(address)
        if item is None:
            continue
        item["mailto"] = True
        item["footer"] = item["footer"] or _in_footer(anchor)
        if not item["before"]:
            label = anchor.get_text(" ", strip=True) or address
            item["before"] = _text_before(anchor.parent, label)
    for email, item in found.items():
        if item["before"] and item["mailto"]:
            continue
        for node in soup.find_all(string=re.compile(re.escape(email), re.I), limit=3):
            parent = node.parent
            if parent is None or parent.name in ("script", "style"):
                continue
            item["footer"] = item["footer"] or _in_footer(parent)
            item["before"] = item["before"] or _text_before(parent, email)
            break
    return found


def extract(html_content):
    soup = BeautifulSoup(html_content or "", "html.parser")
    visible_text = soup.get_text(" ", strip=True)
    # Some websites render contact info in attributes or JSON-LD rather than
    # visible text. Inspect relevant HTML attributes and raw JSON-LD too.
    sources = [visible_text, html.unescape(html_content or "")]
    for tag in soup.find_all(True):
        for attr in ("content", "data-email", "href", "aria-label", "title"):
            value = tag.get(attr)
            if isinstance(value, str):
                sources.append(unquote(html.unescape(value)))

    found = set()
    for source in sources:
        found.update(EMAIL.findall(source))
        found.update(f"{name}@{domain}.{tld}" for name, domain, tld in OBFUSCATED_EMAIL.findall(source))

    mailto = []
    mailto_anchors = []
    for anchor in soup.find_all("a", href=True):
        href = unquote(html.unescape(str(anchor.get("href") or ""))).strip()
        if href.lower().startswith("mailto:"):
            address = unquote(href[7:].split("?", 1)[0].strip())
            if address:
                mailto.append(address)
                mailto_anchors.append((address.strip().lower(), anchor))
    found.update(mailto)
    emails = sorted({email.strip().lower() for email in found if email.strip()})
    return {
        # Sorted for a stable list; use "email_context" for order and placement.
        "emails": emails,
        "email_context": _context(soup, html.unescape(html_content or ""), emails[:50], mailto_anchors),
        "phones": sorted(set(PHONE.findall(visible_text))),
        "text": visible_text[:12000],
    }

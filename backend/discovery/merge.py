"""Unified business records and duplicate merging.

Two records are merged only when the evidence says they are the same
business at the same place (AUD-03: evidence-based, conservative):

* they share a provider record id, or
* they have the same *core* name (names equal after dropping generic words
  such as "clinic", "LLC", "the") or a near-identical spelling, are close
  together, and nothing contradicts the match, or
* their names only overlap (e.g. "Dental Clinic" / "Smile Dental Clinic") and
  an independent identifier corroborates it: the same phone number, the same
  website domain, or the same street address.

Contradicting evidence always keeps records apart: different phone numbers,
different website domains, different business email domains, or different
house numbers. Distance alone never merges two different names, and when the
evidence is unclear records stay separate.

Website, email or brand name alone never merge records, so separate branches
of one chain (two KFCs in Lahore) stay separate. Two different ids from the
*same* provider are never merged either: a provider that lists two places has
told us they are two places.
"""

import re
from difflib import SequenceMatcher

from discovery.geo import haversine_m

# Field priority when sources disagree: first non-empty wins.
SOURCE_PRIORITY = ("Foursquare", "Overture Maps", "OpenStreetMap")
MERGE_FIELDS = (
    "business_name", "address", "street", "city", "county", "state", "country", "zip_code",
    "latitude", "longitude", "industry", "website", "email", "phone", "description",
)
NEAR_M = 60          # same name within this distance => same place
ADDRESS_NEAR_M = 250  # same name + same street address/phone within this distance
_STOP = {"the", "and", "of", "co", "company", "ltd", "llc", "inc", "pvt", "private", "limited", "restaurant", "branch"}


# Generic words that describe the kind of place rather than which business it is.
_GENERIC = {"clinic", "center", "centre", "studio", "shop", "store", "office", "practice", "services", "service",
            "group", "corp", "corporation", "location", "outlet", "cafe", "salon", "the", "and"}
# Website hosts that are listings or profiles, not the business's own site.
_PROFILE_HOSTS = {"facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com", "yelp.com",
                  "tripadvisor.com", "foursquare.com", "google.com", "goo.gl", "maps.app.goo.gl", "linktr.ee",
                  "tiktok.com", "youtube.com", "wa.me", "whatsapp.com"}
_GENERIC_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
                 "icloud.com", "aol.com", "protonmail.com", "proton.me", "msn.com", "ymail.com"}


def _tokens(name):
    words = re.findall(r"[a-z0-9]+", str(name or "").casefold())
    return [w for w in words if w not in _STOP] or words


def _core(name):
    tokens = _tokens(name)
    core = [w for w in tokens if w not in _GENERIC]
    return core or tokens


def name_key(name):
    return " ".join(_tokens(name))


def name_relation(a, b):
    """"same" (same core name or near-identical spelling), "similar" (names
    overlap but differ in a distinctive word), or "" (different names)."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return ""
    ca, cb = _core(a), _core(b)
    if ca == cb:
        return "same"
    ja, jb = "".join(ca), "".join(cb)
    if len(ja) >= 5 and SequenceMatcher(None, ja, jb).ratio() >= 0.92:
        return "same"  # a typo or spacing difference ("Acme Dentl", "Acme-Dental")
    sa, sb = set(ta), set(tb)
    smaller = min(len(sa), len(sb))
    if smaller and len(sa & sb) / smaller >= 0.8 and len(sa & sb) >= 1:
        return "similar"
    if SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio() >= 0.88:
        return "similar"
    return ""


def names_match(a, b):
    """Backward-compatible: True when the names are the same or similar."""
    return bool(name_relation(a, b))


def _street_key(record):
    raw = record.get("street") or str(record.get("address") or "").split(",")[0]
    return " ".join(re.findall(r"[a-z0-9]+", str(raw).casefold()))


def _house_number(record):
    match = re.match(r"\s*(\d+[a-z]?)\b", _street_key(record))
    return match.group(1) if match else ""


def _phone_key(record):
    digits = re.sub(r"\D+", "", str(record.get("phone") or ""))
    return digits[-9:] if len(digits) >= 7 else ""


def _site_key(record):
    raw = str(record.get("website") or "").strip().lower()
    if not raw:
        return ""
    host = re.sub(r"^[a-z]+://", "", raw).split("/", 1)[0].split(":", 1)[0].removeprefix("www.")
    labels = [label for label in host.split(".") if label]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "net", "org"}:
        base = ".".join(labels[-3:])
    else:
        base = ".".join(labels[-2:])
    return "" if base in _PROFILE_HOSTS else base


def _mail_domain(record):
    email = str(record.get("email") or "").strip().lower()
    domain = email.rsplit("@", 1)[1] if "@" in email else ""
    return "" if domain in _GENERIC_MAIL else domain


def _coords(record):
    try:
        lat, lon = float(record.get("latitude")), float(record.get("longitude"))
    except (TypeError, ValueError):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0):
        return lat, lon
    return None


def _provider_of(provider_id):
    return str(provider_id).split(":", 1)[0]


def _full_address(record):
    return " ".join(re.findall(r"[a-z0-9]+", str(record.get("address") or "").casefold()))


def evidence(a, b):
    """Corroborating and contradicting identifiers shared by two records."""
    agree, conflict = [], []
    for label, key in (("phone", _phone_key), ("website domain", _site_key), ("email domain", _mail_domain)):
        va, vb = key(a), key(b)
        if va and vb:
            (agree if va == vb else conflict).append(label)
    street_a, street_b = _street_key(a), _street_key(b)
    if street_a and street_a == street_b and any(ch.isdigit() for ch in street_a):
        agree.append("street address")
    house_a, house_b = _house_number(a), _house_number(b)
    if house_a and house_b and house_a != house_b:
        conflict.append("house number")
    return agree, conflict


def same_place(a, b):
    """True only when the evidence says a and b are one business at one place."""
    relation = name_relation(a.get("business_name"), b.get("business_name"))
    if not relation:
        return False
    agree, conflict = evidence(a, b)
    if conflict:
        return False  # contradicting identifiers: never merge
    ca, cb = _coords(a), _coords(b)
    if ca and cb:
        distance = haversine_m(ca[0], ca[1], cb[0], cb[1])
        if relation == "same":
            return distance <= NEAR_M or (distance <= ADDRESS_NEAR_M and bool(agree))
        # Overlapping but different names need an independent identifier.
        return distance <= ADDRESS_NEAR_M and bool(agree)
    full_a, full_b = _full_address(a), _full_address(b)
    same_address = bool(full_a) and full_a == full_b and (len(full_a) > 12 or "street address" in agree)
    if relation == "same":
        return same_address or ("phone" in agree and not (ca or cb))
    return same_address and bool(set(agree) & {"phone", "website domain"})


class _Cluster:
    __slots__ = ("records", "ids", "providers_ids")

    def __init__(self, record):
        self.records = [record]
        self.ids = {record["provider_id"]} if record.get("provider_id") else set()
        self.providers_ids = {}
        for pid in self.ids:
            self.providers_ids.setdefault(_provider_of(pid), set()).add(pid)

    def conflicts(self, other):
        """True if the clusters hold different ids from the same provider."""
        for provider, ids in other.providers_ids.items():
            mine = self.providers_ids.get(provider)
            if mine and not (mine & ids):
                return True
        return False

    def absorb(self, other):
        self.records.extend(other.records)
        self.ids |= other.ids
        for provider, ids in other.providers_ids.items():
            self.providers_ids.setdefault(provider, set()).update(ids)


def _cell(record, size=0.004):
    c = _coords(record)
    return (int(c[0] // size), int(c[1] // size)) if c else None


def merge_records(records):
    """Return (merged_records, duplicates_removed)."""
    clusters = []
    by_id = {}
    by_cell = {}
    no_coords = []

    for record in records:
        if not str(record.get("business_name") or "").strip():
            # A record without a name still is a business the source returned;
            # keep it under a placeholder rather than dropping it.
            record = {**record, "business_name": record.get("business_name") or "(unnamed business)"}
        pid = record.get("provider_id")
        if pid and pid in by_id:
            by_id[pid].absorb(_Cluster(record))
            continue
        candidate = _Cluster(record)
        target = None
        cell = _cell(record)
        neighbours = []
        if cell:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbours.extend(by_cell.get((cell[0] + dx, cell[1] + dy), []))
            if len(no_coords) < 4000:
                neighbours.extend(no_coords)
        else:
            neighbours = no_coords + [c for bucket in by_cell.values() for c in bucket] if len(clusters) < 4000 else no_coords
        for existing in neighbours:
            if existing.conflicts(candidate):
                continue
            # Match one record and contradict none: a cluster never gains a
            # record that disagrees with any of its members.
            if any(same_place(record, other) for other in existing.records) and \
                    not any(evidence(record, other)[1] for other in existing.records):
                target = existing
                break
        if target is None:
            clusters.append(candidate)
            target = candidate
            if cell:
                by_cell.setdefault(cell, []).append(candidate)
            else:
                no_coords.append(candidate)
        else:
            target.absorb(candidate)
        for i in target.ids:
            by_id[i] = target

    merged = [_combine(cluster.records) for cluster in clusters]
    return merged, len(records) - len(merged)


def _priority(record):
    source = record.get("source") or ""
    return SOURCE_PRIORITY.index(source) if source in SOURCE_PRIORITY else len(SOURCE_PRIORITY)


def _combine(records):
    ordered = sorted(records, key=_priority)
    result = dict(ordered[0])
    field_sources = {}
    for field in MERGE_FIELDS:
        for record in ordered:
            value = record.get(field)
            if value not in (None, "", [], {}):
                result[field] = value
                field_sources[field] = record.get("source") or "unknown"
                break
    sources, provider_ids, metadata = [], [], {}
    for record in ordered:
        source = record.get("source") or "unknown"
        if source not in sources:
            sources.append(source)
        pid = record.get("provider_id")
        if pid and pid not in provider_ids:
            provider_ids.append(pid)
        metadata.setdefault(source, []).append(record.get("source_metadata") or {})
    result["source"] = ", ".join(sources)
    result["sources"] = sources
    result["provider_ids"] = provider_ids
    result["provider_id"] = provider_ids[0] if provider_ids else ""
    result["field_sources"] = field_sources
    result["source_metadata_by_source"] = metadata
    result.pop("source_metadata", None)
    return result

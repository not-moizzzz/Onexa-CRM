"""Persistence for multi-source business discovery.

A discovered business is matched to its existing row (by provider record id,
or for older rows by name + address) and updated in place, so searching
again never creates duplicates. Matching is used only to reuse a row; it
never removes a business from the current results. Status, contact history
and campaign fields of an existing row are never changed here.
"""

import json
import re
import sqlite3

from database.db import FIELDS, con, init_db
from utils.helpers import now_iso

# Fields discovery may fill when the stored value is empty. Contact fields are
# included (a source may supply a phone/website that was missing) but an
# existing non-empty value is never overwritten.
FILL_IF_EMPTY = ("business_name", "website", "industry", "description", "email", "phone", "address",
                 "street", "city", "county", "state", "country", "zip_code", "services")
# Discovery metadata that is refreshed on every search.
ALWAYS_UPDATE = ("latitude", "longitude", "sources", "provider_ids", "field_sources")

CONTACT_STATUSES = ("SENT",)


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").casefold()))


def _json(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else (value or "")


def _find_existing(c, record):
    ids = [pid for pid in record.get("provider_ids") or [] if pid]
    if ids:
        q = ",".join("?" for _ in ids)
        row = c.execute(f"SELECT lead_id FROM lead_provider_ids WHERE provider_id IN ({q}) LIMIT 1", ids).fetchone()
        if row and c.execute("SELECT 1 FROM leads WHERE id = ?", (row[0],)).fetchone():
            return row[0]
        # Older Foursquare-only rows: match on fsq place id stored nowhere, so
        # fall back to name + address for rows without provider ids.
    name, address = _norm(record.get("business_name")), _norm(record.get("address"))
    if name and address and len(address) > 6:
        for row in c.execute(
            "SELECT id, business_name, address FROM leads "
            "WHERE lower(trim(business_name)) = lower(trim(?)) AND COALESCE(provider_ids, '') IN ('', '[]')",
            (record.get("business_name") or "",),
        ):
            if _norm(row[2]) == address:
                return row[0]
    return _find_same_place(c, record, ids)


def _find_same_place(c, record, ids):
    """A stored business the evidence says is this one (AUD-03 B6).

    Used when no provider id matches, e.g. a source now lists the business
    under a new record id. The rules are those of discovery.merge.same_place
    (same name, same place, nothing contradicting), so a discarded business
    found again through a different record is matched to its existing row
    and stays discarded instead of coming back as a new lead. A stored row
    holding a different id from the same provider is a different place.
    """
    from discovery.merge import _provider_of, evidence, same_place

    name = str(record.get("business_name") or "").strip()
    if not name:
        return None
    try:
        lat, lon = float(record.get("latitude")), float(record.get("longitude"))
    except (TypeError, ValueError):
        lat = lon = None
    columns = "id, business_name, address, street, phone, website, email, latitude, longitude, provider_ids"
    if lat is not None:
        rows = c.execute(
            f"SELECT {columns} FROM leads WHERE latitude IS NOT NULL AND latitude != '' "
            "AND CAST(latitude AS REAL) BETWEEN ? AND ? AND CAST(longitude AS REAL) BETWEEN ? AND ? "
            "ORDER BY id LIMIT 500",
            (lat - 0.003, lat + 0.003, lon - 0.004, lon + 0.004),
        ).fetchall()
    else:
        rows = []
    rows += c.execute(
        f"SELECT {columns} FROM leads WHERE lower(trim(business_name)) = lower(trim(?)) ORDER BY id LIMIT 200",
        (name,),
    ).fetchall()
    mine = {_provider_of(pid): pid for pid in ids}
    seen = set()
    for row in rows:
        if row[0] in seen:
            continue
        seen.add(row[0])
        stored = dict(zip(("id", "business_name", "address", "street", "phone", "website", "email",
                           "latitude", "longitude"), row[:9]))
        try:
            stored_ids = json.loads(row[9] or "[]")
        except ValueError:
            stored_ids = []
        if any(mine.get(_provider_of(pid)) not in (None, pid) for pid in stored_ids):
            continue  # the same provider lists them as two places
        if same_place(record, stored) and not evidence(record, stored)[1]:
            return row[0]
    return None


def _site_key(url):
    return str(url or "").strip().lower().rstrip("/").split("://", 1)[-1]


def _website_status_update(row, record, filled_website):
    """New website_status for an existing row, or None to leave it unchanged.

    A status observed during discovery applies only to the URL it checked, and
    goes through merge_website_status, so a timeout or failed probe never
    replaces a confirmed website or a confirmed absence.
    """
    from leads.discovery import merge_website_status

    observed = record.get("website_status")
    if not observed:
        return None
    saved_url = filled_website or row.get("website")
    if record.get("website") and _site_key(record.get("website")) != _site_key(saved_url):
        return None  # the probe checked a different URL from the one saved
    if not record.get("website"):
        return None  # nothing was checked
    kept = merge_website_status(row.get("website_status"), observed)
    current = merge_website_status(row.get("website_status"), "unknown")
    return kept if kept != current else None


def upsert_discovered(records, search_batch):
    """Save/refresh discovered businesses. Returns {index: (lead_id, existed_before)}."""
    init_db()
    out = {}
    now = now_iso()
    with con() as c:
        c.row_factory = sqlite3.Row
        for index, record in enumerate(records):
            lead_id = _find_existing(c, record)
            if lead_id is not None:
                row = dict(c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())
                updates = {}
                for field in FILL_IF_EMPTY:
                    value = record.get(field)
                    if value not in (None, "") and str(row.get(field) or "").strip() == "":
                        updates[field] = value
                for field in ALWAYS_UPDATE:
                    if record.get(field) not in (None, "", [], {}):
                        updates[field] = _json(record.get(field))
                status = _website_status_update(row, record, updates.get("website"))
                if status is not None:
                    updates["website_status"] = status
                # Keep the union of provider ids already stored for this row.
                try:
                    stored = json.loads(row.get("provider_ids") or "[]")
                except ValueError:
                    stored = []
                merged_ids = list(dict.fromkeys(list(stored) + list(record.get("provider_ids") or [])))
                updates["provider_ids"] = json.dumps(merged_ids)
                updates["last_discovered_at"] = now
                updates["first_discovered_at"] = row.get("first_discovered_at") or row.get("created_at") or now
                updates["discovery_count"] = str(int(row.get("discovery_count") or 1) + 1)
                updates["search_batch"] = str(search_batch)
                updates["updated_at"] = now
                cols = ", ".join(f"{k} = ?" for k in updates)
                c.execute(f"UPDATE leads SET {cols} WHERE id = ?", list(updates.values()) + [lead_id])
                existed = True
            else:
                values = {field: "" for field in FIELDS}
                for field in FIELDS:
                    if field in record and record[field] is not None:
                        values[field] = _json(record[field])
                values.update({
                    "lead_status": "NEW", "email_status": "UNKNOWN", "email_sent": 0, "lead_score": 0,
                    "created_at": now, "updated_at": now, "first_discovered_at": now,
                    "last_discovered_at": now, "discovery_count": "1", "search_batch": str(search_batch),
                    "provider_ids": json.dumps(record.get("provider_ids") or []),
                })
                cols = ",".join(values)
                cur = c.execute(f"INSERT INTO leads ({cols}) VALUES ({','.join('?' for _ in values)})",
                                list(values.values()))
                lead_id = cur.lastrowid
                existed = False
            for pid in record.get("provider_ids") or []:
                c.execute("INSERT OR REPLACE INTO lead_provider_ids (provider_id, lead_id) VALUES (?, ?)",
                          (pid, lead_id))
            out[index] = (lead_id, existed)
        c.commit()
    return out


def history_for(lead_ids):
    """Informational contact/campaign history per lead id (never used to filter)."""
    ids = [int(i) for i in lead_ids if i is not None]
    result = {i: {"contacted": False, "last_contacted_at": "", "campaigns": []} for i in ids}
    if not ids:
        return result
    with con() as c:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            q = ",".join("?" for _ in chunk)
            for lead_id, sent, sent_at, campaign in c.execute(
                f"SELECT id, COALESCE(email_sent, 0), COALESCE(sent_at, ''), COALESCE(campaign_id, '') FROM leads WHERE id IN ({q})",
                chunk,
            ):
                info = result[lead_id]
                if int(sent or 0) == 1:
                    info["contacted"] = True
                    info["last_contacted_at"] = max(info["last_contacted_at"], sent_at or "")
                if campaign and campaign not in info["campaigns"]:
                    info["campaigns"].append(campaign)
            for table, query in (
                ("email_log", f"SELECT lead_id, campaign_id, status, created_at FROM email_log WHERE lead_id IN ({q})"),
                ("email_drafts", f"SELECT lead_id, campaign_id, status, COALESCE(sent_at, updated_at, created_at) FROM email_drafts WHERE lead_id IN ({q})"),
            ):
                try:
                    rows = c.execute(query, chunk).fetchall()
                except sqlite3.Error:
                    continue  # table not created yet in this database
                for lead_id, campaign, status, at in rows:
                    info = result.get(lead_id)
                    if info is None:
                        continue
                    if campaign and campaign not in info["campaigns"]:
                        info["campaigns"].append(campaign)
                    if str(status or "").upper() in CONTACT_STATUSES:
                        info["contacted"] = True
                        info["last_contacted_at"] = max(info["last_contacted_at"], str(at or ""))
    return result


def known_provider_ids(provider_ids):
    """{provider_id: lead_id} for ids already stored (used for early results)."""
    ids = list(dict.fromkeys(p for p in provider_ids if p))
    found = {}
    if not ids:
        return found
    init_db()
    with con() as c:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            q = ",".join("?" for _ in chunk)
            for pid, lead_id in c.execute(f"SELECT provider_id, lead_id FROM lead_provider_ids WHERE provider_id IN ({q})", chunk):
                found[pid] = lead_id
    return found

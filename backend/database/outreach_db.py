"""
Tables for the review-before-send workflow, sending accounts, suppression
list and app settings. Lives in the same SQLite file as the leads.

Tables (created automatically, existing data is never changed):
    email_drafts     one generated email per lead, reviewed before sending
    suppression      addresses / @domains that must never be emailed
    sender_accounts  SMTP accounts (passwords encrypted, see utils/secret_box)
    sender_events    connection tests, sends and errors per account
    app_settings     key/value settings edited on the Settings page
"""

import json
import sqlite3

from database.db import con, init_db, init_email_log
from utils.helpers import now_iso

# Draft states
DRAFT = "DRAFT"                      # created, but generation failed / empty
AWAITING_REVIEW = "AWAITING_REVIEW"  # generated, waiting for the user
APPROVED = "APPROVED"                # user approved, can be sent
SENDING = "SENDING"                  # claimed by a send job
SENT = "SENT"                        # SMTP server accepted the message
FAILED = "FAILED"                    # SMTP / generation error
CANCELLED = "CANCELLED"              # user cancelled

ACTIVE_STATES = (DRAFT, AWAITING_REVIEW, APPROVED, SENDING)
EDITABLE_STATES = (DRAFT, AWAITING_REVIEW, APPROVED)
ALL_STATES = (DRAFT, AWAITING_REVIEW, APPROVED, SENDING, SENT, FAILED, CANCELLED)

_ready = set()


def init_outreach():
    from database.db import DB

    if str(DB) in _ready:
        return
    init_db()
    init_email_log()
    with con() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS email_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER,
                recipient_email TEXT,
                recipient_name TEXT,
                business_name TEXT,
                website TEXT,
                recipient_type TEXT,
                proposal_id TEXT,
                proposal_category TEXT,
                sender_account_id INTEGER,
                generated_subject TEXT,
                generated_body TEXT,
                subject TEXT,
                body TEXT,
                status TEXT,
                source TEXT,
                variant INTEGER DEFAULT 1,
                edited INTEGER DEFAULT 0,
                allow_repeat INTEGER DEFAULT 0,
                context TEXT,
                error TEXT,
                message_id TEXT,
                campaign_id TEXT,
                created_at TEXT,
                updated_at TEXT,
                approved_at TEXT,
                sent_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_drafts_status ON email_drafts(status);
            CREATE INDEX IF NOT EXISTS ix_drafts_lead ON email_drafts(lead_id);

            CREATE TABLE IF NOT EXISTS suppression (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                value TEXT UNIQUE,
                reason TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sender_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT,
                source TEXT,
                provider TEXT,
                from_name TEXT,
                from_email TEXT,
                smtp_host TEXT,
                smtp_port INTEGER,
                security TEXT,
                username TEXT,
                password_enc TEXT,
                account_age TEXT,
                is_active INTEGER DEFAULT 1,
                is_default INTEGER DEFAULT 0,
                daily_limit INTEGER,
                min_delay_seconds INTEGER,
                warmup_enabled INTEGER DEFAULT 0,
                warmup_start_date TEXT,
                warmup_start_limit INTEGER,
                warmup_daily_increase INTEGER,
                dkim_selector TEXT,
                last_test_at TEXT,
                last_test_ok INTEGER,
                last_test_error TEXT,
                cooldown_until TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sender_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER,
                kind TEXT,
                status TEXT,
                detail TEXT,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_events_account ON sender_events(account_id, created_at);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TEXT
            );

            -- Name, type and proposal of a campaign. Its emails are the rows
            -- of email_drafts / email_log with the same campaign_id.
            CREATE TABLE IF NOT EXISTS campaigns (
                id TEXT PRIMARY KEY,
                name TEXT,
                kind TEXT,
                proposal_id TEXT,
                proposal_category TEXT,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_drafts_campaign ON email_drafts(campaign_id);
            """
        )
        # A send job that died mid-send leaves drafts in SENDING. We cannot
        # know whether the SMTP server accepted them, so never auto-retry.
        c.execute(
            "UPDATE email_drafts SET status = ?, error = ?, updated_at = ? WHERE status = ?",
            (FAILED, "Sending was interrupted (backend restarted). Check your mailbox's "
                     "Sent folder before sending this again.", now_iso(), SENDING),
        )
        c.commit()
    _ready.add(str(DB))


def _rows(sql, params=()):
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _exec(sql, params=()):
    init_outreach()
    with con() as c:
        cur = c.execute(sql, params)
        c.commit()
        return cur


# ============================================================
# DRAFTS
# ============================================================

def _decode_draft(d):
    if d is None:
        return None
    try:
        d["context"] = json.loads(d.get("context") or "{}")
    except (TypeError, ValueError):
        d["context"] = {}
    return d


def create_draft(data):
    now = now_iso()
    data = dict(data)
    data.setdefault("status", AWAITING_REVIEW)
    data["created_at"] = data["updated_at"] = now
    if isinstance(data.get("context"), (dict, list)):
        data["context"] = json.dumps(data["context"], ensure_ascii=False)
    cols = ",".join(data)
    cur = _exec(
        f"INSERT INTO email_drafts ({cols}) VALUES ({','.join('?' for _ in data)})",
        tuple(data.values()),
    )
    return get_draft(cur.lastrowid)


def get_draft(draft_id):
    r = _rows("SELECT * FROM email_drafts WHERE id = ?", (int(draft_id),))
    return _decode_draft(r[0]) if r else None


def list_drafts(statuses=None, limit=500, campaign_id=None):
    where, params = [], []
    if statuses:
        where.append(f"status IN ({','.join('?' for _ in statuses)})")
        params += list(statuses)
    if campaign_id:
        where.append("campaign_id = ?")
        params.append(campaign_id)
    sql = "SELECT * FROM email_drafts" + (f" WHERE {' AND '.join(where)}" if where else "")
    rows = _rows(sql + " ORDER BY id DESC LIMIT ?", (*params, int(limit)))
    return [_decode_draft(r) for r in rows]


def active_draft_for_lead(lead_id):
    marks = ",".join("?" for _ in ACTIVE_STATES)
    r = _rows(
        f"SELECT * FROM email_drafts WHERE lead_id = ? AND status IN ({marks}) ORDER BY id DESC LIMIT 1",
        (int(lead_id), *ACTIVE_STATES),
    )
    return _decode_draft(r[0]) if r else None


def update_draft(draft_id, fields, only_if_status=None):
    """
    Update a draft. With only_if_status, the update only happens when the
    draft is currently in one of those states (atomic check). Returns True
    when a row was changed.
    """
    fields = dict(fields)
    if isinstance(fields.get("context"), (dict, list)):
        fields["context"] = json.dumps(fields["context"], ensure_ascii=False)
    fields["updated_at"] = now_iso()
    sets = ",".join(f"{k} = ?" for k in fields)
    params = list(fields.values()) + [int(draft_id)]
    sql = f"UPDATE email_drafts SET {sets} WHERE id = ?"
    if only_if_status:
        sql += f" AND status IN ({','.join('?' for _ in only_if_status)})"
        params += list(only_if_status)
    return _exec(sql, params).rowcount > 0


def draft_counts():
    out = {s: 0 for s in ALL_STATES}
    for r in _rows("SELECT status, COUNT(*) AS n FROM email_drafts GROUP BY status"):
        out[r["status"]] = r["n"]
    return out


# ============================================================
# CAMPAIGNS
# ============================================================

# kind: bulk (Campaigns page) | website | manual. The two manual workflows
# each collect their emails in one standing campaign.
STANDING_CAMPAIGNS = {
    "website": ("WEBSITE-OUTREACH", "Website-Based Smart Outreach"),
    "manual": ("MANUAL-EMAILS", "Manual Email Generator"),
}


def create_campaign(name, kind="bulk", proposal_id="", proposal_category=""):
    from database.db import campaign_exists
    from utils.helpers import campaign_id as new_campaign_id

    cid = base = new_campaign_id()
    n = 2
    while get_campaign(cid) or campaign_exists(cid):
        cid = f"{base}-{n}"
        n += 1
    _exec(
        "INSERT INTO campaigns (id, name, kind, proposal_id, proposal_category, created_at) VALUES (?,?,?,?,?,?)",
        (cid, str(name or cid)[:120], kind, str(proposal_id or ""), proposal_category or "", now_iso()),
    )
    return get_campaign(cid)


def standing_campaign(kind):
    cid, name = STANDING_CAMPAIGNS[kind]
    _exec(
        "INSERT OR IGNORE INTO campaigns (id, name, kind, proposal_id, proposal_category, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (cid, name, kind, "", "", now_iso()),
    )
    return get_campaign(cid)


def get_campaign(cid):
    r = _rows("SELECT * FROM campaigns WHERE id = ?", (str(cid),))
    return r[0] if r else None


def campaign_overview():
    """
    Every campaign with its draft counts, newest first. Combines the
    campaigns table, the email log and campaigns recorded only on the leads
    table by older versions (see database.db.get_campaigns).
    """
    from database.db import get_campaigns

    out = {c["campaign_id"]: dict(c) for c in get_campaigns()}
    for c in _rows("SELECT * FROM campaigns"):
        row = out.setdefault(c["id"], {"campaign_id": c["id"], "started_at": c["created_at"], "sent": 0,
                                       "dry_run": 0, "failed": 0, "total": 0, "source": "campaigns"})
        row.update(name=c["name"], kind=c["kind"], proposal_id=c["proposal_id"],
                   proposal_category=c["proposal_category"], created_at=c["created_at"])
        if c["created_at"] and (not row.get("started_at") or c["created_at"] < row["started_at"]):
            row["started_at"] = c["created_at"]
    counts = _rows(
        "SELECT campaign_id, status, COUNT(*) AS n FROM email_drafts "
        "WHERE COALESCE(campaign_id, '') != '' GROUP BY campaign_id, status"
    )
    for r in counts:
        row = out.get(r["campaign_id"])
        if row is not None:
            row.setdefault("drafts", {})[r["status"]] = r["n"]
    for row in out.values():
        row.setdefault("name", row["campaign_id"])
        row.setdefault("kind", "bulk")
        row.setdefault("proposal_category", "")
        row.setdefault("drafts", {})
    return sorted(out.values(), key=lambda x: str(x.get("started_at") or ""), reverse=True)


# ============================================================
# CONTACT HISTORY (new vs previously contacted recipient)
# ============================================================

def contact_history(emails):
    """
    {email: {"state": "new" | "previously_contacted", "sent_count", "last_sent_at"}}

    Based on real records: successful sends in email_log and leads marked
    as emailed. Dry runs do not count.
    """
    emails = [str(e or "").strip().lower() for e in emails if e]
    out = {e: {"state": "new", "sent_count": 0, "last_sent_at": None} for e in emails}
    if not emails:
        return out
    marks = ",".join("?" for _ in emails)
    rows = _rows(
        f"""
        SELECT lower(trim(email)) AS e, COUNT(*) AS n, MAX(created_at) AS last
        FROM email_log WHERE status = 'SENT' AND lower(trim(email)) IN ({marks})
        GROUP BY lower(trim(email))
        """,
        emails,
    )
    rows += _rows(
        f"""
        SELECT lower(trim(email)) AS e, COUNT(*) AS n, MAX(sent_at) AS last
        FROM leads WHERE email_sent = 1 AND lower(trim(email)) IN ({marks})
        GROUP BY lower(trim(email))
        """,
        emails,
    )
    for r in rows:
        h = out[r["e"]]
        h["state"] = "previously_contacted"
        h["sent_count"] = max(h["sent_count"], r["n"])
        if r["last"] and (not h["last_sent_at"] or r["last"] > h["last_sent_at"]):
            h["last_sent_at"] = r["last"]
    return out


# ============================================================
# SUPPRESSION LIST
# ============================================================

def normalize_suppression(value):
    v = str(value or "").strip().lower()
    if v.startswith("@"):
        return v if "." in v[1:] else ""
    return v if "@" in v and "." in v.split("@", 1)[1] else ""


def add_suppression(value, reason=""):
    v = normalize_suppression(value)
    if not v:
        raise ValueError("Enter a full email address (name@company.com) or a domain starting with @ (@company.com).")
    _exec(
        "INSERT OR IGNORE INTO suppression (value, reason, created_at) VALUES (?,?,?)",
        (v, str(reason or "")[:300], now_iso()),
    )
    return v


def remove_suppression(value):
    return _exec("DELETE FROM suppression WHERE value = ?", (str(value).strip().lower(),)).rowcount > 0


def list_suppression():
    return _rows("SELECT value, reason, created_at FROM suppression ORDER BY created_at DESC")


def is_suppressed(email):
    """Returns the matching suppression entry, or None."""
    e = str(email or "").strip().lower()
    if "@" not in e:
        return None
    r = _rows(
        "SELECT value, reason FROM suppression WHERE value = ? OR value = ? LIMIT 1",
        (e, "@" + e.split("@", 1)[1]),
    )
    return r[0] if r else None


# ============================================================
# APP SETTINGS (raw key/value; see config/app_settings.py)
# ============================================================

def read_settings():
    out = {}
    for r in _rows("SELECT key, value FROM app_settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except (TypeError, ValueError):
            pass
    return out


def write_settings(values):
    now = now_iso()
    init_outreach()
    with con() as c:
        for k, v in values.items():
            c.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (k, json.dumps(v), now),
            )
        c.commit()


# ============================================================
# SENDER ACCOUNTS (raw rows; see mailer/accounts.py)
# ============================================================

def account_rows():
    return _rows("SELECT * FROM sender_accounts ORDER BY id")


def account_row(account_id):
    r = _rows("SELECT * FROM sender_accounts WHERE id = ?", (int(account_id),))
    return r[0] if r else None


def insert_account(data):
    now = now_iso()
    data = dict(data, created_at=now, updated_at=now)
    cur = _exec(
        f"INSERT INTO sender_accounts ({','.join(data)}) VALUES ({','.join('?' for _ in data)})",
        tuple(data.values()),
    )
    return cur.lastrowid


def update_account_row(account_id, fields):
    fields = dict(fields, updated_at=now_iso())
    _exec(
        f"UPDATE sender_accounts SET {','.join(f'{k} = ?' for k in fields)} WHERE id = ?",
        (*fields.values(), int(account_id)),
    )


def delete_account_row(account_id):
    _exec("DELETE FROM sender_accounts WHERE id = ?", (int(account_id),))


def clear_default_accounts():
    _exec("UPDATE sender_accounts SET is_default = 0")


def add_event(account_id, kind, status, detail=""):
    _exec(
        "INSERT INTO sender_events (account_id, kind, status, detail, created_at) VALUES (?,?,?,?,?)",
        (int(account_id), kind, status, str(detail or "")[:1000], now_iso()),
    )


def events(account_id, limit=50):
    return _rows(
        "SELECT kind, status, detail, created_at FROM sender_events WHERE account_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (int(account_id), int(limit)),
    )


def _account_match(account_id, include_legacy):
    # Sends made before sending accounts existed have no account id; they
    # went through the .env account.
    if include_legacy:
        return "(sender_account_id = ? OR sender_account_id IS NULL)"
    return "sender_account_id = ?"


def sent_since(account_id, since_iso, include_legacy=False):
    """Real messages sent by this account since a timestamp (sends + test emails)."""
    r = _rows(
        "SELECT COUNT(*) AS n FROM email_log WHERE status = 'SENT' "
        f"AND {_account_match(account_id, include_legacy)} AND created_at >= ?",
        (int(account_id), since_iso),
    )
    t = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE account_id = ? AND kind = 'test_email' "
        "AND status = 'ok' AND created_at >= ?",
        (int(account_id), since_iso),
    )
    return int(r[0]["n"]) + int(t[0]["n"])


def last_send_at(account_id, include_legacy=False):
    r = _rows(
        "SELECT MAX(created_at) AS t FROM email_log WHERE status = 'SENT' "
        f"AND {_account_match(account_id, include_legacy)}",
        (int(account_id),),
    )
    return r[0]["t"] if r else None

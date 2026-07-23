"""
Database Manager – SQLite persistence layer.
"""
from __future__ import annotations

import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Generator

logger = logging.getLogger(__name__)

DB_PATH = Path.home() / ".sms_campaign_manager" / "data.db"


def get_db_path() -> Path:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return DB_PATH


@contextmanager
def get_connection() -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(str(get_db_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all tables if they don't exist."""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                port TEXT NOT NULL UNIQUE,
                manufacturer TEXT,
                model TEXT,
                imei TEXT,
                phone_number TEXT,
                status TEXT DEFAULT 'disconnected',
                signal_strength INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                data TEXT NOT NULL DEFAULT '{}',
                group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                template TEXT NOT NULL,
                status TEXT DEFAULT 'draft',
                total INTEGER DEFAULT 0,
                sent INTEGER DEFAULT 0,
                failed INTEGER DEFAULT 0,
                delay_seconds INTEGER DEFAULT 3,
                retry_count INTEGER DEFAULT 3,
                created_at TEXT DEFAULT (datetime('now')),
                started_at TEXT,
                finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS campaign_recipients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
                contact_id INTEGER REFERENCES contacts(id),
                phone TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                device_port TEXT,
                error_message TEXT,
                attempts INTEGER DEFAULT 0,
                sent_at TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                module TEXT,
                device_port TEXT,
                direction TEXT,
                message TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_cr_campaign ON campaign_recipients(campaign_id);
            CREATE INDEX IF NOT EXISTS idx_cr_status ON campaign_recipients(status);
        """)
        # Migration: databases created before the "groups" feature existed
        # won't have this column yet.
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(contacts)").fetchall()}
        if "group_id" not in cols:
            conn.execute("ALTER TABLE contacts ADD COLUMN group_id INTEGER REFERENCES groups(id)")
    logger.info("Database initialized at %s", get_db_path())


# ─── Groups ───────────────────────────────────────────────────────────────────

def create_group(name: str) -> int:
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO groups (name) VALUES (?)", (name.strip(),))
        return cur.lastrowid  # type: ignore


def get_or_create_group(name: str) -> int:
    name = name.strip()
    with get_connection() as conn:
        row = conn.execute("SELECT id FROM groups WHERE name = ?", (name,)).fetchone()
        if row:
            return row["id"]
        cur = conn.execute("INSERT INTO groups (name) VALUES (?)", (name,))
        return cur.lastrowid  # type: ignore


def get_all_groups() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT g.id, g.name, COUNT(c.id) AS contact_count
            FROM groups g
            LEFT JOIN contacts c ON c.group_id = g.id
            GROUP BY g.id
            ORDER BY g.name
        """).fetchall()
        return [dict(r) for r in rows]


def delete_group(group_id: int) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE contacts SET group_id = NULL WHERE group_id = ?", (group_id,))
        conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))


def rename_group(group_id: int, new_name: str) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE groups SET name = ? WHERE id = ?", (new_name.strip(), group_id))


# ─── Settings ─────────────────────────────────────────────────────────────────

def get_setting(key: str, default: str = "") -> str:
    with get_connection() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """, (key, value))


def get_all_settings() -> dict[str, str]:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


# ─── Devices ──────────────────────────────────────────────────────────────────

def upsert_device(port: str, **kwargs: Any) -> None:
    fields = {k: v for k, v in kwargs.items()}
    fields["updated_at"] = datetime.now().isoformat()
    set_clause = ", ".join(f"{k} = :{k}" for k in fields)
    fields["port"] = port
    with get_connection() as conn:
        conn.execute(f"""
            INSERT INTO devices (port, {", ".join(f for f in fields if f != "port")})
            VALUES (:port, {", ".join(f":{f}" for f in fields if f != "port")})
            ON CONFLICT(port) DO UPDATE SET {set_clause}
        """, fields)


def get_all_devices() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY port").fetchall()
        return [dict(r) for r in rows]


def delete_device(port: str) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM devices WHERE port = ?", (port,))


# ─── Contacts ─────────────────────────────────────────────────────────────────

def insert_contacts(contacts: list[dict], group_id: int | None = None) -> int:
    """Bulk insert contacts. Each dict must have 'phone' and optional extra fields stored as JSON."""
    import json
    rows = [
        (c["phone"], json.dumps({k: v for k, v in c.items() if k != "phone"}), group_id)
        for c in contacts
    ]
    with get_connection() as conn:
        conn.executemany(
            "INSERT INTO contacts (phone, data, group_id) VALUES (?, ?, ?)", rows
        )
    return len(rows)


def get_all_contacts(group_id: int | None = None) -> list[dict]:
    import json
    with get_connection() as conn:
        query = """
            SELECT c.*, g.name AS groupe
            FROM contacts c
            LEFT JOIN groups g ON g.id = c.group_id
        """
        params: tuple = ()
        if group_id is not None:
            query += " WHERE c.group_id = ?"
            params = (group_id,)
        query += " ORDER BY c.id"
        rows = conn.execute(query, params).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d.update(json.loads(d.pop("data", "{}")))
            result.append(d)
        return result


def delete_all_contacts() -> None:
    with get_connection() as conn:
        # Remove any campaign recipients that reference contacts to satisfy FK
        conn.execute("DELETE FROM campaign_recipients WHERE contact_id IS NOT NULL")
        conn.execute("DELETE FROM contacts")


def delete_contact(contact_id: int) -> None:
    with get_connection() as conn:
        # Remove campaign recipients referencing this contact first to avoid FK errors
        conn.execute("DELETE FROM campaign_recipients WHERE contact_id = ?", (contact_id,))
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))


# ─── Campaigns ────────────────────────────────────────────────────────────────

def create_campaign(name: str, template: str, delay: int = 3, retry: int = 3) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO campaigns (name, template, delay_seconds, retry_count) VALUES (?, ?, ?, ?)",
            (name, template, delay, retry)
        )
        return cur.lastrowid  # type: ignore


def update_campaign_status(campaign_id: int, status: str, **kwargs: Any) -> None:
    kwargs["status"] = status
    kwargs["updated"] = datetime.now().isoformat()
    if status == "running" and "started_at" not in kwargs:
        kwargs["started_at"] = datetime.now().isoformat()
    if status in ("completed", "cancelled", "failed") and "finished_at" not in kwargs:
        kwargs["finished_at"] = datetime.now().isoformat()
    allowed = {"status", "sent", "failed", "total", "started_at", "finished_at"}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    set_clause = ", ".join(f"{k} = :{k}" for k in fields)
    fields["id"] = campaign_id
    with get_connection() as conn:
        conn.execute(f"UPDATE campaigns SET {set_clause} WHERE id = :id", fields)


def get_all_campaigns() -> list[dict]:
    """Recipient-derived counts (sent_count/failed_count/pending_count) are
    computed fresh here rather than trusting the campaigns.sent/failed columns,
    which are only updated while a campaign is actively running — otherwise a
    manual requeue (see requeue_recipient) would leave the list showing stale
    numbers until the campaign is started again."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT c.*,
                   (SELECT COUNT(*) FROM campaign_recipients cr
                    WHERE cr.campaign_id = c.id AND cr.status = 'sent') AS sent_count,
                   (SELECT COUNT(*) FROM campaign_recipients cr
                    WHERE cr.campaign_id = c.id AND cr.status = 'failed') AS failed_count,
                   (SELECT COUNT(*) FROM campaign_recipients cr
                    WHERE cr.campaign_id = c.id AND cr.status IN ('pending', 'retry')) AS pending_count
            FROM campaigns c
            ORDER BY c.id DESC
        """).fetchall()
        return [dict(r) for r in rows]


def get_campaign(campaign_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        return dict(row) if row else None


def delete_campaign(campaign_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))


def get_campaign_counts(campaign_id: int) -> tuple[int, int]:
    """Recompute (sent, failed) straight from the recipient rows — this is
    the source of truth, so progress numbers can never drift after a
    pause/resume or an interrupted session."""
    with get_connection() as conn:
        row = conn.execute("""
            SELECT
                SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed
            FROM campaign_recipients WHERE campaign_id = ?
        """, (campaign_id,)).fetchone()
        return (row["sent"] or 0, row["failed"] or 0)


# ─── Campaign Recipients ───────────────────────────────────────────────────────

def insert_recipients(campaign_id: int, recipients: list[dict]) -> None:
    rows = [(campaign_id, r.get("contact_id"), r["phone"], r["message"]) for r in recipients]
    with get_connection() as conn:
        conn.executemany(
            "INSERT INTO campaign_recipients (campaign_id, contact_id, phone, message) VALUES (?, ?, ?, ?)",
            rows
        )
        conn.execute(
            "UPDATE campaigns SET total = ? WHERE id = ?",
            (len(rows), campaign_id)
        )


def get_pending_recipients(campaign_id: int) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM campaign_recipients WHERE campaign_id = ? AND status IN ('pending', 'retry') ORDER BY id",
            (campaign_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def update_recipient_status(recipient_id: int, status: str, device_port: str | None = None,
                             error: str | None = None) -> None:
    with get_connection() as conn:
        conn.execute("""
            UPDATE campaign_recipients
            SET status = ?, device_port = ?, error_message = ?,
                attempts = attempts + 1,
                sent_at = CASE WHEN ? = 'sent' THEN datetime('now') ELSE sent_at END
            WHERE id = ?
        """, (status, device_port, error, status, recipient_id))


def get_failed_recipients(campaign_id: int) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM campaign_recipients WHERE campaign_id = ? AND status = 'failed' ORDER BY id",
            (campaign_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def update_recipient_phone(recipient_id: int, phone: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE campaign_recipients SET phone = ? WHERE id = ?",
            (phone.strip(), recipient_id)
        )


def requeue_recipient(recipient_id: int) -> None:
    """Put a failed recipient back to 'pending' so the next start/resume
    picks it up again — used when the user corrects a bad number and wants
    to resend without recreating the whole campaign."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE campaign_recipients SET status = 'pending', error_message = NULL WHERE id = ?",
            (recipient_id,)
        )


# ─── Logs ─────────────────────────────────────────────────────────────────────

def insert_log(level: str, message: str, module: str = "", device_port: str = "",
               direction: str = "") -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO logs (level, module, device_port, direction, message) VALUES (?, ?, ?, ?, ?)",
            (level, module, device_port, direction, message)
        )


def get_logs(limit: int = 500, device_port: str = "") -> list[dict]:
    with get_connection() as conn:
        if device_port:
            rows = conn.execute(
                "SELECT * FROM logs WHERE device_port = ? ORDER BY id DESC LIMIT ?",
                (device_port, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


def clear_logs() -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM logs")

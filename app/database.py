"""SQLite persistence layer for OutreachCraft Studio v2.

Stores campaigns, leads (with follow-up, sentiment, email fallback, and booking
tracking fields), contact deduplication history, runtime settings, events,
and Google Sheets sync state.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.config import AppSettings

DEFAULT_DB_PATH = Path("outreach.db")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today_utc_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Database:
    """Thread-friendly SQLite manager using short-lived WAL connections."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    source_filename TEXT DEFAULT '',
                    execution_mode TEXT NOT NULL DEFAULT 'auto_send',
                    offer_selector TEXT NOT NULL DEFAULT 'auto',
                    use_ollama INTEGER NOT NULL DEFAULT 1,
                    ollama_model TEXT DEFAULT 'qwen3.5:9b',
                    min_delay INTEGER NOT NULL DEFAULT 28,
                    max_delay INTEGER NOT NULL DEFAULT 52,
                    batch_size INTEGER NOT NULL DEFAULT 15,
                    daily_cap INTEGER NOT NULL DEFAULT 40,
                    status TEXT NOT NULL DEFAULT 'created',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id INTEGER NOT NULL,
                    row_index INTEGER NOT NULL,
                    business_name TEXT NOT NULL DEFAULT '',
                    raw_phone TEXT NOT NULL DEFAULT '',
                    cleaned_phone TEXT NOT NULL DEFAULT '',
                    number_type TEXT NOT NULL DEFAULT 'Invalid',
                    website TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    detected_angle TEXT NOT NULL DEFAULT '',
                    italian_message TEXT NOT NULL DEFAULT '',
                    generation_source TEXT NOT NULL DEFAULT 'template',
                    status TEXT NOT NULL DEFAULT 'Queued',
                    error_message TEXT NOT NULL DEFAULT '',
                    included INTEGER NOT NULL DEFAULT 1,
                    followup_step INTEGER NOT NULL DEFAULT 0,
                    followup_status TEXT NOT NULL DEFAULT 'None',
                    next_followup_at TEXT,
                    reply_sentiment TEXT NOT NULL DEFAULT '',
                    reply_snippet TEXT NOT NULL DEFAULT '',
                    replied_at TEXT,
                    email_fallback_status TEXT NOT NULL DEFAULT 'None',
                    email_sent_at TEXT,
                    booking_clicks INTEGER NOT NULL DEFAULT 0,
                    booking_status TEXT NOT NULL DEFAULT 'Not Booked',
                    booked_at TEXT,
                    sheet_row_number INTEGER,
                    raw_data_json TEXT NOT NULL DEFAULT '{}',
                    sent_at TEXT,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS contact_history (
                    cleaned_phone TEXT PRIMARY KEY,
                    business_name TEXT NOT NULL DEFAULT '',
                    last_status TEXT NOT NULL DEFAULT '',
                    last_campaign_id INTEGER,
                    first_contacted_at TEXT NOT NULL,
                    last_contacted_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sequences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER NOT NULL,
                    step INTEGER NOT NULL,
                    scheduled_for TEXT NOT NULL,
                    message_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'Scheduled',
                    executed_at TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (lead_id) REFERENCES leads(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER,
                    event_type TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sheet_sync_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    sheet_id TEXT NOT NULL DEFAULT '',
                    tab_name TEXT NOT NULL DEFAULT 'Leads',
                    last_synced_at TEXT,
                    last_inbound_count INTEGER NOT NULL DEFAULT 0,
                    last_outbound_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS suppression_list (
                    phone TEXT PRIMARY KEY,
                    reason TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    lead_id INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS send_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER,
                    phone TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    message_id TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_leads_campaign ON leads(campaign_id);
                CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(cleaned_phone);
                CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
                CREATE INDEX IF NOT EXISTS idx_sequences_lead ON sequences(lead_id);
                CREATE INDEX IF NOT EXISTS idx_sequences_status ON sequences(status);
                CREATE INDEX IF NOT EXISTS idx_audit_phone ON send_audit(phone);
                CREATE INDEX IF NOT EXISTS idx_audit_created ON send_audit(created_at);
                """
            )
            # Safe migrations for pre-v2 outreach.db files
            self._ensure_lead_columns(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_sentiment ON leads(reply_sentiment);")

    def _ensure_lead_columns(self, conn: sqlite3.Connection) -> None:
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(leads)").fetchall()
        }
        additions = {
            "email": "TEXT NOT NULL DEFAULT ''",
            "followup_step": "INTEGER NOT NULL DEFAULT 0",
            "followup_status": "TEXT NOT NULL DEFAULT 'None'",
            "next_followup_at": "TEXT",
            "reply_sentiment": "TEXT NOT NULL DEFAULT ''",
            "reply_snippet": "TEXT NOT NULL DEFAULT ''",
            "replied_at": "TEXT",
            "email_fallback_status": "TEXT NOT NULL DEFAULT 'None'",
            "email_sent_at": "TEXT",
            "booking_clicks": "INTEGER NOT NULL DEFAULT 0",
            "booking_status": "TEXT NOT NULL DEFAULT 'Not Booked'",
            "booked_at": "TEXT",
            "sheet_row_number": "INTEGER",
        }
        for col, ddl in additions.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE leads ADD COLUMN {col} {ddl}")

    # ── Settings ─────────────────────────────────────────────────────────────
    def get_settings(self) -> AppSettings:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE key = 'app_settings'"
            ).fetchone()
            if not row:
                return AppSettings()
            try:
                data = json.loads(row["value_json"])
                return AppSettings(**data)
            except Exception:
                return AppSettings()

    def save_settings(self, settings: AppSettings) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES ('app_settings', ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (settings.model_dump_json(), now),
            )

    # ── Events ───────────────────────────────────────────────────────────────
    def log_event(self, event_type: str, detail: str = "", lead_id: Optional[int] = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (lead_id, event_type, detail, created_at) VALUES (?, ?, ?, ?)",
                (lead_id, event_type, detail, _utc_now_iso()),
            )

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Campaigns ────────────────────────────────────────────────────────────
    def create_campaign(
        self,
        name: str,
        source_filename: str = "",
        execution_mode: str = "auto_send",
        offer_selector: str = "auto",
        use_ollama: bool = True,
        ollama_model: str = "qwen3.5:9b",
        min_delay: int = 28,
        max_delay: int = 52,
        batch_size: int = 15,
        daily_cap: int = 40,
    ) -> int:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO campaigns (
                    name, source_filename, execution_mode, offer_selector,
                    use_ollama, ollama_model, min_delay, max_delay,
                    batch_size, daily_cap, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'created', ?, ?)
                """,
                (
                    name,
                    source_filename,
                    execution_mode,
                    offer_selector,
                    1 if use_ollama else 0,
                    ollama_model,
                    min_delay,
                    max_delay,
                    batch_size,
                    daily_cap,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_campaign_status(self, campaign_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE campaigns SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now_iso(), campaign_id),
            )

    def get_campaign(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM campaigns WHERE id = ?", (campaign_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_campaigns(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*,
                    COUNT(l.id) AS total_leads,
                    SUM(CASE WHEN l.status IN ('Sent', 'Drafted') THEN 1 ELSE 0 END) AS completed_leads
                FROM campaigns c
                LEFT JOIN leads l ON l.campaign_id = c.id
                GROUP BY c.id
                ORDER BY c.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Leads ────────────────────────────────────────────────────────────────
    def insert_leads(self, campaign_id: int, leads: List[Dict[str, Any]]) -> List[int]:
        now = _utc_now_iso()
        inserted_ids: List[int] = []
        with self._connect() as conn:
            for idx, lead in enumerate(leads):
                cur = conn.execute(
                    """
                    INSERT INTO leads (
                        campaign_id, row_index, business_name, raw_phone, cleaned_phone,
                        number_type, website, address, category, email, detected_angle,
                        italian_message, generation_source, status, error_message,
                        included, sheet_row_number, raw_data_json, sent_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        campaign_id,
                        lead.get("row_index", idx + 1),
                        lead.get("business_name", ""),
                        lead.get("raw_phone", ""),
                        lead.get("cleaned_phone", ""),
                        lead.get("number_type", "Invalid"),
                        lead.get("website", ""),
                        lead.get("address", ""),
                        lead.get("category", ""),
                        lead.get("email", ""),
                        lead.get("detected_angle", ""),
                        lead.get("italian_message", ""),
                        lead.get("generation_source", "template"),
                        lead.get("status", "Queued"),
                        lead.get("error_message", ""),
                        1 if lead.get("included", True) else 0,
                        lead.get("sheet_row_number"),
                        json.dumps(lead.get("raw_data", {}), ensure_ascii=False),
                        lead.get("sent_at"),
                        now,
                    ),
                )
                inserted_ids.append(int(cur.lastrowid))
        return inserted_ids

    def get_lead(self, lead_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
            return dict(row) if row else None

    def find_lead_by_phone(self, cleaned_phone: str) -> Optional[Dict[str, Any]]:
        if not cleaned_phone:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM leads WHERE cleaned_phone = ? ORDER BY id DESC LIMIT 1",
                (cleaned_phone,),
            ).fetchone()
            return dict(row) if row else None

    def get_campaign_leads(self, campaign_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leads WHERE campaign_id = ? ORDER BY row_index ASC",
                (campaign_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_all_leads(self, limit: int = 300) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_leads_with_replies(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM leads
                WHERE reply_sentiment != '' OR reply_snippet != ''
                ORDER BY COALESCE(replied_at, updated_at) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_lead_status(
        self,
        lead_id: int,
        status: str,
        error_message: str = "",
        sent_at: Optional[str] = None,
        record_history: bool = False,
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            if sent_at is None and status in ("Sent", "Drafted"):
                sent_at = now
            conn.execute(
                """
                UPDATE leads
                SET status = ?, error_message = ?, sent_at = COALESCE(?, sent_at), updated_at = ?
                WHERE id = ?
                """,
                (status, error_message, sent_at, now, lead_id),
            )
            if record_history:
                row = conn.execute(
                    "SELECT cleaned_phone, business_name, campaign_id FROM leads WHERE id = ?",
                    (lead_id,),
                ).fetchone()
                if row and row["cleaned_phone"]:
                    conn.execute(
                        """
                        INSERT INTO contact_history (
                            cleaned_phone, business_name, last_status,
                            last_campaign_id, first_contacted_at, last_contacted_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(cleaned_phone) DO UPDATE SET
                            business_name = excluded.business_name,
                            last_status = excluded.last_status,
                            last_campaign_id = excluded.last_campaign_id,
                            last_contacted_at = excluded.last_contacted_at
                        """,
                        (
                            row["cleaned_phone"],
                            row["business_name"],
                            status,
                            row["campaign_id"],
                            now,
                            now,
                        ),
                    )

    def update_lead_message(
        self, lead_id: int, italian_message: str, detected_angle: Optional[str] = None
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            if detected_angle is not None:
                conn.execute(
                    "UPDATE leads SET italian_message = ?, detected_angle = ?, updated_at = ? WHERE id = ?",
                    (italian_message, detected_angle, now, lead_id),
                )
            else:
                conn.execute(
                    "UPDATE leads SET italian_message = ?, updated_at = ? WHERE id = ?",
                    (italian_message, now, lead_id),
                )

    def update_lead_reply(self, lead_id: int, sentiment: str, snippet: str) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE leads
                SET reply_sentiment = ?, reply_snippet = ?, replied_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (sentiment, snippet[:500], now, now, lead_id),
            )

    def update_lead_email(self, lead_id: int, email: str, status: str) -> None:
        now = _utc_now_iso()
        sent_at = now if status == "Sent" else None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE leads
                SET email = CASE WHEN ? != '' THEN ? ELSE email END,
                    email_fallback_status = ?,
                    email_sent_at = COALESCE(?, email_sent_at),
                    updated_at = ?
                WHERE id = ?
                """,
                (email, email, status, sent_at, now, lead_id),
            )

    def increment_booking_click(self, lead_id: int) -> int:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE leads
                SET booking_clicks = booking_clicks + 1, updated_at = ?
                WHERE id = ?
                """,
                (now, lead_id),
            )
            row = conn.execute(
                "SELECT booking_clicks FROM leads WHERE id = ?", (lead_id,)
            ).fetchone()
            return int(row["booking_clicks"]) if row else 0

    def mark_lead_booked(self, lead_id: int) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE leads
                SET booking_status = 'Booked',
                    booked_at = ?,
                    followup_status = 'Cancelled (Booked)',
                    next_followup_at = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, now, lead_id),
            )
            conn.execute(
                "UPDATE sequences SET status = 'Cancelled' WHERE lead_id = ? AND status = 'Scheduled'",
                (lead_id,),
            )

    # ── Follow-Up Sequences ──────────────────────────────────────────────────
    def create_sequence_step(
        self, lead_id: int, step: int, scheduled_for: str, message_text: str
    ) -> int:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sequences (lead_id, step, scheduled_for, message_text, status, created_at)
                VALUES (?, ?, ?, ?, 'Scheduled', ?)
                """,
                (lead_id, step, scheduled_for, message_text, now),
            )
            conn.execute(
                """
                UPDATE leads
                SET followup_status = 'Scheduled',
                    next_followup_at = COALESCE(next_followup_at, ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (scheduled_for, now, lead_id),
            )
            return int(cur.lastrowid)

    def cancel_lead_sequences(self, lead_id: int, reason: str = "Cancelled") -> int:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE sequences SET status = 'Cancelled' WHERE lead_id = ? AND status = 'Scheduled'",
                (lead_id,),
            )
            conn.execute(
                """
                UPDATE leads
                SET followup_status = ?, next_followup_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (reason, now, lead_id),
            )
            return cur.rowcount

    def mark_sequence_executed(self, sequence_id: int, lead_id: int, step: int) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sequences SET status = 'Sent', executed_at = ? WHERE id = ?",
                (now, sequence_id),
            )
            next_row = conn.execute(
                """
                SELECT scheduled_for FROM sequences
                WHERE lead_id = ? AND status = 'Scheduled'
                ORDER BY step ASC LIMIT 1
                """,
                (lead_id,),
            ).fetchone()
            followup_status = "Scheduled" if next_row else "Completed"
            next_at = next_row["scheduled_for"] if next_row else None
            conn.execute(
                """
                UPDATE leads
                SET followup_step = ?, followup_status = ?, next_followup_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (step, followup_status, next_at, now, lead_id),
            )

    def list_sequences(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*, l.business_name, l.cleaned_phone, l.reply_sentiment, l.booking_status
                FROM sequences s
                JOIN leads l ON l.id = s.lead_id
                ORDER BY s.scheduled_for ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Counts & Deduplication ───────────────────────────────────────────────
    def get_contacted_phones(self) -> Set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT cleaned_phone FROM contact_history WHERE last_status IN ('Sent', 'Drafted')"
            ).fetchall()
            return {r["cleaned_phone"] for r in rows if r["cleaned_phone"]}

    def get_sent_today_count(self) -> int:
        prefix = _today_utc_prefix()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM leads
                WHERE status IN ('Sent', 'Drafted')
                  AND sent_at IS NOT NULL
                  AND sent_at LIKE ?
                """,
                (f"{prefix}%",),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def get_emails_sent_today_count(self) -> int:
        prefix = _today_utc_prefix()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM leads
                WHERE email_fallback_status = 'Sent'
                  AND email_sent_at IS NOT NULL
                  AND email_sent_at LIKE ?
                """,
                (f"{prefix}%",),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    # ── Global Suppression List (unsubscribed / blocked numbers) ────────────
    @staticmethod
    def _normalize_phone(phone: str) -> str:
        digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        return digits

    def add_suppression(
        self,
        phone: str,
        reason: str = "",
        source: str = "",
        lead_id: Optional[int] = None,
    ) -> bool:
        """Add a number to the global suppression list. Returns True if newly added."""
        normalized = self._normalize_phone(phone)
        if not normalized:
            return False
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM suppression_list WHERE phone = ?", (normalized,)
            ).fetchone()
            conn.execute(
                """
                INSERT INTO suppression_list (phone, reason, source, lead_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(phone) DO UPDATE SET
                    reason = CASE WHEN excluded.reason != '' THEN excluded.reason ELSE suppression_list.reason END,
                    source = CASE WHEN excluded.source != '' THEN excluded.source ELSE suppression_list.source END,
                    lead_id = COALESCE(excluded.lead_id, suppression_list.lead_id)
                """,
                (normalized, reason, source, lead_id, _utc_now_iso()),
            )
            return existing is None

    def is_suppressed(self, phone: str) -> bool:
        normalized = self._normalize_phone(phone)
        if not normalized:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM suppression_list WHERE phone = ?", (normalized,)
            ).fetchone()
            return row is not None

    def list_suppressions(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM suppression_list ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def remove_suppression(self, phone: str) -> bool:
        normalized = self._normalize_phone(phone)
        if not normalized:
            return False
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM suppression_list WHERE phone = ?", (normalized,)
            )
            return cur.rowcount > 0

    # ── Send Audit (every send: lead, time, provider, status) ───────────────
    def log_send_audit(
        self,
        lead_id: Optional[int],
        phone: str,
        provider: str,
        status: str,
        message_id: str = "",
        detail: str = "",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO send_audit (lead_id, phone, provider, status, message_id, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    self._normalize_phone(phone),
                    provider,
                    status,
                    message_id,
                    detail[:300],
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def update_audit_status_by_message_id(self, message_id: str, status: str, detail: str = "") -> int:
        if not message_id:
            return 0
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE send_audit
                SET status = ?, detail = CASE WHEN ? != '' THEN ? ELSE detail END
                WHERE message_id = ?
                """,
                (status, detail, detail, message_id),
            )
            return cur.rowcount

    def list_send_audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM send_audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Sheet Sync State ─────────────────────────────────────────────────────
    def get_sheet_sync_state(self) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sheet_sync_state WHERE id = 1").fetchone()
            return dict(row) if row else {
                "id": 1,
                "sheet_id": "",
                "tab_name": "Leads",
                "last_synced_at": None,
                "last_inbound_count": 0,
                "last_outbound_count": 0,
                "last_error": "",
            }

    def update_sheet_sync_state(
        self,
        sheet_id: str,
        tab_name: str,
        inbound_count: int,
        outbound_count: int,
        last_error: str = "",
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sheet_sync_state (
                    id, sheet_id, tab_name, last_synced_at,
                    last_inbound_count, last_outbound_count, last_error
                ) VALUES (1, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    sheet_id = excluded.sheet_id,
                    tab_name = excluded.tab_name,
                    last_synced_at = excluded.last_synced_at,
                    last_inbound_count = excluded.last_inbound_count,
                    last_outbound_count = excluded.last_outbound_count,
                    last_error = excluded.last_error
                """,
                (sheet_id, tab_name, now, inbound_count, outbound_count, last_error),
            )

    # ── Diagnostics & Hot Backup ─────────────────────────────────────────────
    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def get_db_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            campaigns = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
            leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            queued = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'Queued'").fetchone()[0]
            sent = conn.execute("SELECT COUNT(*) FROM leads WHERE status IN ('Sent', 'Drafted')").fetchone()[0]
            sequences = conn.execute("SELECT COUNT(*) FROM sequences WHERE status = 'Scheduled'").fetchone()[0]
            return {
                "campaigns": int(campaigns),
                "leads": int(leads),
                "queued_leads": int(queued),
                "sent_or_drafted": int(sent),
                "scheduled_followups": int(sequences),
            }

    def backup_database(self, backup_dir: Path | str = Path("backups")) -> Path:
        """Create a safe online SQLite backup using sqlite3.Connection.backup()."""
        out_dir = Path(backup_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        dest_path = out_dir / f"outreach_backup_{ts}.db"
        with self._connect() as src, sqlite3.connect(str(dest_path)) as dst:
            src.backup(dst)
        return dest_path

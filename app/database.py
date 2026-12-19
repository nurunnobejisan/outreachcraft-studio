"""SQLite persistence layer for OutreachCraft Studio.

Handles campaign history, lead deduplication, daily send counts,
and real-time row status tracking.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

DEFAULT_DB_PATH = Path("outreach.db")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today_utc_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Database:
    """Thread-friendly SQLite manager using short-lived connections."""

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
                    detected_angle TEXT NOT NULL DEFAULT '',
                    italian_message TEXT NOT NULL DEFAULT '',
                    generation_source TEXT NOT NULL DEFAULT 'template',
                    status TEXT NOT NULL DEFAULT 'Queued',
                    error_message TEXT NOT NULL DEFAULT '',
                    included INTEGER NOT NULL DEFAULT 1,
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

                CREATE INDEX IF NOT EXISTS idx_leads_campaign ON leads(campaign_id);
                CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(cleaned_phone);
                CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
                """
            )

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

    def insert_leads(self, campaign_id: int, leads: List[Dict[str, Any]]) -> None:
        now = _utc_now_iso()
        rows = [
            (
                campaign_id,
                lead.get("row_index", idx),
                lead.get("business_name", ""),
                lead.get("raw_phone", ""),
                lead.get("cleaned_phone", ""),
                lead.get("number_type", "Invalid"),
                lead.get("website", ""),
                lead.get("address", ""),
                lead.get("category", ""),
                lead.get("detected_angle", ""),
                lead.get("italian_message", ""),
                lead.get("generation_source", "template"),
                lead.get("status", "Queued"),
                lead.get("error_message", ""),
                1 if lead.get("included", True) else 0,
                json.dumps(lead.get("raw_data", {}), ensure_ascii=False),
                lead.get("sent_at"),
                now,
            )
            for idx, lead in enumerate(leads)
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO leads (
                    campaign_id, row_index, business_name, raw_phone, cleaned_phone,
                    number_type, website, address, category, detected_angle,
                    italian_message, generation_source, status, error_message,
                    included, raw_data_json, sent_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def get_campaign_leads(self, campaign_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leads WHERE campaign_id = ? ORDER BY row_index ASC",
                (campaign_id,),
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
                SELECT COUNT(*) AS cnt
                FROM leads
                WHERE status IN ('Sent', 'Drafted')
                  AND sent_at IS NOT NULL
                  AND sent_at LIKE ?
                """,
                (f"{prefix}%",),
            ).fetchone()
            return int(row["cnt"]) if row else 0

"""Runtime configuration and Pydantic settings for OutreachCraft Studio v3."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "outreach.db"
JOBSTORE_DB_PATH = BASE_DIR / "scheduler_jobs.db"
SESSION_DIR = BASE_DIR / "wa_session"
SESSIONS_ROOT = BASE_DIR / "wa_sessions"
AUDITS_DIR = BASE_DIR / "audits"
STATIC_DIR = BASE_DIR / "static"


class AppSettings(BaseModel):
    """Mutable runtime settings persisted in SQLite settings table."""

    # AI engine & market language
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
    default_market_lang: str = os.getenv("DEFAULT_MARKET_LANG", "it")  # it, en, es

    # Booking tracker
    booking_url: str = os.getenv("BOOKING_URL", "https://cal.com/your-agency/15min")
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000")
    auto_reply_interested_with_booking: bool = True

    # Outbound webhook (n8n / Make / Zapier)
    webhook_url: str = os.getenv("WEBHOOK_URL", "")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")

    # SMTP email fallback
    smtp_host: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_pass: str = os.getenv("SMTP_PASS", "")
    smtp_from_name: str = os.getenv("SMTP_FROM_NAME", "OutreachCraft Digital Agency")
    smtp_from_email: str = os.getenv("SMTP_FROM_EMAIL", "")
    daily_email_cap: int = int(os.getenv("DAILY_EMAIL_CAP", "25"))
    email_fallback_enabled: bool = False

    # Google Sheets sync
    google_credentials_path: str = os.getenv("GOOGLE_SHEETS_CREDENTIALS_PATH", "credentials.json")
    google_sheet_id: str = os.getenv("GOOGLE_SHEET_ID", "")
    google_sheet_tab: str = os.getenv("GOOGLE_SHEET_TAB", "Leads")
    sheets_sync_interval_minutes: int = int(os.getenv("SHEETS_SYNC_INTERVAL_MINUTES", "10"))
    sheets_auto_sync: bool = False

    # Business hours & anti-ban guardrails
    timezone: str = os.getenv("TIMEZONE", "Europe/Rome")
    business_hour_start: str = os.getenv("BUSINESS_HOUR_START", "09:30")
    business_hour_end: str = os.getenv("BUSINESS_HOUR_END", "19:30")
    daily_wa_cap: int = int(os.getenv("DAILY_WA_CAP", "40"))
    min_delay: int = 28
    max_delay: int = 52
    batch_size: int = 15

    # Follow-up sequence day offsets
    followup_day_step2: int = 3
    followup_day_step3: int = 7
    followup_day_step4: int = 14
    followups_enabled: bool = True

    def masked_dict(self) -> Dict[str, Any]:
        """Return settings dictionary with secrets masked for UI display."""
        data = self.model_dump()
        if data.get("smtp_pass"):
            data["smtp_pass"] = "••••••••"
        if data.get("webhook_secret"):
            data["webhook_secret"] = "••••••••"
        return data

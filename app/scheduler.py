"""Module 1: APScheduler multi-step Italian follow-up engine with Europe/Rome business-hours guard."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import JOBSTORE_DB_PATH
from app.database import Database

FOLLOWUP_TEMPLATES: Dict[int, str] = {
    2: (
        "Buongiorno {business_name}, Le ripropongo brevemente il mio messaggio precedente. "
        "Ha avuto modo di darci un'occhiata? Posso inviarLe il video audit gratuito di 2 minuti quando preferisce."
    ),
    3: (
        "Salve {business_name}, condivido volentieri un ultimo spunto rapido: ottimizzando la scheda "
        "Google Maps e la pagina mobile è possibile aumentare subito le richieste locali. "
        "Se vuole prenotare 10 minuti gratuiti: {Booking_Link}"
    ),
    4: (
        "Buongiorno {business_name}, non voglio disturbare oltre quindi chiudo qui il mio follow-up. "
        "Se in futuro volesse migliorare visibilità online o prenotazioni, resto a disposizione. Buona giornata!"
    ),
}


def parse_hhmm(value: str, fallback: time) -> time:
    try:
        parts = value.strip().split(":")
        return time(int(parts[0]), int(parts[1]))
    except Exception:
        return fallback


def is_within_business_hours(
    now_dt: Optional[datetime] = None,
    tz_name: str = "Europe/Rome",
    start_str: str = "09:30",
    end_str: str = "19:30",
) -> bool:
    """Return True if `now_dt` falls inside the configured local business window."""
    tz = ZoneInfo(tz_name)
    local_now = now_dt.astimezone(tz) if now_dt else datetime.now(tz)
    start_t = parse_hhmm(start_str, time(9, 30))
    end_t = parse_hhmm(end_str, time(19, 30))
    return start_t <= local_now.time() <= end_t


def seconds_until_business_hours(
    now_dt: Optional[datetime] = None,
    tz_name: str = "Europe/Rome",
    start_str: str = "09:30",
    end_str: str = "19:30",
) -> int:
    """Seconds from `now_dt` until the next business window opens (min 1)."""
    tz = ZoneInfo(tz_name)
    local_now = now_dt.astimezone(tz) if now_dt else datetime.now(tz)
    start_t = parse_hhmm(start_str, time(9, 30))
    end_t = parse_hhmm(end_str, time(19, 30))

    if start_t <= local_now.time() <= end_t:
        return 1

    target = local_now.replace(hour=start_t.hour, minute=start_t.minute, second=0, microsecond=0)
    if local_now.time() >= start_t:
        # Window already started (or ended) today -> next opening is tomorrow.
        target = (local_now + timedelta(days=1)).replace(
            hour=start_t.hour, minute=start_t.minute, second=0, microsecond=0
        )
    delta = target - local_now
    return max(1, int(delta.total_seconds()))


def next_valid_send_time(
    base_dt: datetime,
    days_offset: int,
    tz_name: str = "Europe/Rome",
    start_str: str = "09:30",
    end_str: str = "19:30",
) -> datetime:
    """Schedule a follow-up inside the Europe/Rome business-hours window."""
    tz = ZoneInfo(tz_name)
    target = (base_dt + timedelta(days=days_offset)).astimezone(tz)
    start_t = parse_hhmm(start_str, time(9, 30))
    end_t = parse_hhmm(end_str, time(19, 30))

    if target.time() < start_t:
        target = target.replace(hour=start_t.hour, minute=start_t.minute, second=0, microsecond=0)
    elif target.time() > end_t:
        target = (target + timedelta(days=1)).replace(
            hour=start_t.hour, minute=start_t.minute, second=0, microsecond=0
        )
    return target.astimezone(timezone.utc)


def build_followup_message(step: int, business_name: str, booking_link: str = "") -> str:
    template = FOLLOWUP_TEMPLATES.get(step, FOLLOWUP_TEMPLATES[2])
    return (
        template.replace("{business_name}", business_name or "")
        .replace("{Booking_Link}", booking_link or "")
        .strip()
    )


class FollowUpScheduler:
    """Manages SQLite-backed APScheduler jobs for Steps 2, 3, and 4 follow-ups."""

    def __init__(self, db: Database, jobstore_path: str | None = None) -> None:
        self.db = db
        store_url = f"sqlite:///{jobstore_path or JOBSTORE_DB_PATH}"
        self.scheduler = AsyncIOScheduler(
            jobstores={"default": SQLAlchemyJobStore(url=store_url)},
            timezone="UTC",
        )
        self._started = False

    def start(self) -> None:
        if not self._started:
            self.scheduler.start()
            self._started = True

    def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    def enroll_lead(self, lead_id: int, business_name: str) -> List[Dict[str, str]]:
        """Enroll a newly contacted lead into Steps 2 (Day 3), 3 (Day 7), and 4 (Day 14)."""
        cfg = self.db.get_settings()
        if not cfg.followups_enabled:
            return []

        now_utc = datetime.now(timezone.utc)
        booking_link = f"{cfg.public_base_url.rstrip('/')}/b/{lead_id}"
        offsets = [
            (2, cfg.followup_day_step2),
            (3, cfg.followup_day_step3),
            (4, cfg.followup_day_step4),
        ]
        created: List[Dict[str, str]] = []
        for step, days in offsets:
            run_at = next_valid_send_time(
                now_utc,
                days_offset=days,
                tz_name=cfg.timezone,
                start_str=cfg.business_hour_start,
                end_str=cfg.business_hour_end,
            )
            msg = build_followup_message(step, business_name, booking_link)
            seq_id = self.db.create_sequence_step(
                lead_id=lead_id,
                step=step,
                scheduled_for=run_at.isoformat(),
                message_text=msg,
            )
            created.append(
                {
                    "sequence_id": str(seq_id),
                    "step": str(step),
                    "scheduled_for": run_at.isoformat(),
                }
            )
        self.db.log_event(
            "followup_enrolled",
            f"Enrolled {business_name} in {len(created)} Italian follow-up steps.",
            lead_id=lead_id,
        )
        return created

    def cancel_for_lead(self, lead_id: int, reason: str = "Cancelled") -> int:
        cancelled = self.db.cancel_lead_sequences(lead_id, reason=reason)
        if cancelled:
            self.db.log_event(
                "followup_cancelled",
                f"Cancelled {cancelled} pending follow-ups ({reason}).",
                lead_id=lead_id,
            )
        return cancelled

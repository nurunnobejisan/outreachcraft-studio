"""Unit tests for Follow-Up Scheduler business-hours guard and reply cancellation."""

from datetime import datetime, timezone

from app.database import Database
from app.scheduler import (
    build_followup_message,
    is_within_business_hours,
    next_valid_send_time,
)


def test_business_hours_guard_rome():
    # 10:00 UTC in December is 11:00 CET (Europe/Rome) -> inside 09:30-19:30
    midday = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    assert is_within_business_hours(midday, "Europe/Rome", "09:30", "19:30") is True

    # 22:00 UTC in December is 23:00 CET -> outside 09:30-19:30
    late_night = datetime(2026, 12, 19, 22, 0, tzinfo=timezone.utc)
    assert is_within_business_hours(late_night, "Europe/Rome", "09:30", "19:30") is False


def test_next_valid_send_time_shifts_out_of_hours():
    late_utc = datetime(2026, 12, 19, 22, 0, tzinfo=timezone.utc)
    scheduled = next_valid_send_time(late_utc, days_offset=3, tz_name="Europe/Rome", start_str="09:30", end_str="19:30")
    assert is_within_business_hours(scheduled, "Europe/Rome", "09:30", "19:30") is True


def test_followup_message_and_cancellation(tmp_path):
    db = Database(tmp_path / "test.db")
    cid = db.create_campaign("Test Campaign")
    ids = db.insert_leads(
        cid,
        [{"business_name": "Pizzeria Sole", "cleaned_phone": "393471112233", "number_type": "Mobile", "status": "Sent"}],
    )
    lead_id = ids[0]
    msg = build_followup_message(3, "Pizzeria Sole", "http://127.0.0.1:8000/b/1")
    assert "Pizzeria Sole" in msg
    assert "http://127.0.0.1:8000/b/1" in msg

    db.create_sequence_step(lead_id, 2, "2026-12-22T09:00:00+00:00", "Bump")
    db.create_sequence_step(lead_id, 3, "2026-12-26T09:00:00+00:00", "Audit")
    cancelled = db.cancel_lead_sequences(lead_id, reason="Cancelled (Reply: Interested)")
    assert cancelled == 2

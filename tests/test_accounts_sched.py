"""Unit tests for v3 multi-account warm-up caps, sticky routing, A/B analytics, and co-pilot drafts."""

from app.accounts import calculate_warmup_daily_cap, select_next_account
from app.analytics import compute_ab_variant_metrics
from app.inbox import generate_copilot_drafts


def test_progressive_warmup_caps():
    assert calculate_warmup_daily_cap(1, warmup_enabled=True) == 10
    assert calculate_warmup_daily_cap(2, warmup_enabled=True) == 10
    assert calculate_warmup_daily_cap(3, warmup_enabled=True) == 20
    assert calculate_warmup_daily_cap(4, warmup_enabled=True) == 20
    assert calculate_warmup_daily_cap(5, warmup_enabled=True, default_cap=40) == 40
    assert calculate_warmup_daily_cap(1, warmup_enabled=False, default_cap=35) == 35


def test_sticky_and_round_robin_routing():
    accounts = [
        {"account_id": "account_1", "is_active": 1, "sent_today": 2, "effective_cap": 10},
        {"account_id": "account_2", "is_active": 1, "sent_today": 5, "effective_cap": 10},
    ]
    # Sticky routing returns the initiating account
    chosen = select_next_account(accounts, last_index=0, sticky_account_id="account_1")
    assert chosen["account_id"] == "account_1"

    # Round-robin picks next eligible account
    rr = select_next_account(accounts, last_index=0)
    assert rr["account_id"] == "account_2"


def test_ab_variant_metrics():
    leads = [
        {"ab_variant": "A", "status": "Sent", "reply_sentiment": "Interested", "booking_clicks": 1, "booking_status": "Booked"},
        {"ab_variant": "A", "status": "Sent", "reply_sentiment": "", "booking_clicks": 0, "booking_status": "Not Booked"},
        {"ab_variant": "B", "status": "Sent", "reply_sentiment": "Question", "booking_clicks": 0, "booking_status": "Not Booked"},
    ]
    metrics = compute_ab_variant_metrics(leads)
    assert len(metrics) == 2
    assert metrics[0]["variant"] == "A"
    assert metrics[0]["reply_rate"] == 50.0
    assert metrics[0]["booking_rate"] == 50.0
    assert metrics[1]["variant"] == "B"
    assert metrics[1]["positive_rate"] == 100.0


def test_copilot_drafts_generated():
    drafts = generate_copilot_drafts("Objection", business_name="Bar Roma")
    assert len(drafts) == 2
    assert all(len(d) > 30 for d in drafts)

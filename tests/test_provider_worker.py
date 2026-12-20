"""Campaign worker WaAPI runner tests: provider dispatch, suppression, audit, guardrails."""

import asyncio
from datetime import datetime, timezone

from app.database import Database
from app.providers.base import ProviderStatus, SendResult
from app.scheduler import seconds_until_business_hours
from app.worker import CampaignWorker


class FakeWaProvider:
    """In-memory WaAPI stand-in recording every call."""

    name = "waapi"

    def __init__(self, ready: bool = True):
        self.ready = ready
        self.sent = []
        self.verified = []

    async def get_status(self) -> ProviderStatus:
        if not self.ready:
            return ProviderStatus(False, self.name, "not_ready", "instance offline")
        return ProviderStatus(True, self.name, "ready", "WaAPI instance is ready")

    async def send_text(self, phone: str, message: str) -> SendResult:
        self.sent.append((phone, message))
        return SendResult(True, self.name, "sent", message_id=f"true_{phone}@c.us_X1")

    async def send_image(self, phone: str, image_path: str, caption: str = "") -> SendResult:
        return SendResult(False, self.name, "failed", error="unused")

    async def is_registered(self, phone: str):
        self.verified.append(phone)
        return True


def install_fake_provider(monkeypatch, fake: FakeWaProvider) -> None:
    monkeypatch.setattr(
        "app.worker.get_provider",
        lambda name=None, worker=None, session_dir=None: fake,
    )
    monkeypatch.setattr("app.worker.is_within_business_hours", lambda **kwargs: True)
    # Keep the run fast: no human-like pauses or randomized delays.
    monkeypatch.setattr("app.worker.random.uniform", lambda a, b: 0.01)
    monkeypatch.setattr("app.worker.random.randint", lambda a, b: 1)


def run_worker_api(db, session_dir, *run_args):
    """Create a CampaignWorker bound to a fresh event loop and run `_run_api` on it.

    Python 3.9's ``asyncio.Event()`` binds to the current event loop at
    construction time, so the worker must be built and run on the same loop.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    worker = CampaignWorker(db=db, session_dir=session_dir)
    try:
        loop.run_until_complete(worker._run_api(*run_args))
    finally:
        loop.close()
    return worker


def seed_campaign(db: Database, phones):
    cid = db.create_campaign("WA API Campaign")
    leads = [
        {
            "row_index": idx + 1,
            "business_name": f"Business {idx + 1}",
            "cleaned_phone": phone,
            "number_type": "Mobile",
            "status": "Queued",
            "included": 1,
            "italian_message": "Ciao, vuole una mini audit gratuita?",
        }
        for idx, phone in enumerate(phones)
    ]
    return cid, db.insert_leads(cid, leads)


def test_run_api_sends_and_audits(tmp_path, monkeypatch):
    db = Database(tmp_path / "worker.db")
    fake = FakeWaProvider()
    install_fake_provider(monkeypatch, fake)
    cid, (lead_a, lead_b) = seed_campaign(db, ["393331111111", "393332222222"])

    worker = run_worker_api(db, tmp_path / "sess", cid, "auto_send", 1, 1, 15, 40, False)

    assert db.get_lead(lead_a)["status"] == "Sent"
    assert db.get_lead(lead_b)["status"] == "Sent"
    assert [p for p, _ in fake.sent] == ["393331111111", "393332222222"]

    audit = {row["phone"]: row for row in db.list_send_audit()}
    assert audit["393331111111"]["status"] == "sent"
    assert audit["393331111111"]["provider"] == "waapi"
    assert audit["393331111111"]["lead_id"] == lead_a
    assert audit["393331111111"]["created_at"]
    assert audit["393331111111"]["message_id"]

    campaign = db.get_campaign(cid)
    assert campaign["status"] == "completed"
    assert worker.state == "completed"


def test_run_api_blocks_suppressed_numbers(tmp_path, monkeypatch):
    db = Database(tmp_path / "worker.db")
    fake = FakeWaProvider()
    install_fake_provider(monkeypatch, fake)
    cid, (lead_a, lead_b) = seed_campaign(db, ["393331111111", "393332222222"])
    db.add_suppression("393332222222", reason="unsubscribe", source="webhook")

    run_worker_api(db, tmp_path / "sess", cid, "auto_send", 1, 1, 15, 40, False)

    # Suppressed number never reaches the provider
    assert [p for p, _ in fake.sent] == ["393331111111"]
    assert db.get_lead(lead_b)["status"] == "Suppressed"
    assert db.get_lead(lead_a)["status"] == "Sent"

    audit = {row["phone"]: row for row in db.list_send_audit()}
    assert audit["393332222222"]["status"] == "suppressed"
    assert audit["393332222222"]["provider"] == "waapi"


def test_run_api_verify_only_mode(tmp_path, monkeypatch):
    db = Database(tmp_path / "worker.db")
    fake = FakeWaProvider()
    install_fake_provider(monkeypatch, fake)
    cid, (lead_a,) = seed_campaign(db, ["393331111111"])

    run_worker_api(db, tmp_path / "sess", cid, "verify_only", 1, 1, 15, 40, False)

    assert db.get_lead(lead_a)["status"] == "Verified"
    assert fake.sent == []  # nothing was sent
    assert fake.verified == ["393331111111"]
    assert db.list_send_audit() == []  # verification is not a send


def test_run_api_stops_when_provider_not_ready(tmp_path, monkeypatch):
    db = Database(tmp_path / "worker.db")
    fake = FakeWaProvider(ready=False)
    install_fake_provider(monkeypatch, fake)
    cid, (lead_a,) = seed_campaign(db, ["393331111111"])

    worker = run_worker_api(db, tmp_path / "sess", cid, "auto_send", 1, 1, 15, 40, False)

    assert db.get_campaign(cid)["status"] == "error"
    assert worker.state == "error"
    assert fake.sent == []
    assert db.get_lead(lead_a)["status"] == "Queued"  # untouched


def test_run_api_respects_daily_cap(tmp_path, monkeypatch):
    db = Database(tmp_path / "worker.db")
    fake = FakeWaProvider()
    install_fake_provider(monkeypatch, fake)
    cid, (lead_a, lead_b) = seed_campaign(db, ["393331111111", "393332222222"])

    # Pretend the daily cap was already reached (cap=1, one send already today).
    db.update_lead_status(lead_a, "Sent", record_history=True)

    run_worker_api(db, tmp_path / "sess", cid, "auto_send", 1, 1, 15, 1, False)

    assert fake.sent == []
    assert db.get_lead(lead_b)["status"] == "Queued"  # never attempted


def test_seconds_until_business_hours_helper():
    # 07:00 UTC in December = 08:00 CET -> opens 09:30 CET => 90 minutes
    morning = datetime(2026, 12, 19, 7, 0, tzinfo=timezone.utc)
    assert seconds_until_business_hours(morning, "Europe/Rome", "09:30", "19:30") == 90 * 60

    # 22:00 UTC = 23:00 CET -> next opening tomorrow 09:30 CET => 10.5 hours
    night = datetime(2026, 12, 19, 22, 0, tzinfo=timezone.utc)
    assert seconds_until_business_hours(night, "Europe/Rome", "09:30", "19:30") == int(10.5 * 3600)

    # Inside the window -> minimal positive wait
    midday = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    assert seconds_until_business_hours(midday, "Europe/Rome", "09:30", "19:30") == 1

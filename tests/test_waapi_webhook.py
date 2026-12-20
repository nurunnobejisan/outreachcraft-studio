"""WaAPI webhook, suppression list, and send-audit tests."""

import asyncio

from fastapi.testclient import TestClient

from app.config import DB_PATH
from app.database import Database
from app.main import app
from app.sentiment import is_unsubscribe_request
from app.waapi_webhook import chat_id_to_phone, handle_waapi_webhook

PHONE = "393331234567"
CHAT = f"{PHONE}@c.us"


def make_lead(db: Database, phone: str = PHONE, name: str = "Pizzeria Roma") -> int:
    cid = db.create_campaign("Webhook Campaign")
    ids = db.insert_leads(
        cid,
        [
            {
                "row_index": 1,
                "business_name": name,
                "cleaned_phone": phone,
                "number_type": "Mobile",
                "status": "Sent",
                "included": 1,
                "italian_message": "Ciao, si occupa di SEO locale?",
            }
        ],
    )
    lead_id = ids[0]
    db.create_sequence_step(lead_id, 2, "2026-12-25T10:00:00+00:00", "Follow-up 2")
    db.create_sequence_step(lead_id, 3, "2026-12-29T10:00:00+00:00", "Follow-up 3")
    return lead_id


def incoming_payload(body: str, from_jid: str = CHAT) -> dict:
    return {
        "event": "message",
        "instanceId": "1",
        "data": {
            "message": {
                "fromMe": False,
                "from": from_jid,
                "to": "987654321@c.us",
                "body": body,
                "type": "chat",
                "id": {"_serialized": "false_393331234567@c.us_MSG1"},
            }
        },
    }


def scheduled_sequences(db: Database, lead_id: int) -> int:
    rows = [s for s in db.list_sequences(limit=50) if s["lead_id"] == lead_id]
    return len([r for r in rows if r["status"] == "Scheduled"])


# ── Helpers ──────────────────────────────────────────────────────────────────
def test_chat_id_to_phone():
    assert chat_id_to_phone("393331234567@c.us") == PHONE
    assert chat_id_to_phone("447911123456@lid") == "447911123456"
    assert chat_id_to_phone("00393331234567@c.us") == PHONE
    assert chat_id_to_phone("") == ""


def test_is_unsubscribe_request_keywords():
    assert is_unsubscribe_request("STOP") is True
    assert is_unsubscribe_request("stop.") is True
    assert is_unsubscribe_request("unsubscribe") is True
    assert is_unsubscribe_request("per favore cancellatemi") is True
    assert is_unsubscribe_request("non scrivermi più") is True
    assert is_unsubscribe_request("sì, mi interessa!") is False
    assert is_unsubscribe_request("") is False


# ── Incoming replies ─────────────────────────────────────────────────────────
def test_incoming_reply_updates_sentiment_and_cancels_followups(tmp_path):
    db = Database(tmp_path / "hook.db")
    lead_id = make_lead(db)
    assert scheduled_sequences(db, lead_id) == 2

    result = asyncio.run(
        handle_waapi_webhook(db, incoming_payload("Sì, mi interessa!"), use_ollama=False)
    )

    assert result["status"] == "ok"
    assert result["action"] == "reply"
    assert result["lead_id"] == lead_id
    assert result["sentiment"] == "Interested"

    lead = db.get_lead(lead_id)
    assert lead["reply_sentiment"] == "Interested"
    assert "interessa" in lead["reply_snippet"]
    assert lead["replied_at"]

    # Any reply auto-cancels pending follow-ups
    assert scheduled_sequences(db, lead_id) == 0
    assert lead["followup_status"].startswith("Cancelled")

    events = [e["event_type"] for e in db.get_recent_events(limit=20)]
    assert "inbound_reply" in events
    assert "reply_received" in events


def test_stop_reply_suppresses_number_and_cancels(tmp_path):
    db = Database(tmp_path / "hook.db")
    lead_id = make_lead(db)

    result = asyncio.run(handle_waapi_webhook(db, incoming_payload("STOP"), use_ollama=False))

    assert result["status"] == "ok"
    assert result["sentiment"] == "Unsubscribe"
    assert result["suppressed"] is True
    assert db.is_suppressed(PHONE) is True
    assert scheduled_sequences(db, lead_id) == 0

    entries = db.list_suppressions()
    assert entries[0]["phone"] == PHONE
    assert entries[0]["source"] == "waapi"

    events = [e["event_type"] for e in db.get_recent_events(limit=20)]
    assert "suppressed" in events


def test_outbound_echo_is_ignored(tmp_path):
    db = Database(tmp_path / "hook.db")
    lead_id = make_lead(db)

    payload = incoming_payload("our own message")
    payload["data"]["message"]["fromMe"] = True

    result = asyncio.run(handle_waapi_webhook(db, payload, use_ollama=False))
    assert result["status"] == "ignored"
    assert db.get_lead(lead_id)["reply_sentiment"] == ""


def test_reply_from_unknown_number_is_logged(tmp_path):
    db = Database(tmp_path / "hook.db")
    payload = incoming_payload("ciao", from_jid="393444555666@c.us")

    result = asyncio.run(handle_waapi_webhook(db, payload, use_ollama=False))

    assert result["status"] == "ok"
    assert result["lead_id"] is None
    events = [e["event_type"] for e in db.get_recent_events(limit=20)]
    assert "inbound_reply" in events or "inbound_reply_unknown" in events


def test_instance_mismatch_is_rejected(tmp_path, monkeypatch):
    db = Database(tmp_path / "hook.db")
    monkeypatch.setattr("app.waapi_webhook.env_value", lambda key, default="", path=None: "99")

    result = asyncio.run(handle_waapi_webhook(db, incoming_payload("ciao")))
    assert result["status"] == "rejected"


# ── Delivery status (message_ack) ────────────────────────────────────────────
def test_message_ack_updates_send_audit(tmp_path):
    db = Database(tmp_path / "hook.db")
    lead_id = make_lead(db)
    message_id = "true_393331234567@c.us_AAABBBCCC"
    db.log_send_audit(lead_id, PHONE, "waapi", "sent", message_id=message_id)

    payload = {
        "event": "message_ack",
        "instanceId": "1",
        "data": {
            "acknowledged": 2,
            "message": {"id": {"_serialized": message_id}, "ack": 2, "fromMe": True},
        },
    }
    result = asyncio.run(handle_waapi_webhook(db, payload))

    assert result["status"] == "ok"
    assert result["action"] == "ack"
    assert result["ack"] == "delivered"
    assert result["audit_rows_updated"] == 1
    assert db.list_send_audit()[0]["status"] == "delivered"


def test_message_ack_failed_maps_to_failed(tmp_path):
    db = Database(tmp_path / "hook.db")
    message_id = "true_393331234567@c.us_FAIL"
    db.log_send_audit(None, PHONE, "waapi", "sent", message_id=message_id)

    payload = {
        "event": "message_ack",
        "instanceId": "",
        "data": {"acknowledged": -1, "message": {"id": {"_serialized": message_id}}},
    }
    result = asyncio.run(handle_waapi_webhook(db, payload))
    assert result["ack"] == "failed"
    assert db.list_send_audit()[0]["status"] == "failed"


def test_unknown_event_is_ignored(tmp_path):
    db = Database(tmp_path / "hook.db")
    result = asyncio.run(handle_waapi_webhook(db, {"event": "qr", "instanceId": "", "data": {}}))
    assert result["status"] == "ignored"


# ── Suppression + audit persistence ──────────────────────────────────────────
def test_suppression_list_lifecycle(tmp_path):
    db = Database(tmp_path / "sup.db")

    assert db.is_suppressed("+39 333 123 4567") is False  # formatting tolerated
    assert db.add_suppression(PHONE, reason="unsubscribe", source="waapi", lead_id=1) is True
    assert db.add_suppression(PHONE, reason="again") is False  # idempotent
    assert db.is_suppressed(f"00{PHONE}") is True  # '00' prefix tolerated

    entries = db.list_suppressions()
    assert len(entries) == 1
    assert entries[0]["phone"] == PHONE

    assert db.remove_suppression(PHONE) is True
    assert db.remove_suppression(PHONE) is False
    assert db.is_suppressed(PHONE) is False


def test_send_audit_records_lead_time_provider_status(tmp_path):
    db = Database(tmp_path / "audit.db")
    audit_id = db.log_send_audit(42, PHONE, "waapi", "sent", message_id="m-1", detail="ok")
    assert audit_id > 0
    db.log_send_audit(43, "393339998888", "playwright", "failed", detail="send button not found")

    rows = db.list_send_audit()
    assert len(rows) == 2
    row = rows[0]
    assert row["lead_id"] == 43
    assert row["provider"] == "playwright"
    assert row["status"] == "failed"
    assert row["created_at"]  # timestamp recorded
    assert rows[1]["message_id"] == "m-1"


# ── HTTP endpoints ───────────────────────────────────────────────────────────
def test_webhook_endpoint_accepts_waapi_events():
    client = TestClient(app)
    resp = client.post(
        "/api/webhooks/waapi",
        json={"event": "ready", "instanceId": "", "data": {}},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_provider_endpoints(monkeypatch):
    from app.providers.base import ProviderStatus

    class FakeProvider:
        name = "waapi"

        async def get_status(self):
            return ProviderStatus(True, self.name, "ready", "WaAPI instance is ready")

    monkeypatch.setattr("app.main.get_provider", lambda worker=None, session_dir=None: FakeProvider())
    client = TestClient(app)

    listing = client.get("/api/providers")
    assert listing.status_code == 200
    body = listing.json()
    assert body["active"] in ("playwright", "waapi")
    assert {p["name"] for p in body["providers"]} == {"playwright", "waapi"}

    status = client.get("/api/providers/status")
    assert status.status_code == 200
    assert status.json()["ok"] is True
    assert status.json()["active"] == "waapi"

    bad = client.post("/api/providers/select", json={"provider": "smoke-signal"})
    assert bad.status_code == 400


def test_test_send_blocked_for_suppressed_number():
    client = TestClient(app)
    phone = "393399998888"
    gdb = Database(DB_PATH)
    gdb.add_suppression(phone, reason="test", source="test")

    try:
        resp = client.post(
            "/api/providers/test-send",
            json={"phone": phone, "message": "should not be sent"},
        )
        assert resp.status_code == 409
        assert "suppression" in resp.json()["detail"]
    finally:
        gdb.remove_suppression(phone)

    listing = client.get("/api/suppression")
    assert listing.status_code == 200

    audit = client.get("/api/sends/audit")
    assert audit.status_code == 200
    assert "audit" in audit.json()

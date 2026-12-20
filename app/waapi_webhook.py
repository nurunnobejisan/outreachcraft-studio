"""Inbound WaAPI webhook processing (POST /api/webhooks/waapi).

Handles the two event families WaAPI delivers:

* ``message`` / ``message_create`` — incoming replies. Replies are fed into
  ``app.inbox`` (raw storage + activity feed) and ``app.sentiment``
  (classification, follow-up auto-cancel). Unsubscribe wording or an explicit
  "stop" adds the sender to the global suppression list.
* ``message_ack`` — delivery status transitions (sent/delivered/read/failed)
  which update the matching ``send_audit`` row.

Docs: https://waapi.readme.io/reference/webhooks.md
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.database import Database
from app.envfile import env_value
from app.inbox import record_incoming_reply
from app.sentiment import is_unsubscribe_request, process_incoming_reply

# WaAPI message_ack values (https://waapi.readme.io/reference/message-ack-event.md)
ACK_LABELS: Dict[int, str] = {
    -1: "failed",
    0: "pending",
    1: "sent",
    2: "delivered",
    3: "read",
    4: "played",
}

INBOUND_EVENTS = ("message", "message_create")


def chat_id_to_phone(value: str) -> str:
    """Extract digits from ``393331234567@c.us`` / ``...@lid`` style ids."""
    raw = str(value or "").split("@")[0]
    digits = "".join(ch for ch in raw if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def _extract_reply(payload: Dict[str, Any]) -> Optional[Dict[str, str]]:
    data = payload.get("data") or {}
    message = data.get("message") or {}
    if message.get("fromMe"):
        return None  # our own outbound echo — not a reply
    body = str(message.get("body") or "").strip()
    sender = str(message.get("from") or message.get("author") or "")
    phone = chat_id_to_phone(sender)
    if not phone or not body:
        return None
    return {"phone": phone, "body": body}


async def handle_waapi_webhook(
    db: Database,
    payload: Dict[str, Any],
    use_ollama: bool = True,
) -> Dict[str, Any]:
    """Route a WaAPI webhook event. Returns a JSON-serializable dict."""
    event = str(payload.get("event") or "")
    instance_id = str(payload.get("instanceId") or "")
    expected_instance = env_value("WAAPI_INSTANCE_ID")
    if expected_instance and instance_id and instance_id != expected_instance:
        db.log_event("waapi_webhook_rejected", f"Instance mismatch: {instance_id}")
        return {"status": "rejected", "detail": "Webhook instanceId does not match WAAPI_INSTANCE_ID"}

    if event in INBOUND_EVENTS:
        reply = _extract_reply(payload)
        if not reply:
            return {"status": "ignored", "event": event, "detail": "outbound echo or empty message"}

        phone, body = reply["phone"], reply["body"]
        lead = db.find_lead_by_phone(phone)

        # 1) Feed the raw reply into the inbox (works even without a matched lead).
        record_incoming_reply(db, lead["id"] if lead else None, phone, body, source="waapi")

        if not lead:
            # record_incoming_reply already logged the unknown-sender event.
            return {"status": "ok", "action": "reply", "lead_id": None}

        # 2) Sentiment classification + auto-cancel follow-ups on ANY reply.
        result = await process_incoming_reply(
            db=db,
            lead_id=int(lead["id"]),
            reply_text=body,
            use_ollama=use_ollama,
        )

        # 3) Unsubscribe / stop keywords -> global suppression + hard cancel.
        if result.get("sentiment") == "Unsubscribe" or is_unsubscribe_request(body):
            db.add_suppression(
                phone, reason="Unsubscribe keyword in reply", source="waapi", lead_id=int(lead["id"])
            )
            db.cancel_lead_sequences(int(lead["id"]), reason="Cancelled (Unsubscribe)")
            db.log_event(
                "suppressed",
                f"+{phone} opted out — added to the global suppression list.",
                lead_id=int(lead["id"]),
            )

        return {
            "status": "ok",
            "action": "reply",
            "lead_id": int(lead["id"]),
            "sentiment": result.get("sentiment", ""),
            "suppressed": db.is_suppressed(phone),
        }

    if event == "message_ack":
        data = payload.get("data") or {}
        message = data.get("message") or {}
        raw_ack = data.get("acknowledged", message.get("ack"))
        try:
            ack = int(raw_ack)
        except (TypeError, ValueError):
            ack = 999
        label = ACK_LABELS.get(ack, f"ack_{ack}")

        message_id = ""
        msg_id = message.get("id")
        if isinstance(msg_id, dict):
            message_id = str(msg_id.get("_serialized") or "")
        updated = db.update_audit_status_by_message_id(message_id, label) if message_id else 0
        db.log_event("delivery_status", f"WaAPI {label} (ack={ack})", lead_id=None)
        return {"status": "ok", "action": "ack", "ack": label, "audit_rows_updated": updated}

    return {"status": "ignored", "event": event}

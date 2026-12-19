"""v3 Upgrade 5: Outbound event webhook dispatcher (n8n / Make / Zapier compatible)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict

import httpx

from app.database import Database


async def dispatch_webhook(
    db: Database,
    event_name: str,
    payload: Dict[str, Any],
    max_retries: int = 2,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Send a JSON POST webhook with simple retry logic when WEBHOOK_URL is configured."""
    cfg = db.get_settings()
    url = (cfg.webhook_url or "").strip()
    if not url:
        return {"status": "skipped", "detail": "No webhook URL configured"}

    body = {
        "event": event_name,
        "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "data": payload,
    }
    headers = {"Content-Type": "application/json"}
    if cfg.webhook_secret:
        headers["X-OutreachCraft-Secret"] = cfg.webhook_secret

    last_err = ""
    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, json=body, headers=headers)
                if 200 <= resp.status_code < 300:
                    db.log_event("webhook_sent", f"Webhook '{event_name}' delivered ({resp.status_code}).")
                    return {"status": "sent", "http_status": resp.status_code}
                last_err = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_err = str(exc)[:150]
        if attempt < max_retries:
            await asyncio.sleep(0.5 * (attempt + 1))

    db.log_event("webhook_failed", f"Webhook '{event_name}' failed: {last_err}")
    return {"status": "error", "detail": last_err}

"""WaAPI (https://waapi.app) send provider.

Implements the SendProvider interface over the WaAPI REST API:

  POST {base}/instances/{id}/client/action/send-message   {"chatId", "message"}
  POST {base}/instances/{id}/client/action/send-media     {"chatId", "mediaBase64", "mediaName", "mediaCaption"}
  POST {base}/instances/{id}/client/action/is-registered-user  {"contactId"}
  GET  {base}/instances/{id}/client/status

Auth: ``Authorization: Bearer <WAAPI_TOKEN>`` (token comes from .env only and
is never logged or embedded in error messages).

WaAPI quirk: action failures arrive as HTTP 200 with ``status: "success"`` but
``data.status: "error"`` — ``data.status`` is the authoritative field, so both
the HTTP layer and the envelope are inspected.
"""

from __future__ import annotations

import asyncio
import base64
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

from app.envfile import env_value
from app.providers.base import ProviderStatus, SendProvider, SendResult

DEFAULT_BASE_URL = "https://waapi.app/api/v1"
DEFAULT_TIMEOUT = 20.0
DEFAULT_MAX_RETRIES = 2  # extra attempts -> 3 total
DEFAULT_BACKOFF_BASE = 0.5

_NOT_ON_WHATSAPP_MARKERS = (
    "not registered",
    "not on whatsapp",
    "is not on whatsapp",
    "number is invalid",
    "invalid number",
)


def normalize_e164(phone: str) -> str:
    """Normalize any phone input to digits-only E.164 (no '+', no '00' prefix)."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def to_chat_id(phone: str) -> str:
    """Convert a phone number to the WaAPI individual-chat id: ``<digits>@c.us``."""
    digits = normalize_e164(phone)
    if len(digits) < 7:
        raise ValueError(f"Invalid phone number: {phone!r}")
    return f"{digits}@c.us"


@dataclass
class WaApiConfig:
    """WaAPI connection settings, loaded from the project .env file."""

    token: str = ""
    instance_id: str = ""
    base_url: str = DEFAULT_BASE_URL
    timeout: float = DEFAULT_TIMEOUT
    max_retries: int = DEFAULT_MAX_RETRIES
    backoff_base: float = DEFAULT_BACKOFF_BASE

    @property
    def configured(self) -> bool:
        return bool(self.token and self.instance_id)

    @classmethod
    def from_env(cls, env_path: Optional[Path | str] = None) -> "WaApiConfig":
        base_url = env_value("WAAPI_BASE_URL", DEFAULT_BASE_URL, env_path) or DEFAULT_BASE_URL
        return cls(
            token=env_value("WAAPI_TOKEN", "", env_path),
            instance_id=env_value("WAAPI_INSTANCE_ID", "", env_path),
            base_url=base_url.rstrip("/"),
        )


class WaAPIProvider(SendProvider):
    """Async httpx client for WaAPI with timeout, backoff retries and error mapping."""

    name = "waapi"

    def __init__(
        self,
        config: Optional[WaApiConfig] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        env_path: Optional[Path | str] = None,
    ) -> None:
        self.config = config or WaApiConfig.from_env(env_path)
        self._transport = transport
        self.last_attempts = 0  # diagnostics/tests: attempts used by the last call

    # ── URL helpers ──────────────────────────────────────────────────────────
    def _url(self, path: str) -> str:
        return f"{self.config.base_url}{path}"

    def _action_url(self, action: str) -> str:
        return self._url(f"/instances/{self.config.instance_id}/client/action/{action}")

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.config.token}", "Content-Type": "application/json"}

    # ── Transport with retry + backoff ───────────────────────────────────────
    async def _request(
        self, method: str, url: str, json_body: Optional[Dict[str, Any]] = None
    ) -> Tuple[Optional[int], Dict[str, Any], str]:
        """Perform a request with retries.

        Returns ``(http_status | None, body, failure)`` where ``failure`` is ""
        on a completed HTTP exchange, otherwise "timeout" | "network" |
        "server_error" after every attempt was exhausted.
        """
        attempts = max(1, int(self.config.max_retries) + 1)
        self.last_attempts = 0
        last_failure = "network"
        last_status: Optional[int] = None
        last_body: Dict[str, Any] = {}

        for attempt in range(attempts):
            self.last_attempts += 1
            try:
                async with httpx.AsyncClient(
                    timeout=self.config.timeout, transport=self._transport
                ) as client:
                    resp = await client.request(method, url, json=json_body, headers=self._headers())
            except httpx.TimeoutException:
                last_failure = "timeout"
            except httpx.HTTPError:
                last_failure = "network"
            else:
                body: Dict[str, Any] = {}
                try:
                    parsed = resp.json()
                    if isinstance(parsed, dict):
                        body = parsed
                except Exception:
                    body = {}
                last_status, last_body = resp.status_code, body
                # 4xx (except 429) are terminal — never retried.
                if resp.status_code < 500 and resp.status_code != 429:
                    return resp.status_code, body, ""
                last_failure = "server_error"

            if attempt < attempts - 1:
                delay = self.config.backoff_base * (2 ** attempt) + random.uniform(0, 0.25)
                await asyncio.sleep(delay)

        return last_status, last_body, last_failure

    # ── Result mapping ───────────────────────────────────────────────────────
    @staticmethod
    def _looks_unregistered(text: str) -> bool:
        lowered = (text or "").lower()
        return any(marker in lowered for marker in _NOT_ON_WHATSAPP_MARKERS)

    def _rate_limited(self, body: Dict[str, Any]) -> SendResult:
        retry_after = str((body or {}).get("retryAfter", ""))
        detail = f" (retry after {retry_after}s)" if retry_after else ""
        return SendResult(
            False, self.name, "rate_limited",
            error=f"WaAPI send protection rate limit{detail}", retryable=True,
        )

    @staticmethod
    def _extract_message_id(body: Dict[str, Any]) -> str:
        data = ((body.get("data") or {}).get("data")) or {}
        for container in (data, data.get("_data") or {}):
            msg_id = container.get("id") if isinstance(container, dict) else None
            if isinstance(msg_id, dict) and msg_id.get("_serialized"):
                return str(msg_id["_serialized"])
        return ""

    def _interpret(
        self, status: Optional[int], body: Dict[str, Any], failure: str, action: str
    ) -> SendResult:
        if failure == "timeout":
            return SendResult(False, self.name, "timeout", error="WaAPI request timed out", retryable=True)
        if failure == "network":
            return SendResult(False, self.name, "network_error", error="WaAPI unreachable (network error)", retryable=True)
        if status == 429:
            return self._rate_limited(body)
        if failure == "server_error":
            code = f"HTTP {status}" if status else "no response"
            return SendResult(
                False, self.name, "server_error",
                error=f"WaAPI server error after retries ({code})", retryable=True,
            )

        # Auth / instance level HTTP errors (never retried).
        if status in (401, 403):
            return SendResult(False, self.name, "auth_error", error="WaAPI authentication failed (check WAAPI_TOKEN in .env)")
        if status == 404:
            return SendResult(False, self.name, "instance_not_found", error="WaAPI instance not found (check WAAPI_INSTANCE_ID in .env)")
        if status == 409:
            return SendResult(False, self.name, "not_ready", error="WaAPI instance is not ready (scan the QR / connect the session)")
        if status == 422:
            message = str((body or {}).get("message", "Request rejected by WaAPI"))
            if self._looks_unregistered(message):
                return SendResult(False, self.name, "not_on_whatsapp", error="Number not registered on WhatsApp")
            return SendResult(False, self.name, "rejected", error=message[:180])
        if status is None or status >= 400:
            return SendResult(False, self.name, "failed", error=f"WaAPI {action} failed (HTTP {status})")

        # HTTP 2xx: the envelope decides.
        if str(body.get("status", "")).lower() == "error":
            message = str(body.get("message", "WaAPI rejected the request"))
            if self._looks_unregistered(message):
                return SendResult(False, self.name, "not_on_whatsapp", error="Number not registered on WhatsApp")
            return SendResult(False, self.name, "failed", error=message[:180])

        inner = body.get("data") or {}
        if str(inner.get("status", "")).lower() == "error":
            message = str(inner.get("message", "WaAPI action failed"))
            explanation = str(inner.get("explanation") or "")
            combined = f"{message} {explanation}".strip()
            if self._looks_unregistered(combined):
                return SendResult(False, self.name, "not_on_whatsapp", error="Number not registered on WhatsApp")
            return SendResult(False, self.name, "api_error", error=(message + (f" — {explanation}" if explanation else ""))[:180])

        return SendResult(
            True, self.name, "sent",
            message_id=self._extract_message_id(body),
            raw={"http_status": status},
        )

    # ── SendProvider implementation ──────────────────────────────────────────
    async def send_text(self, phone: str, message: str) -> SendResult:
        if not self.config.configured:
            return SendResult(
                False, self.name, "not_configured",
                error="WaAPI not configured (set WAAPI_TOKEN and WAAPI_INSTANCE_ID in .env)",
            )
        try:
            chat_id = to_chat_id(phone)
        except ValueError as exc:
            return SendResult(False, self.name, "failed", error=str(exc))

        status, body, failure = await self._request(
            "POST",
            self._action_url("send-message"),
            json_body={"chatId": chat_id, "message": message},
        )
        return self._interpret(status, body, failure, "send-message")

    async def send_image(self, phone: str, image_path: str, caption: str = "") -> SendResult:
        if not self.config.configured:
            return SendResult(
                False, self.name, "not_configured",
                error="WaAPI not configured (set WAAPI_TOKEN and WAAPI_INSTANCE_ID in .env)",
            )
        try:
            chat_id = to_chat_id(phone)
        except ValueError as exc:
            return SendResult(False, self.name, "failed", error=str(exc))

        path = Path(image_path)
        if not path.is_file():
            return SendResult(False, self.name, "failed", error=f"Image not found: {path.name}")
        try:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError as exc:
            return SendResult(False, self.name, "failed", error=f"Could not read image: {exc}")

        payload: Dict[str, Any] = {
            "chatId": chat_id,
            "mediaBase64": encoded,
            "mediaName": path.name,
        }
        if caption:
            payload["mediaCaption"] = caption

        status, body, failure = await self._request(
            "POST", self._action_url("send-media"), json_body=payload
        )
        return self._interpret(status, body, failure, "send-media")

    async def get_status(self) -> ProviderStatus:
        if not self.config.configured:
            return ProviderStatus(
                False, self.name, "not_ready",
                "WaAPI not configured (set WAAPI_TOKEN and WAAPI_INSTANCE_ID in .env)",
            )

        status, body, failure = await self._request(
            "GET", self._url(f"/instances/{self.config.instance_id}/client/status")
        )
        if failure == "timeout":
            return ProviderStatus(False, self.name, "error", "WaAPI status check timed out")
        if failure:
            return ProviderStatus(False, self.name, "error", "WaAPI unreachable (network error)")
        if status in (401, 403):
            return ProviderStatus(False, self.name, "error", "WaAPI authentication failed (check WAAPI_TOKEN in .env)")
        if status == 404:
            return ProviderStatus(False, self.name, "error", "WaAPI instance not found (check WAAPI_INSTANCE_ID in .env)")
        if status is None or status >= 400:
            return ProviderStatus(False, self.name, "error", f"WaAPI status check failed (HTTP {status})")

        client_status = body.get("clientStatus") or {}
        instance_state = str(client_status.get("instanceStatus") or client_status.get("status") or "unknown")
        ready = instance_state == "ready"
        return ProviderStatus(
            ok=ready,
            provider=self.name,
            state=instance_state if ready else "not_ready",
            detail=f"WaAPI instance is {instance_state}",
            extra={
                "instance_id": str(client_status.get("instanceId") or self.config.instance_id),
                "instance_name": str(client_status.get("name") or ""),
                "instance_status": instance_state,
                "webhook": str(client_status.get("instanceWebhook") or ""),
                "events": list(client_status.get("instanceEvents") or []),
            },
        )

    async def is_registered(self, phone: str) -> Optional[bool]:
        """Optional helper: check whether a number exists on WhatsApp (None = unknown)."""
        if not self.config.configured:
            return None
        try:
            chat_id = to_chat_id(phone)
        except ValueError:
            return None
        status, body, failure = await self._request(
            "POST", self._action_url("is-registered-user"), json_body={"contactId": chat_id}
        )
        if failure or status != 200:
            return None
        inner = body.get("data") or {}
        if str(inner.get("status", "")).lower() != "success":
            return None
        value = (inner.get("data") or {}).get("isRegisteredUser")
        return bool(value) if isinstance(value, bool) else None

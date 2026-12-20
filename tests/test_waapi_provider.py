"""WaAPI provider tests with mocked httpx responses (success, 4xx, 5xx, timeout)."""

import asyncio
import httpx
import pytest

from app.providers.base import ProviderStatus, SendProvider, SendResult
from app.providers.waapi import (
    DEFAULT_BASE_URL,
    WaAPIProvider,
    WaApiConfig,
    normalize_e164,
    to_chat_id,
)

PHONE = "+39 333 123 4567"
CHAT_ID = "393331234567@c.us"


def make_config(**overrides) -> WaApiConfig:
    defaults = dict(
        token="test-secret-token",
        instance_id="42",
        base_url="https://waapi.test/api/v1",
        timeout=1.0,
        max_retries=2,
        backoff_base=0.001,
    )
    defaults.update(overrides)
    return WaApiConfig(**defaults)


def make_provider(handler, **cfg_overrides) -> WaAPIProvider:
    return WaAPIProvider(
        config=make_config(**cfg_overrides),
        transport=httpx.MockTransport(handler),
    )


def run(coro):
    """Run a coroutine on a fresh loop.

    Leaves that loop as the thread's current loop afterwards (closed, but set):
    on Python 3.9 ``asyncio.run()`` clears the current loop, which would make
    later ``asyncio.Event()`` construction raise RuntimeError.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def success_body(message_id: str = "true_393331234567@c.us_ABC123") -> dict:
    return {
        "status": "success",
        "links": {"self": "https://waapi.test/api/v1/instances/42/client/action/send-message"},
        "data": {
            "status": "success",
            "instanceId": "42",
            "data": {
                "id": {
                    "fromMe": True,
                    "remote": "393331234567@c.us",
                    "id": "ABC123",
                    "_serialized": message_id,
                },
                "body": "hello",
                "ack": 0,
            },
        },
    }


# ── Number / chatId normalization ────────────────────────────────────────────
def test_normalize_e164_strips_formatting():
    assert normalize_e164("+39 333 123 4567") == "393331234567"
    assert normalize_e164("0044 7911 123456") == "447911123456"
    assert normalize_e164("39-333-123-4567") == "393331234567"
    assert normalize_e164("") == ""


def test_to_chat_id_format():
    assert to_chat_id(PHONE) == CHAT_ID
    assert to_chat_id("00393331234567") == CHAT_ID
    with pytest.raises(ValueError):
        to_chat_id("123")


def test_provider_implements_interface():
    provider = make_provider(lambda request: httpx.Response(200, json=success_body()))
    assert isinstance(provider, SendProvider)
    for method in ("send_text", "send_image", "get_status"):
        assert hasattr(provider, method)


# ── Success ──────────────────────────────────────────────────────────────────
def test_send_text_success():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["json"] = json_loads(request)
        return httpx.Response(200, json=success_body())

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "Ciao!"))

    assert result.ok is True
    assert result.status == "sent"
    assert result.message_id == "true_393331234567@c.us_ABC123"
    assert result.error == ""
    assert provider.last_attempts == 1
    assert seen["url"] == "https://waapi.test/api/v1/instances/42/client/action/send-message"
    assert seen["auth"] == "Bearer test-secret-token"  # Bearer auth, token never logged
    assert seen["json"] == {"chatId": CHAT_ID, "message": "Ciao!"}


def json_loads(request: httpx.Request) -> dict:
    import json

    return json.loads(request.content.decode("utf-8"))


def test_send_text_success_despite_wrong_outer_status():
    # WaAPI says the request reached the instance (status: success) but the
    # action itself failed — data.status is authoritative.
    body = success_body()
    body["data"] = {"status": "error", "message": "incorrect chatId format.", "explanation": "missing domain"}
    provider = make_provider(lambda request: httpx.Response(200, json=body))

    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is False
    assert result.status == "api_error"
    assert "chatId" in result.error


# ── 4xx errors (never retried) ───────────────────────────────────────────────
def test_send_text_401_is_auth_error_without_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"message": "Unauthenticated."})

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is False
    assert result.status == "auth_error"
    assert result.retryable is False
    assert "WAAPI_TOKEN" in result.error
    assert calls["n"] == 1
    assert provider.last_attempts == 1
    assert "test-secret-token" not in result.error  # token never leaks into errors


def test_send_text_404_instance_not_found():
    provider = make_provider(
        lambda request: httpx.Response(404, json={"message": "Instance not found"})
    )
    result = run(provider.send_text(PHONE, "hello"))
    assert result.ok is False
    assert result.status == "instance_not_found"


def test_send_text_422_not_registered():
    provider = make_provider(
        lambda request: httpx.Response(
            422, json={"message": "The given number is not registered on WhatsApp."}
        )
    )
    result = run(provider.send_text(PHONE, "hello"))
    assert result.ok is False
    assert result.status == "not_on_whatsapp"


def test_send_text_429_rate_limited_after_retries():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            429,
            json={"status": "error", "reason": "send_paced", "retryAfter": 60, "message": "slow down"},
            headers={"Retry-After": "60"},
        )

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is False
    assert result.status == "rate_limited"
    assert result.retryable is True
    assert "60" in result.error
    assert calls["n"] == 3  # retried with backoff


# ── 5xx errors (retried with backoff) ────────────────────────────────────────
def test_send_text_5xx_retries_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, json={"message": "upstream down"})
        return httpx.Response(200, json=success_body())

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is True
    assert result.status == "sent"
    assert calls["n"] == 3
    assert provider.last_attempts == 3


def test_send_text_5xx_exhausted_is_server_error():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, json={"message": "boom"})

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is False
    assert result.status == "server_error"
    assert result.retryable is True
    assert "HTTP 500" in result.error
    assert calls["n"] == 3  # 1 attempt + 2 retries


# ── Timeouts (retried with backoff) ──────────────────────────────────────────
def test_send_text_timeout_is_retried_then_fails():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("simulated timeout")

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))

    assert result.ok is False
    assert result.status == "timeout"
    assert result.retryable is True
    assert "timed out" in result.error.lower()
    assert calls["n"] == 3


def test_send_text_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = make_provider(handler)
    result = run(provider.send_text(PHONE, "hello"))
    assert result.ok is False
    assert result.status == "network_error"
    assert provider.last_attempts == 3


# ── Not configured ───────────────────────────────────────────────────────────
def test_send_text_without_credentials_fails_fast():
    provider = WaAPIProvider(config=WaApiConfig(token="", instance_id=""))
    result = run(provider.send_text(PHONE, "hello"))
    assert result.ok is False
    assert result.status == "not_configured"
    assert ".env" in result.error
    assert provider.last_attempts == 0


def test_get_status_without_credentials():
    provider = WaAPIProvider(config=WaApiConfig(token="", instance_id=""))
    status = run(provider.get_status())
    assert status.ok is False
    assert status.state == "not_ready"
    assert status.provider == "waapi"


# ── get_status ───────────────────────────────────────────────────────────────
def test_get_status_ready():
    body = {
        "status": "success",
        "clientStatus": {
            "status": "success",
            "instanceId": "42",
            "name": "Outreach Instance",
            "instanceStatus": "ready",
            "instanceWebhook": "https://example.com/api/webhooks/waapi",
            "instanceEvents": ["message", "message_ack"],
        },
    }
    provider = make_provider(lambda request: httpx.Response(200, json=body))
    status = run(provider.get_status())

    assert status.ok is True
    assert status.state == "ready"
    assert status.extra["instance_status"] == "ready"
    assert status.extra["instance_name"] == "Outreach Instance"
    assert "test-secret-token" not in status.detail


def test_get_status_qr_pending():
    body = {
        "status": "success",
        "clientStatus": {"instanceId": "42", "instanceStatus": "qr"},
    }
    provider = make_provider(lambda request: httpx.Response(200, json=body))
    status = run(provider.get_status())
    assert status.ok is False
    assert status.state == "not_ready"
    assert "qr" in status.detail


def test_get_status_auth_failure():
    provider = make_provider(lambda request: httpx.Response(401, json={"message": "nope"}))
    status = run(provider.get_status())
    assert status.ok is False
    assert status.state == "error"
    assert "WAAPI_TOKEN" in status.detail


# ── send_image ───────────────────────────────────────────────────────────────
def test_send_image_success_uses_base64_and_caption(tmp_path):
    image = tmp_path / "audit.png"
    image.write_bytes(b"\x89PNG-fake-bytes")

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["json"] = json_loads(request)
        return httpx.Response(200, json=success_body())

    provider = make_provider(handler)
    result = run(provider.send_image(PHONE, str(image), caption="Mini audit gratuito"))

    assert result.ok is True
    assert result.status == "sent"
    assert seen["json"]["chatId"] == CHAT_ID
    assert seen["json"]["mediaName"] == "audit.png"
    assert seen["json"]["mediaCaption"] == "Mini audit gratuito"
    assert seen["json"]["mediaBase64"]  # base64 payload present
    assert "mediaUrl" not in seen["json"]


def test_send_image_missing_file():
    provider = make_provider(lambda request: httpx.Response(200, json=success_body()))
    result = run(provider.send_image(PHONE, "/nonexistent/image.png"))
    assert result.ok is False
    assert result.status == "failed"
    assert "not found" in result.error.lower()


# ── Config loading from .env ─────────────────────────────────────────────────
def test_config_from_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "SEND_PROVIDER=waapi\n"
        "WAAPI_TOKEN=super-secret\n"
        "WAAPI_INSTANCE_ID=77\n"
        "WAAPI_BASE_URL=https://custom.waapi.host/api/v1\n"
    )
    config = WaApiConfig.from_env(env_file)
    assert config.token == "super-secret"
    assert config.instance_id == "77"
    assert config.base_url == "https://custom.waapi.host/api/v1"
    assert config.configured is True


def test_config_defaults_when_env_missing(tmp_path):
    config = WaApiConfig.from_env(tmp_path / ".env")
    assert config.configured is False
    assert config.base_url == DEFAULT_BASE_URL

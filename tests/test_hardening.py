"""Unit tests for backend hardening: security/tracing middleware and rate limiter."""

from fastapi.testclient import TestClient

from app.main import app
from app.middleware import SlidingWindowRateLimiter


def test_security_and_tracing_headers_on_health():
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "3.0.0"
    assert "X-Request-ID" in resp.headers
    assert "X-Process-Time-Ms" in resp.headers
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_sliding_window_rate_limiter():
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
    assert limiter.allow("127.0.0.1") is True
    assert limiter.allow("127.0.0.1") is True
    assert limiter.allow("127.0.0.1") is False
    assert limiter.allow("10.0.0.1") is True

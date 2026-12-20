"""End-to-end API integration tests for hardened OutreachCraft Studio v3 endpoints."""

import asyncio

from fastapi.testclient import TestClient

from app.email_fallback import scrape_website_email
from app.main import app


def test_system_status_endpoint():
    client = TestClient(app)
    resp = client.get("/api/system/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["version"] == "3.0.0"
    assert data["db_connected"] is True
    assert "db_stats" in data
    assert "python" in data


def test_upload_rejects_invalid_extension_and_empty_file():
    client = TestClient(app)
    bad = client.post(
        "/api/upload",
        files={"file": ("malware.exe", b"hello", "application/octet-stream")},
    )
    assert bad.status_code == 400
    assert "Unsupported file type" in bad.json()["detail"]

    empty = client.post(
        "/api/upload",
        files={"file": ("leads.csv", b"", "text/csv")},
    )
    assert empty.status_code == 400
    assert "empty" in empty.json()["detail"].lower()


def test_email_scraper_blocks_ssrf_urls():
    result = asyncio.run(scrape_website_email("http://127.0.0.1:8000/api/health"))
    assert result is None
    result_file = asyncio.run(scrape_website_email("file:///etc/passwd"))
    assert result_file is None

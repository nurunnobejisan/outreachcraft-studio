"""Unit tests for SSRF URL guard, upload validation, DB stats, and hot SQLite backup."""

from app.database import Database
from app.validation import is_safe_external_url, sanitize_filename, validate_upload_file


def test_sanitize_and_validate_upload():
    assert sanitize_filename("../../etc/passwd.csv") == "passwd.csv"
    ok, name = validate_upload_file("leads export.xlsx", 1024)
    assert ok is True
    assert name == "leads_export.xlsx"

    bad_ext, _ = validate_upload_file("script.exe", 500)
    assert bad_ext is False

    empty, _ = validate_upload_file("empty.csv", 0)
    assert empty is False

    too_big, _ = validate_upload_file("huge.csv", 20 * 1024 * 1024)
    assert too_big is False


def test_ssrf_guard():
    assert is_safe_external_url("https://www.ristorantemilano.it") is True
    assert is_safe_external_url("http://127.0.0.1:8000/api/health") is False
    assert is_safe_external_url("http://localhost/admin") is False
    assert is_safe_external_url("http://169.254.169.254/latest/meta-data") is False
    assert is_safe_external_url("http://192.168.1.1") is False
    assert is_safe_external_url("file:///etc/passwd") is False


def test_db_ping_stats_and_hot_backup(tmp_path):
    db = Database(tmp_path / "src.db")
    assert db.ping() is True
    cid = db.create_campaign("Hardening Test")
    db.insert_leads(cid, [{"business_name": "Cafe Roma", "cleaned_phone": "393471234567", "number_type": "Mobile"}])
    stats = db.get_db_stats()
    assert stats["campaigns"] == 1
    assert stats["leads"] == 1
    assert stats["queued_leads"] == 1

    backup_file = db.backup_database(tmp_path / "backups")
    assert backup_file.exists()
    assert backup_file.stat().st_size > 0

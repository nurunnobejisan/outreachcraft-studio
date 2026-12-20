"""Backend security & input validation helpers for OutreachCraft Studio."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from urllib.parse import urlparse

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_UPLOAD_EXTENSIONS = {".csv", ".xlsx", ".xls"}

_BLOCKED_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"}


def sanitize_filename(name: str, fallback: str = "upload.csv") -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    base = Path(name or fallback).name
    cleaned = re.sub(r"[^a-zA-Z0-9._\-]", "_", base).strip("._")
    return cleaned or fallback


def validate_upload_file(filename: str, size_bytes: int) -> tuple[bool, str]:
    """Validate uploaded spreadsheet extension and file size."""
    safe = sanitize_filename(filename)
    ext = Path(safe).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return False, f"Unsupported file type '{ext}'. Allowed: .csv, .xlsx, .xls"
    if size_bytes <= 0:
        return False, "Uploaded file is empty."
    if size_bytes > MAX_UPLOAD_BYTES:
        mb = size_bytes / (1024 * 1024)
        return False, f"File too large ({mb:.1f} MB). Maximum allowed size is 15 MB."
    return True, safe


def is_safe_external_url(url: str) -> bool:
    """Guard against SSRF by allowing only public http/https URLs."""
    raw = (url or "").strip()
    if not raw:
        return False
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https"}:
            return False
        host = (parsed.hostname or "").strip().lower()
        if not host or host in _BLOCKED_HOSTNAMES:
            return False
        # Block literal private, loopback, link-local, and multicast IPs
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        except ValueError:
            # Domain name (not an IP literal)
            if host.endswith(".local") or host.endswith(".internal"):
                return False
        return True
    except Exception:
        return False

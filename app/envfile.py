"""Strict .env file reader for provider configuration.

WAAPI_TOKEN, WAAPI_INSTANCE_ID, WAAPI_BASE_URL and SEND_PROVIDER are read from
the project `.env` file only — never hardcoded, never read from process env,
and the token value is never logged or echoed back to API clients.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def parse_env_file(path: Optional[Path | str] = None) -> Dict[str, str]:
    """Parse a dotenv-style file into a dict. Comments and blank lines are skipped."""
    env_path = Path(path) if path else ENV_PATH
    values: Dict[str, str] = {}
    try:
        raw_text = env_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values

    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LINE_RE.match(stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value.strip()
    return values


def env_value(key: str, default: str = "", path: Optional[Path | str] = None) -> str:
    """Return a stripped value for `key` from the .env file (or `default`)."""
    return parse_env_file(path).get(key, default).strip()


def set_env_value(key: str, value: str, path: Optional[Path | str] = None) -> Path:
    """Create/rewrite `KEY=value` in the .env file, preserving every other line."""
    env_path = Path(path) if path else ENV_PATH
    env_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []

    replacement = f"{key}={value}"
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(key)}\s*=.*$")
    replaced = False
    for idx, line in enumerate(lines):
        if pattern.match(line):
            lines[idx] = replacement
            replaced = True
            break
    if not replaced:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(replacement)

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env_path

"""Provider factory: picks the active WhatsApp send backend from .env (SEND_PROVIDER).

`SEND_PROVIDER` is read from the project `.env` file only — supported values:
``playwright`` (default, existing WhatsApp Web worker) and ``waapi``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional

from app.envfile import env_value
from app.providers.base import SendProvider
from app.providers.waapi import WaAPIProvider

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.worker import CampaignWorker

VALID_PROVIDERS = ("playwright", "waapi")
DEFAULT_PROVIDER = "playwright"


def active_provider_name() -> str:
    """Return the configured SEND_PROVIDER from .env (lowercased, validated)."""
    value = env_value("SEND_PROVIDER", DEFAULT_PROVIDER).lower()
    return value if value in VALID_PROVIDERS else DEFAULT_PROVIDER


def get_provider(
    name: Optional[str] = None,
    worker: Optional["CampaignWorker"] = None,
    session_dir=None,
) -> SendProvider:
    """Instantiate the provider for `name` (defaults to SEND_PROVIDER from .env)."""
    selected = (name or active_provider_name()).lower()
    if selected == "waapi":
        return WaAPIProvider()

    # Lazy import: playwright_provider imports app.worker, which imports this package.
    from app.providers.playwright_provider import PlaywrightProvider

    if worker is None:
        raise ValueError("PlaywrightProvider requires the campaign worker instance")
    return PlaywrightProvider(worker, session_dir=session_dir)


def provider_catalog() -> List[Dict[str, object]]:
    """Static catalog for the settings UI (no secrets, no network calls)."""
    waapi_configured = bool(
        env_value("WAAPI_TOKEN") and env_value("WAAPI_INSTANCE_ID")
    )
    return [
        {
            "name": "playwright",
            "label": "Playwright (WhatsApp Web)",
            "configured": True,
        },
        {
            "name": "waapi",
            "label": "WaAPI (waapi.app)",
            "configured": waapi_configured,
        },
    ]

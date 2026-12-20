"""SendProvider interface shared by every WhatsApp sending backend."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class SendResult:
    """Uniform outcome of a send attempt (never contains credentials)."""

    ok: bool
    provider: str
    status: str  # sent | failed | timeout | auth_error | not_on_whatsapp | ...
    message_id: str = ""
    error: str = ""
    retryable: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderStatus:
    """Connection/health snapshot returned by `get_status()`."""

    ok: bool
    provider: str
    state: str  # ready | not_ready | error | <waapi instance status>
    detail: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


class SendProvider(ABC):
    """Minimal interface every sending provider must implement."""

    name: str = "base"

    @abstractmethod
    async def send_text(self, phone: str, message: str) -> SendResult:
        """Send a plain-text message to an E.164 phone number."""

    @abstractmethod
    async def send_image(self, phone: str, image_path: str, caption: str = "") -> SendResult:
        """Send a local image file with an optional caption."""

    @abstractmethod
    async def get_status(self) -> ProviderStatus:
        """Report whether the provider is configured and ready to send."""

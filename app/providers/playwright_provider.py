"""Playwright send provider — wraps the existing WhatsApp Web automation worker.

The heavy lifting (QR login, chat detection, send-button selectors, invalid
number modal detection) lives in `app.worker.CampaignWorker`; this adapter
exposes those helpers through the shared `SendProvider` interface so the rest
of the app can treat Playwright and WaAPI interchangeably.
"""

from __future__ import annotations

import asyncio
import random
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional

from playwright.async_api import async_playwright

from app.providers.base import ProviderStatus, SendProvider, SendResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.worker import CampaignWorker

DEFAULT_SESSION_DIR = Path("wa_session")


class PlaywrightProvider(SendProvider):
    """One-shot WhatsApp Web sender reusing CampaignWorker's browser helpers."""

    name = "playwright"

    def __init__(self, worker: "CampaignWorker", session_dir: Optional[Path] = None) -> None:
        self.worker = worker
        self.session_dir = Path(session_dir) if session_dir else DEFAULT_SESSION_DIR

    # ── Browser plumbing ─────────────────────────────────────────────────────
    def _launch_kwargs(self, headless: bool) -> Dict[str, Any]:
        return {
            "user_data_dir": str(self.session_dir),
            "headless": headless,
            "viewport": {"width": 1280, "height": 840},
            "args": ["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        }

    async def _open_page(self, headless: bool = False):
        """Launch the persistent context and yield (context, page)."""
        self.session_dir.mkdir(parents=True, exist_ok=True)
        for lock_name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            lock_file = self.session_dir / lock_name
            if lock_file.exists() or lock_file.is_symlink():
                try:
                    lock_file.unlink()
                except OSError:
                    pass

        playwright = await async_playwright().start()
        try:
            try:
                context = await playwright.chromium.launch_persistent_context(
                    **self._launch_kwargs(headless)
                )
            except Exception:
                context = await playwright.chromium.launch_persistent_context(
                    channel="chrome", **self._launch_kwargs(headless)
                )
        except Exception:
            await playwright.stop()
            raise

        page = context.pages[0] if context.pages else await context.new_page()
        return playwright, context, page

    async def _send_through_page(
        self, phone: str, message: str, headless: bool = False
    ) -> SendResult:
        digits = "".join(ch for ch in str(phone) if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        if len(digits) < 7:
            return SendResult(False, self.name, "failed", error=f"Invalid phone number: {phone!r}")

        playwright = context = None
        try:
            playwright, context, page = await self._open_page(headless)
        except Exception as exc:
            return SendResult(False, self.name, "failed", error=f"Could not start browser: {exc}")

        try:
            if not await self.worker._wait_for_login(page):
                return SendResult(
                    False, self.name, "not_ready",
                    error="WhatsApp Web session not logged in (scan the QR code first)",
                )

            encoded_msg = urllib.parse.quote(message, safe="")
            url = f"https://web.whatsapp.com/send?phone={digits}&text={encoded_msg}"
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            outcome = await self.worker._wait_for_chat_or_invalid(page, timeout_sec=25)

            if outcome == "invalid":
                return SendResult(False, self.name, "not_on_whatsapp", error="Number not registered on WhatsApp")
            if outcome != "composer":
                return SendResult(False, self.name, "failed", error=f"Could not open chat ({outcome})")

            await asyncio.sleep(random.uniform(2.0, 4.0))
            clicked = await self.worker._click_send(page)
            if not clicked:
                return SendResult(False, self.name, "failed", error="Send button not found")
            await asyncio.sleep(2.0)
            return SendResult(True, self.name, "sent")
        except Exception as exc:
            return SendResult(False, self.name, "failed", error=str(exc)[:180])
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    pass

    # ── SendProvider implementation ──────────────────────────────────────────
    async def send_text(self, phone: str, message: str) -> SendResult:
        return await self._send_through_page(phone, message)

    async def send_image(self, phone: str, image_path: str, caption: str = "") -> SendResult:
        """Best-effort media send via WhatsApp Web's hidden file input."""
        digits = "".join(ch for ch in str(phone) if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        path = Path(image_path)
        if not path.is_file():
            return SendResult(False, self.name, "failed", error=f"Image not found: {path.name}")

        playwright = context = None
        try:
            playwright, context, page = await self._open_page(headless=False)
        except Exception as exc:
            return SendResult(False, self.name, "failed", error=f"Could not start browser: {exc}")

        try:
            if not await self.worker._wait_for_login(page):
                return SendResult(
                    False, self.name, "not_ready",
                    error="WhatsApp Web session not logged in (scan the QR code first)",
                )

            await page.goto(
                f"https://web.whatsapp.com/send?phone={digits}",
                wait_until="domcontentloaded",
                timeout=45000,
            )
            outcome = await self.worker._wait_for_chat_or_invalid(page, timeout_sec=25)
            if outcome == "invalid":
                return SendResult(False, self.name, "not_on_whatsapp", error="Number not registered on WhatsApp")
            if outcome != "composer":
                return SendResult(False, self.name, "failed", error=f"Could not open chat ({outcome})")

            file_inputs = await page.query_selector_all('input[type="file"]')
            if not file_inputs:
                return SendResult(False, self.name, "failed", error="Attach button not found")
            await file_inputs[0].set_input_files(str(path))
            await asyncio.sleep(3.0)

            if caption:
                for sel in (
                    'div[contenteditable="true"][data-tab="10"]',
                    'div[aria-label="Add a caption..."]',
                    'div[contenteditable="true"][data-tab="11"]',
                ):
                    box = await page.query_selector(sel)
                    if box:
                        await box.click()
                        await page.keyboard.type(caption, delay=25)
                        break

            clicked = await self.worker._click_send(page)
            if not clicked:
                return SendResult(False, self.name, "failed", error="Send button not found after attaching image")
            await asyncio.sleep(2.0)
            return SendResult(True, self.name, "sent")
        except Exception as exc:
            return SendResult(False, self.name, "failed", error=str(exc)[:180])
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    pass

    async def get_status(self) -> ProviderStatus:
        profile_ready = any(
            (self.session_dir / marker).exists()
            for marker in ("Default", "Local State", "Network")
        )
        worker_state = getattr(self.worker, "state", "unknown")
        detail = (
            "WhatsApp Web session profile found"
            if profile_ready
            else "No WhatsApp Web session yet — a QR scan will be required on first send"
        )
        return ProviderStatus(
            ok=profile_ready,
            provider=self.name,
            state="ready" if profile_ready else "not_ready",
            detail=detail,
            extra={"session_dir": str(self.session_dir), "worker_state": worker_state},
        )

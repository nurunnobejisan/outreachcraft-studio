"""Async Playwright WhatsApp Web automation worker & anti-ban scheduler."""

from __future__ import annotations

import asyncio
import random
import urllib.parse
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from playwright.async_api import Page, async_playwright

from app.database import Database
from app.providers import active_provider_name, get_provider
from app.scheduler import is_within_business_hours, seconds_until_business_hours

SESSION_DIR = Path("wa_session")

SEND_BUTTON_SELECTORS = [
    'button[aria-label="Send"]',
    'button[aria-label="Invia"]',
    'span[data-icon="send"]',
    'span[data-icon="wds-ic-send-filled"]',
    'footer button[data-tab="11"]',
]

COMPOSER_SELECTORS = [
    'div[contenteditable="true"][data-tab="10"]',
    'footer div[contenteditable="true"]',
    'div[role="textbox"][contenteditable="true"]',
]

INVALID_NUMBER_PHRASES = (
    "phone number shared via url is invalid",
    "il numero di telefono condiviso tramite url non è valido",
    "il numero di telefono condiviso tramite url non e valido",
    "numero non valido",
    "is invalid",
    "non è su whatsapp",
    "not on whatsapp",
)


class CampaignWorker:
    """Manages a single background Playwright WhatsApp Web campaign."""

    def __init__(self, db: Database, session_dir: Path = SESSION_DIR) -> None:
        self.db = db
        self.session_dir = session_dir
        self._task: Optional[asyncio.Task[None]] = None
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self._stop_requested = False

        self.active_campaign_id: Optional[int] = None
        self.state: str = "idle"  # idle, starting, waiting_qr, running, paused, cooldown, stopping, completed, error
        self.current_lead_id: Optional[int] = None
        self.current_lead_name: str = ""
        self.batch_counter: int = 0
        self.cooldown_remaining: int = 0
        self.logs: Deque[str] = deque(maxlen=400)

    def log(self, message: str, level: str = "INFO") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] [{level}] {message}"
        self.logs.append(line)

    def get_status(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "active_campaign_id": self.active_campaign_id,
            "current_lead_id": self.current_lead_id,
            "current_lead_name": self.current_lead_name,
            "batch_counter": self.batch_counter,
            "cooldown_remaining": self.cooldown_remaining,
            "sent_today": self.db.get_sent_today_count(),
            "logs": list(self.logs),
        }

    def pause(self) -> None:
        if self.state in ("running", "cooldown"):
            self._pause_event.clear()
            self.state = "paused"
            self.log("Campaign paused by user.", "WARN")

    def resume(self) -> None:
        if self.state == "paused":
            self._pause_event.set()
            self.state = "running"
            self.log("Campaign resumed by user.", "INFO")

    def stop(self) -> None:
        self._stop_requested = True
        self._pause_event.set()
        if self.state not in ("idle", "completed"):
            self.state = "stopping"
            self.log("Emergency stop requested. Halting safely...", "WARN")

    async def start_campaign(
        self,
        campaign_id: int,
        execution_mode: str = "auto_send",
        min_delay: int = 28,
        max_delay: int = 52,
        batch_size: int = 15,
        daily_cap: int = 40,
        headless: bool = False,
    ) -> bool:
        if self._task and not self._task.done():
            self.log("A campaign is already running.", "WARN")
            return False

        self._stop_requested = False
        self._pause_event.set()
        self.active_campaign_id = campaign_id
        self.batch_counter = 0
        self.cooldown_remaining = 0
        self.state = "starting"
        self.logs.clear()

        provider_name = active_provider_name()
        self.log(
            f"Launching campaign #{campaign_id} (mode={execution_mode}, delay={min_delay}-{max_delay}s, "
            f"cap={daily_cap}/day, provider={provider_name})."
        )

        runner = self._run_api if provider_name == "waapi" else self._run
        self._task = asyncio.create_task(
            runner(
                campaign_id=campaign_id,
                execution_mode=execution_mode,
                min_delay=max(5, int(min_delay)),
                max_delay=max(int(min_delay), int(max_delay)),
                batch_size=max(1, int(batch_size)),
                daily_cap=max(1, int(daily_cap)),
                headless=headless,
            )
        )
        return True

    async def _sleep_interruptible(self, seconds: int, track_cooldown: bool = False) -> bool:
        """Sleep up to `seconds`, honoring pause and emergency stop."""
        remaining = max(0, int(seconds))
        while remaining > 0:
            if self._stop_requested:
                return False
            await self._pause_event.wait()
            if self._stop_requested:
                return False
            if track_cooldown:
                self.cooldown_remaining = remaining
            await asyncio.sleep(1)
            remaining -= 1
        if track_cooldown:
            self.cooldown_remaining = 0
        return True

    async def _ensure_business_hours(self) -> bool:
        """Block (pause/stop aware) until inside the configured business window.

        Returns False when the campaign was stopped while waiting.
        """
        cfg = self.db.get_settings()
        logged = False
        while True:
            if self._stop_requested:
                return False
            if is_within_business_hours(
                tz_name=cfg.timezone,
                start_str=cfg.business_hour_start,
                end_str=cfg.business_hour_end,
            ):
                if self.state == "cooldown":
                    self.state = "running"
                return True

            if not logged:
                wait = seconds_until_business_hours(
                    tz_name=cfg.timezone,
                    start_str=cfg.business_hour_start,
                    end_str=cfg.business_hour_end,
                )
                self.log(
                    f"Outside business hours ({cfg.business_hour_start}-{cfg.business_hour_end} "
                    f"{cfg.timezone}). Waiting ~{wait // 60}m {wait % 60}s before sending.",
                    "WARN",
                )
                logged = True
                self.state = "cooldown"

            ok = await self._sleep_interruptible(30, track_cooldown=True)
            if not ok:
                return False
            if self.state == "cooldown":
                self.state = "running"

    async def _wait_for_login(self, page: Page) -> bool:
        self.state = "waiting_qr"
        self.log("Opening WhatsApp Web... Please scan QR code if prompted (90s timeout).")
        await page.goto("https://web.whatsapp.com", wait_until="domcontentloaded", timeout=60000)

        for _ in range(90):
            if self._stop_requested:
                return False
            try:
                pane = await page.query_selector("#pane-side")
                if pane:
                    self.log("WhatsApp Web session ready (#pane-side detected).")
                    return True
            except Exception:
                pass
            await asyncio.sleep(1)

        self.log("Timed out waiting for WhatsApp Web QR login.", "ERROR")
        return False

    async def _detect_invalid_modal(self, page: Page) -> bool:
        try:
            body_text = await page.evaluate("() => (document.body.innerText || '').toLowerCase()")
            return any(phrase in body_text for phrase in INVALID_NUMBER_PHRASES)
        except Exception:
            return False

    async def _wait_for_chat_or_invalid(self, page: Page, timeout_sec: int = 25) -> str:
        """Return 'composer', 'invalid', or 'timeout'."""
        for _ in range(timeout_sec * 2):
            if self._stop_requested:
                return "stopped"
            if await self._detect_invalid_modal(page):
                # Dismiss the OK button if present
                try:
                    ok_btn = await page.query_selector('button:has-text("OK"), div[role="button"]:has-text("OK")')
                    if ok_btn:
                        await ok_btn.click()
                except Exception:
                    pass
                return "invalid"
            for sel in COMPOSER_SELECTORS:
                try:
                    el = await page.query_selector(sel)
                    if el:
                        return "composer"
                except Exception:
                    continue
            await asyncio.sleep(0.5)
        return "timeout"

    async def _click_send(self, page: Page) -> bool:
        # Try explicit send buttons first
        for sel in SEND_BUTTON_SELECTORS:
            try:
                btn = await page.query_selector(sel)
                if btn:
                    await btn.click()
                    return True
            except Exception:
                continue

        # Fallback: press Enter inside the active message composer
        for sel in COMPOSER_SELECTORS:
            try:
                box = await page.query_selector(sel)
                if box:
                    await box.focus()
                    await page.keyboard.press("Enter")
                    return True
            except Exception:
                continue

        return False

    async def _run(
        self,
        campaign_id: int,
        execution_mode: str,
        min_delay: int,
        max_delay: int,
        batch_size: int,
        daily_cap: int,
        headless: bool,
    ) -> None:
        self.db.update_campaign_status(campaign_id, "running")
        leads = [
            l
            for l in self.db.get_campaign_leads(campaign_id)
            if l.get("included") and l.get("status") == "Queued" and l.get("cleaned_phone")
        ]

        if not leads:
            self.log("No queued leads eligible for execution.", "WARN")
            self.db.update_campaign_status(campaign_id, "completed")
            self.state = "completed"
            return

        self.session_dir.mkdir(parents=True, exist_ok=True)
        for lock_name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            lock_file = self.session_dir / lock_name
            if lock_file.exists() or lock_file.is_symlink():
                try:
                    lock_file.unlink()
                    self.log(f"Removed stale browser lock: {lock_name}")
                except Exception:
                    pass

        context = None

        try:
            async with async_playwright() as p:
                launch_kwargs = {
                    "user_data_dir": str(self.session_dir),
                    "headless": headless,
                    "viewport": {"width": 1280, "height": 840},
                    "args": [
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                    ],
                }
                try:
                    context = await p.chromium.launch_persistent_context(**launch_kwargs)
                except Exception as first_err:
                    self.log(
                        f"Default Chromium launch failed ({first_err}). Retrying with system Google Chrome...",
                        "WARN",
                    )
                    context = await p.chromium.launch_persistent_context(
                        channel="chrome", **launch_kwargs
                    )
                page = context.pages[0] if context.pages else await context.new_page()

                logged_in = await self._wait_for_login(page)
                if not logged_in:
                    self.db.update_campaign_status(campaign_id, "error")
                    self.state = "error"
                    return

                self.state = "running"

                for idx, lead in enumerate(leads):
                    if self._stop_requested:
                        break
                    await self._pause_event.wait()
                    if self._stop_requested:
                        break

                    # Enforce daily cap on actual sends/drafts
                    sent_today = self.db.get_sent_today_count()
                    if execution_mode in ("auto_send", "draft") and sent_today >= daily_cap:
                        self.log(
                            f"Daily cap reached ({sent_today}/{daily_cap}). Stopping campaign safely.",
                            "WARN",
                        )
                        break

                    # Business-hours guard (Europe/Rome by default) for real sends
                    if execution_mode == "auto_send" and not await self._ensure_business_hours():
                        break

                    lead_id = int(lead["id"])
                    phone = str(lead["cleaned_phone"])
                    name = str(lead.get("business_name") or phone)
                    msg = str(lead.get("italian_message") or "")

                    self.current_lead_id = lead_id
                    self.current_lead_name = name

                    # Global suppression: never message unsubscribed numbers
                    if self.db.is_suppressed(phone):
                        self.db.update_lead_status(
                            lead_id, "Suppressed", error_message="Unsubscribed / suppressed number"
                        )
                        self.db.log_send_audit(
                            lead_id, phone, "playwright", "suppressed", detail="On suppression list"
                        )
                        self.log(
                            f"{name} (+{phone}) -> Suppressed (unsubscribed). Skipped.", "WARN"
                        )
                        continue

                    self.db.update_lead_status(lead_id, "Sending...")
                    self.log(f"[{idx + 1}/{len(leads)}] Opening chat for {name} (+{phone})...")

                    encoded_msg = urllib.parse.quote(msg, safe="")
                    url = (
                        f"https://web.whatsapp.com/send?phone={phone}"
                        if execution_mode == "verify_only"
                        else f"https://web.whatsapp.com/send?phone={phone}&text={encoded_msg}"
                    )

                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        outcome = await self._wait_for_chat_or_invalid(page, timeout_sec=25)

                        if outcome == "stopped":
                            self.db.update_lead_status(lead_id, "Queued")
                            break

                        if outcome == "invalid":
                            self.db.update_lead_status(
                                lead_id, "No WhatsApp", error_message="Number not registered on WhatsApp"
                            )
                            self.log(f"{name} (+{phone}) -> No WhatsApp.", "WARN")
                            continue

                        if outcome == "timeout":
                            self.db.update_lead_status(
                                lead_id, "Failed", error_message="Timed out loading WhatsApp chat"
                            )
                            self.log(f"{name} (+{phone}) -> Timeout loading chat.", "ERROR")
                            continue

                        if execution_mode == "verify_only":
                            self.db.update_lead_status(lead_id, "Verified")
                            self.log(f"{name} (+{phone}) -> Active on WhatsApp (verified).")
                        elif execution_mode == "draft":
                            self.db.update_lead_status(lead_id, "Drafted", record_history=True)
                            self.log(f"{name} (+{phone}) -> Drafted (ready for review).")
                            self.batch_counter += 1
                        else:
                            # Human-like pause before clicking Send
                            await asyncio.sleep(random.uniform(2.0, 4.0))
                            clicked = await self._click_send(page)
                            if clicked:
                                await asyncio.sleep(2.0)
                                self.db.update_lead_status(lead_id, "Sent", record_history=True)
                                self.log(f"{name} (+{phone}) -> Sent successfully.")
                                self.batch_counter += 1
                            else:
                                self.db.update_lead_status(
                                    lead_id, "Failed", error_message="Send button not found"
                                )
                                self.log(f"{name} (+{phone}) -> Failed (Send button not found).", "ERROR")

                    except Exception as exc:
                        self.db.update_lead_status(lead_id, "Failed", error_message=str(exc)[:180])
                        self.log(f"{name} (+{phone}) -> Error: {exc}", "ERROR")

                    # Check batch cooldown (only if more leads remain)
                    if idx < len(leads) - 1 and not self._stop_requested:
                        if self.batch_counter > 0 and self.batch_counter % batch_size == 0:
                            cooldown_sec = random.randint(180, 300)
                            self.state = "cooldown"
                            self.log(
                                f"Batch limit ({batch_size}) reached. Anti-ban cooldown for {cooldown_sec // 60}m {cooldown_sec % 60}s.",
                                "WARN",
                            )
                            ok = await self._sleep_interruptible(cooldown_sec, track_cooldown=True)
                            if not ok:
                                break
                            self.state = "running"
                        else:
                            delay = random.randint(min_delay, max_delay)
                            self.log(f"Waiting {delay}s before next lead...")
                            ok = await self._sleep_interruptible(delay)
                            if not ok:
                                break

            final_status = "stopped" if self._stop_requested else "completed"
            self.db.update_campaign_status(campaign_id, final_status)
            self.state = "completed" if final_status == "completed" else "idle"
            self.current_lead_id = None
            self.current_lead_name = ""
            self.log(f"Campaign #{campaign_id} finished with status: {final_status}.")

        except Exception as exc:
            self.log(f"Fatal Playwright error: {exc}", "ERROR")
            self.db.update_campaign_status(campaign_id, "error")
            self.state = "error"
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass

    async def _run_api(
        self,
        campaign_id: int,
        execution_mode: str,
        min_delay: int,
        max_delay: int,
        batch_size: int,
        daily_cap: int,
        headless: bool = False,
    ) -> None:
        """Campaign runner for API-backed providers (WaAPI).

        Mirrors the Playwright runner's guardrails: randomized delays, batch
        cooldowns, daily cap, business-hours guard, pause/resume, emergency
        stop and the global suppression list — plus a full send audit trail.
        """
        del headless  # API sends do not use a browser
        self.db.update_campaign_status(campaign_id, "running")
        leads = [
            l
            for l in self.db.get_campaign_leads(campaign_id)
            if l.get("included") and l.get("status") == "Queued" and l.get("cleaned_phone")
        ]

        if not leads:
            self.log("No queued leads eligible for execution.", "WARN")
            self.db.update_campaign_status(campaign_id, "completed")
            self.state = "completed"
            return

        try:
            provider = get_provider("waapi")
            conn_status = await provider.get_status()
            if not conn_status.ok:
                self.log(f"WaAPI not ready: {conn_status.detail}", "ERROR")
                self.db.update_campaign_status(campaign_id, "error")
                self.state = "error"
                return
            self.log(f"WaAPI connection OK — {conn_status.detail}.")
            self.state = "running"

            for idx, lead in enumerate(leads):
                if self._stop_requested:
                    break
                await self._pause_event.wait()
                if self._stop_requested:
                    break

                # Enforce daily cap on actual sends/drafts
                sent_today = self.db.get_sent_today_count()
                if execution_mode in ("auto_send", "draft") and sent_today >= daily_cap:
                    self.log(
                        f"Daily cap reached ({sent_today}/{daily_cap}). Stopping campaign safely.",
                        "WARN",
                    )
                    break

                # Business-hours guard (Europe/Rome by default) for real sends
                if execution_mode == "auto_send" and not await self._ensure_business_hours():
                    break

                lead_id = int(lead["id"])
                phone = str(lead["cleaned_phone"])
                name = str(lead.get("business_name") or phone)
                msg = str(lead.get("italian_message") or "")

                self.current_lead_id = lead_id
                self.current_lead_name = name

                # Global suppression: never message unsubscribed numbers
                if self.db.is_suppressed(phone):
                    self.db.update_lead_status(
                        lead_id, "Suppressed", error_message="Unsubscribed / suppressed number"
                    )
                    self.db.log_send_audit(
                        lead_id, phone, provider.name, "suppressed", detail="On suppression list"
                    )
                    self.log(f"{name} (+{phone}) -> Suppressed (unsubscribed). Skipped.", "WARN")
                    continue

                self.db.update_lead_status(lead_id, "Sending...")
                self.log(f"[{idx + 1}/{len(leads)}] Sending to {name} (+{phone}) via WaAPI...")

                try:
                    if execution_mode == "verify_only":
                        registered = await provider.is_registered(phone)
                        if registered is True:
                            self.db.update_lead_status(lead_id, "Verified")
                            self.log(f"{name} (+{phone}) -> Active on WhatsApp (verified).")
                        elif registered is False:
                            self.db.update_lead_status(
                                lead_id, "No WhatsApp",
                                error_message="Number not registered on WhatsApp",
                            )
                            self.log(f"{name} (+{phone}) -> No WhatsApp.", "WARN")
                        else:
                            self.db.update_lead_status(
                                lead_id, "Failed", error_message="WaAPI verification unavailable"
                            )
                            self.log(f"{name} (+{phone}) -> Verification unavailable.", "ERROR")
                    elif execution_mode == "draft":
                        self.db.update_lead_status(lead_id, "Drafted", record_history=True)
                        self.db.log_send_audit(
                            lead_id, phone, provider.name, "drafted", detail="Draft mode (not sent)"
                        )
                        self.log(f"{name} (+{phone}) -> Drafted (ready for review).")
                        self.batch_counter += 1
                    else:
                        # Human-like pause before hitting the API
                        await asyncio.sleep(random.uniform(1.0, 3.0))
                        result = await provider.send_text(phone, msg)
                        if result.ok:
                            self.db.update_lead_status(lead_id, "Sent", record_history=True)
                            self.db.log_send_audit(
                                lead_id, phone, provider.name, "sent",
                                message_id=result.message_id,
                            )
                            self.log(f"{name} (+{phone}) -> Sent successfully.")
                            self.batch_counter += 1
                        else:
                            if result.status == "not_on_whatsapp":
                                self.db.update_lead_status(
                                    lead_id, "No WhatsApp",
                                    error_message=result.error or "Number not registered on WhatsApp",
                                )
                                self.log(f"{name} (+{phone}) -> No WhatsApp.", "WARN")
                            else:
                                self.db.update_lead_status(
                                    lead_id, "Failed", error_message=result.error[:180]
                                )
                                self.log(f"{name} (+{phone}) -> Failed: {result.error}", "ERROR")
                            self.db.log_send_audit(
                                lead_id, phone, provider.name, result.status, detail=result.error
                            )
                except Exception as exc:
                    self.db.update_lead_status(lead_id, "Failed", error_message=str(exc)[:180])
                    self.db.log_send_audit(
                        lead_id, phone, provider.name, "error", detail=str(exc)[:180]
                    )
                    self.log(f"{name} (+{phone}) -> Error: {exc}", "ERROR")

                # Check batch cooldown (only if more leads remain)
                if idx < len(leads) - 1 and not self._stop_requested:
                    if self.batch_counter > 0 and self.batch_counter % batch_size == 0:
                        cooldown_sec = random.randint(180, 300)
                        self.state = "cooldown"
                        self.log(
                            f"Batch limit ({batch_size}) reached. Anti-ban cooldown for "
                            f"{cooldown_sec // 60}m {cooldown_sec % 60}s.",
                            "WARN",
                        )
                        ok = await self._sleep_interruptible(cooldown_sec, track_cooldown=True)
                        if not ok:
                            break
                        self.state = "running"
                    else:
                        delay = random.randint(min_delay, max_delay)
                        self.log(f"Waiting {delay}s before next lead...")
                        ok = await self._sleep_interruptible(delay)
                        if not ok:
                            break

            final_status = "stopped" if self._stop_requested else "completed"
            self.db.update_campaign_status(campaign_id, final_status)
            self.state = "completed" if final_status == "completed" else "idle"
            self.current_lead_id = None
            self.current_lead_name = ""
            self.log(f"Campaign #{campaign_id} finished with status: {final_status}.")

        except Exception as exc:
            self.log(f"WaAPI campaign error: {exc}", "ERROR")
            self.db.update_campaign_status(campaign_id, "error")
            self.state = "error"

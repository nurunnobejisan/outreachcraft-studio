"""WhatsApp Story Studio: 1080x1920 PNG card generator, AI captioner, and Status uploader."""

from __future__ import annotations

import asyncio
import random
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

from app.config import BASE_DIR, SESSION_DIR

STORIES_DIR = BASE_DIR / "stories"

STORY_THEMES: Dict[str, Dict[str, str]] = {
    "indigo_emerald": {
        "bg_top": "#0F172A",
        "bg_bottom": "#1E1B4B",
        "accent": "#10B981",
        "badge_bg": "#312E81",
        "badge_fg": "#E0E7FF",
        "text": "#FFFFFF",
        "muted": "#CBD5E1",
        "cta_bg": "#10B981",
        "cta_fg": "#0F172A",
    },
    "midnight_slate": {
        "bg_top": "#020617",
        "bg_bottom": "#0F172A",
        "accent": "#6366F1",
        "badge_bg": "#1E293B",
        "badge_fg": "#C7D2FE",
        "text": "#F8FAFC",
        "muted": "#94A3B8",
        "cta_bg": "#6366F1",
        "cta_fg": "#FFFFFF",
    },
    "emerald_fresh": {
        "bg_top": "#064E3B",
        "bg_bottom": "#0F172A",
        "accent": "#34D399",
        "badge_bg": "#065F46",
        "badge_fg": "#D1FAE5",
        "text": "#FFFFFF",
        "muted": "#A7F3D0",
        "cta_bg": "#FFFFFF",
        "cta_fg": "#064E3B",
    },
}

CAPTION_FALLBACKS: Dict[str, List[str]] = {
    "en": [
        "{headline} — {cta}! Send us a quick message to get started today.",
        "Ready to grow faster? {headline}. Reply 'INFO' to claim your free audit.",
        "{headline}. Limited spots available this week — {cta}!",
    ],
    "it": [
        "{headline} — {cta}! Scrivici ora per ricevere maggiori informazioni.",
        "Vuoi far crescere la tua attività locale? {headline}. Rispondi 'INFO' per saperne di più!",
        "{headline}. Posti limitati questa settimana — {cta}!",
    ],
    "bn": [
        "{headline} — {cta}! আজই বিস্তারিত জানতে ইনবক্সে মেসেজ করুন।",
        "আপনার ব্যবসাকে আরও এগিয়ে নিতে চান? {headline}। ফ্রি অডিটের জন্য 'INFO' লিখে রিপ্লাই দিন।",
        "{headline}। এই সপ্তাহে সীমিত স্লট বাকি — {cta}!",
    ],
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/Library/Fonts/Arial Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/Library/Fonts/Arial.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_story_image(
    headline: str,
    subtitle: str = "",
    cta: str = "DM 'INFO' Now",
    brand_name: str = "OutreachCraft Studio",
    badge_text: str = "FEATURED OFFER",
    theme: str = "indigo_emerald",
    output_dir: Path = STORIES_DIR,
) -> Path:
    """Render a crisp 1080x1920 vertical WhatsApp Status PNG card."""
    output_dir.mkdir(parents=True, exist_ok=True)
    palette = STORY_THEMES.get(theme, STORY_THEMES["indigo_emerald"])
    width, height = 1080, 1920

    top_rgb = _hex_to_rgb(palette["bg_top"])
    bot_rgb = _hex_to_rgb(palette["bg_bottom"])
    accent_rgb = _hex_to_rgb(palette["accent"])

    # Smooth vertical gradient background
    img = Image.new("RGB", (width, height), top_rgb)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(1, height - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Subtle decorative glow circle top-right & bottom-left
    draw.ellipse([720, -180, 1320, 420], outline=accent_rgb, width=4)
    draw.ellipse([-240, 1480, 360, 2080], outline=accent_rgb, width=4)

    font_badge = _load_font(34, bold=True)
    font_headline = _load_font(84, bold=True)
    font_sub = _load_font(46, bold=False)
    font_cta = _load_font(44, bold=True)
    font_brand = _load_font(34, bold=False)

    # Top accent bar
    draw.rectangle([90, 140, 210, 152], fill=accent_rgb)

    # Badge pill
    badge_y = 220
    draw.rounded_rectangle(
        [90, badge_y, 520, badge_y + 78],
        radius=39,
        fill=_hex_to_rgb(palette["badge_bg"]),
    )
    draw.text(
        (132, badge_y + 20),
        (badge_text or "FEATURED OFFER").upper()[:20],
        font=font_badge,
        fill=_hex_to_rgb(palette["badge_fg"]),
    )

    # Headline (wrapped nicely)
    headline_lines = textwrap.wrap((headline or "Grow Your Local Business").strip(), width=18)
    y_cursor = 480
    for line in headline_lines[:5]:
        draw.text((90, y_cursor), line, font=font_headline, fill=_hex_to_rgb(palette["text"]))
        y_cursor += 108

    # Subtitle
    if subtitle.strip():
        y_cursor += 40
        sub_lines = textwrap.wrap(subtitle.strip(), width=32)
        for line in sub_lines[:4]:
            draw.text((90, y_cursor), line, font=font_sub, fill=_hex_to_rgb(palette["muted"]))
            y_cursor += 64

    # CTA pill near bottom
    cta_y = 1480
    draw.rounded_rectangle(
        [90, cta_y, 990, cta_y + 130],
        radius=65,
        fill=_hex_to_rgb(palette["cta_bg"]),
    )
    cta_label = (cta or "DM 'INFO' Now").strip()[:28]
    bbox = draw.textbbox((0, 0), cta_label, font=font_cta)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(
        ((width - tw) // 2, cta_y + (130 - th) // 2 - 4),
        cta_label,
        font=font_cta,
        fill=_hex_to_rgb(palette["cta_fg"]),
    )

    # Footer brand name
    draw.text(
        (90, 1730),
        (brand_name or "OutreachCraft Studio").strip(),
        font=font_brand,
        fill=_hex_to_rgb(palette["muted"]),
    )

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = output_dir / f"story_{ts}.png"
    img.save(str(out_path), format="PNG")
    return out_path


def build_fallback_caption(headline: str, cta: str, lang: str = "en") -> str:
    options = CAPTION_FALLBACKS.get(lang.lower(), CAPTION_FALLBACKS["en"])
    tpl = random.choice(options)
    return tpl.format(headline=headline.strip(), cta=cta.strip())


async def generate_story_caption(
    headline: str,
    subtitle: str = "",
    cta: str = "DM 'INFO' Now",
    lang: str = "en",
    use_ollama: bool = True,
    ollama_url: str = "http://localhost:11434/api/generate",
    model: str = "qwen3.5:9b",
    timeout: float = 6.0,
) -> Dict[str, str]:
    """Generate a short WhatsApp Status caption via Ollama or deterministic fallback."""
    lang_names = {"en": "English", "it": "Italian", "bn": "Bengali"}
    target_lang = lang_names.get(lang.lower(), "English")

    if use_ollama:
        prompt = (
            f"Write ONE short, punchy WhatsApp Status caption in {target_lang}.\n"
            "RULES:\n"
            "- Output ONLY the caption text (1-2 short sentences, max 180 characters).\n"
            "- No quotes, no hashtags, no explanations.\n"
            f"Headline: {headline}\n"
            f"Details: {subtitle}\n"
            f"CTA: {cta}\n"
            "Caption:"
        )
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.7, "num_predict": 80},
        }
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(ollama_url, json=payload)
                if resp.status_code == 200:
                    text = str(resp.json().get("response", "")).strip().strip('"').strip("'")
                    if len(text) >= 15:
                        return {"caption": text[:220], "source": "ollama"}
        except Exception:
            pass

    return {"caption": build_fallback_caption(headline, cta, lang), "source": "template"}


async def upload_whatsapp_status(
    image_path: Path,
    caption: str = "",
    session_dir: Path = SESSION_DIR,
    headless: bool = False,
) -> Dict[str, str]:
    """Open WhatsApp Web with existing session, navigate to Status/Updates, and upload image + caption."""
    if not image_path.exists():
        return {"status": "error", "detail": f"Story image not found: {image_path}"}

    session_dir.mkdir(parents=True, exist_ok=True)
    context = None
    try:
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(session_dir),
                headless=headless,
                viewport={"width": 1280, "height": 840},
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto("https://web.whatsapp.com", wait_until="domcontentloaded", timeout=60000)

            # Wait for login (#pane-side)
            logged_in = False
            for _ in range(90):
                if await page.query_selector("#pane-side"):
                    logged_in = True
                    break
                await asyncio.sleep(1)

            if not logged_in:
                return {"status": "error", "detail": "Timed out waiting for WhatsApp Web QR login."}

            # Click Status / Updates tab icon
            status_selectors = [
                'button[aria-label="Status"]',
                'button[aria-label="Updates"]',
                'button[aria-label="Stato"]',
                'span[data-icon="status-outline"]',
                'span[data-icon="status-v3-unread"]',
            ]
            for sel in status_selectors:
                btn = await page.query_selector(sel)
                if btn:
                    await btn.click()
                    await asyncio.sleep(1.5)
                    break

            # Open "Add status" / "Photos & videos" file input
            add_selectors = [
                'button[aria-label="Add status"]',
                'span[data-icon="plus"]',
                'div[role="button"]:has-text("Photos")',
                'div[role="button"]:has-text("Foto")',
            ]
            for sel in add_selectors:
                btn = await page.query_selector(sel)
                if btn:
                    try:
                        await btn.click()
                        await asyncio.sleep(1.0)
                    except Exception:
                        pass

            file_input = await page.query_selector('input[type="file"][accept*="image"]')
            if not file_input:
                file_input = await page.query_selector('input[type="file"]')
            if not file_input:
                return {
                    "status": "error",
                    "detail": "Could not locate WhatsApp Status file upload input. WhatsApp Web layout may have changed.",
                }

            await file_input.set_input_files(str(image_path))
            await asyncio.sleep(2.5)

            # Fill caption if provided
            if caption.strip():
                caption_selectors = [
                    'div[contenteditable="true"][aria-label*="caption"]',
                    'div[contenteditable="true"][data-tab="10"]',
                    'div[role="textbox"][contenteditable="true"]',
                ]
                for sel in caption_selectors:
                    box = await page.query_selector(sel)
                    if box:
                        await box.click()
                        await page.keyboard.type(caption.strip(), delay=20)
                        break

            # Click Send
            send_selectors = [
                'div[role="button"][aria-label="Send"]',
                'button[aria-label="Send"]',
                'span[data-icon="send"]',
                'button[aria-label="Invia"]',
            ]
            sent = False
            for sel in send_selectors:
                sbtn = await page.query_selector(sel)
                if sbtn:
                    await sbtn.click()
                    sent = True
                    break

            if not sent:
                await page.keyboard.press("Enter")

            await asyncio.sleep(3.0)
            return {"status": "uploaded", "image": image_path.name}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)[:220]}
    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass

"""v3 Upgrade 1: Async 5-second website & local conversion signal auditor."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List

import httpx
from bs4 import BeautifulSoup

from app.validation import is_safe_external_url

BOOKING_KEYWORDS = (
    "thefork",
    "quandoo",
    "opentable",
    "calendly",
    "cal.com",
    "prenota",
    "prenotazioni",
    "/book",
    "booking",
)

SOCIAL_ONLY_DOMAINS = (
    "instagram.com",
    "facebook.com",
    "fb.com",
    "tiktok.com",
    "linktr.ee",
    "wa.me",
)


def _normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw or raw.lower() in {"nan", "none", "null", "n/a", "-"}:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    return raw


def analyze_html_signals(html: str, final_url: str, load_ms: int) -> Dict[str, Any]:
    """Extract SEO, mobile, schema, and local conversion signals from HTML."""
    soup = BeautifulSoup(html or "", "html.parser")
    lower_html = (html or "").lower()

    has_https = final_url.lower().startswith("https://")
    has_viewport = bool(soup.find("meta", attrs={"name": lambda v: v and v.lower() == "viewport"}))

    title_tag = soup.find("title")
    title_text = title_tag.get_text(strip=True) if title_tag else ""
    meta_desc_tag = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
    meta_desc = str(meta_desc_tag.get("content", "")).strip() if meta_desc_tag else ""

    has_booking = any(kw in lower_html for kw in BOOKING_KEYWORDS)
    has_menu = "/menu" in lower_html or "menu.pdf" in lower_html or "il nostro menu" in lower_html
    has_instagram = "instagram.com" in lower_html
    has_tripadvisor = "tripadvisor" in lower_html

    has_local_schema = False
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.get_text(" ", strip=True)
        if not raw:
            continue
        try:
            data = json.loads(raw)
            blob = json.dumps(data).lower()
            if any(t in blob for t in ("localbusiness", "restaurant", "hotel", "bakery", "cafe", "barorpub")):
                has_local_schema = True
                break
        except Exception:
            if "localbusiness" in raw.lower() or "restaurant" in raw.lower():
                has_local_schema = True
                break

    slow_warning = load_ms > 3500
    issues: List[str] = []
    if not has_https:
        issues.append("missing HTTPS / SSL certificate")
    if not has_viewport:
        issues.append("missing mobile viewport tag")
    if not title_text:
        issues.append("missing page title")
    elif len(title_text) < 20:
        issues.append("very short page title")
    if not meta_desc:
        issues.append("missing meta description")
    if not has_booking:
        issues.append("no online reservation or booking link")
    if not has_local_schema:
        issues.append("missing LocalBusiness/Restaurant schema")
    if slow_warning:
        issues.append(f"slow load time ({load_ms / 1000:.1f}s)")

    score = max(10, 100 - (len(issues) * 12))
    primary_issue = issues[0] if issues else "strong technical baseline (growth via Local SEO & Ads)"

    return {
        "final_url": final_url,
        "status": "audited",
        "has_https": has_https,
        "has_viewport": has_viewport,
        "title": title_text[:120],
        "meta_description": meta_desc[:200],
        "has_booking": has_booking,
        "has_menu": has_menu,
        "has_instagram": has_instagram,
        "has_tripadvisor": has_tripadvisor,
        "has_local_schema": has_local_schema,
        "load_ms": load_ms,
        "slow_warning": slow_warning,
        "score": score,
        "issues": issues,
        "primary_issue": primary_issue,
    }


async def audit_website(website_url: str, timeout: float = 5.0) -> Dict[str, Any]:
    """Run a non-intrusive 5-second website & local visibility audit with graceful fallback."""
    url = _normalize_url(website_url)
    if not url:
        return {
            "final_url": "",
            "status": "no_website",
            "has_https": False,
            "has_viewport": False,
            "title": "",
            "meta_description": "",
            "has_booking": False,
            "has_menu": False,
            "has_instagram": False,
            "has_tripadvisor": False,
            "has_local_schema": False,
            "load_ms": 0,
            "slow_warning": False,
            "score": 15,
            "issues": ["no website linked on Google Maps"],
            "primary_issue": "no website on Google Maps",
        }

    if any(dom in url.lower() for dom in SOCIAL_ONLY_DOMAINS):
        return {
            "final_url": url,
            "status": "social_only",
            "has_https": url.lower().startswith("https://"),
            "has_viewport": True,
            "title": "Social Media Profile",
            "meta_description": "",
            "has_booking": False,
            "has_menu": False,
            "has_instagram": "instagram.com" in url.lower(),
            "has_tripadvisor": False,
            "has_local_schema": False,
            "load_ms": 0,
            "slow_warning": False,
            "score": 35,
            "issues": ["using social media profile instead of a dedicated website"],
            "primary_issue": "social-only presence without a dedicated booking website",
        }

    if not is_safe_external_url(url):
        return {
            "final_url": url,
            "status": "blocked_url",
            "has_https": False,
            "has_viewport": False,
            "title": "",
            "meta_description": "",
            "has_booking": False,
            "has_menu": False,
            "has_instagram": False,
            "has_tripadvisor": False,
            "has_local_schema": False,
            "load_ms": 0,
            "slow_warning": False,
            "score": 0,
            "issues": ["invalid or restricted URL"],
            "primary_issue": "invalid or restricted URL",
        }

    start = time.monotonic()
    headers = {"User-Agent": "OutreachCraftStudio/3.0 (Local Visibility Auditor)"}
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            load_ms = int((time.monotonic() - start) * 1000)
            result = analyze_html_signals(resp.text, str(resp.url), load_ms)
            result["http_status"] = resp.status_code
            return result
    except Exception as exc:
        load_ms = int((time.monotonic() - start) * 1000)
        return {
            "final_url": url,
            "status": "unreachable",
            "http_status": 0,
            "has_https": url.lower().startswith("https://"),
            "has_viewport": False,
            "title": "",
            "meta_description": "",
            "has_booking": False,
            "has_menu": False,
            "has_instagram": False,
            "has_tripadvisor": False,
            "has_local_schema": False,
            "load_ms": load_ms,
            "slow_warning": True,
            "score": 25,
            "issues": [f"website unreachable or timed out ({type(exc).__name__})"],
            "primary_issue": "website slow or unreachable on mobile",
        }

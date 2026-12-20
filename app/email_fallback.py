"""Module 4: Lightweight website contact email extractor & SMTP Italian fallback sender."""

from __future__ import annotations

import re
from email.message import EmailMessage
from typing import Dict, List, Optional
from urllib.parse import urljoin

import aiosmtplib
import httpx
from bs4 import BeautifulSoup

from app.config import AppSettings
from app.database import Database

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
IGNORED_EMAIL_SUBSTRINGS = (
    "example.com",
    "sentry.io",
    "wixpress.com",
    "wordpress.com",
    "domain.com",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".webp",
    ".css",
    ".js",
)


def extract_emails_from_html(html: str) -> List[str]:
    """Extract and rank public contact emails from HTML content."""
    if not html:
        return []
    found: List[str] = []
    soup = BeautifulSoup(html, "html.parser")

    # Prefer explicit mailto: links
    for a in soup.find_all("a", href=True):
        href = str(a["href"])
        if href.lower().startswith("mailto:"):
            addr = href[7:].split("?", 1)[0].strip().lower()
            if _is_valid_contact_email(addr) and addr not in found:
                found.append(addr)

    # Scan visible text as fallback
    for match in EMAIL_REGEX.findall(soup.get_text(" ")):
        addr = match.strip().lower()
        if _is_valid_contact_email(addr) and addr not in found:
            found.append(addr)

    # Rank Italian hospitality contact prefixes first
    priority = ("info@", "prenotazioni@", "booking@", "contatti@", "amministrazione@", "hello@")
    found.sort(key=lambda e: (0 if e.startswith(priority) else 1, e))
    return found


def _is_valid_contact_email(email: str) -> bool:
    if not email or len(email) > 100:
        return False
    if any(bad in email for bad in IGNORED_EMAIL_SUBSTRINGS):
        return False
    return bool(EMAIL_REGEX.fullmatch(email))


async def scrape_website_email(website_url: str, timeout: float = 6.0) -> Optional[str]:
    """Fetch a business homepage and /contatti or /contact page to find a public email."""
    from app.validation import is_safe_external_url

    url = (website_url or "").strip()
    if not url:
        return None
    if "://" not in url:
        url = f"https://{url}"
    if not is_safe_external_url(url):
        return None

    candidates = [url, urljoin(url, "/contatti"), urljoin(url, "/contact")]
    headers = {"User-Agent": "OutreachCraftStudio/3.0 (Business Contact Finder)"}

    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
            for target in candidates:
                try:
                    resp = await client.get(target)
                    if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
                        emails = extract_emails_from_html(resp.text)
                        if emails:
                            return emails[0]
                except Exception:
                    continue
    except Exception:
        return None
    return None


def build_italian_fallback_email(
    business_name: str,
    detected_angle: str,
    booking_link: str,
    sender_name: str = "Digital Growth Studio",
) -> Dict[str, str]:
    """Return subject and plain-text body in polite business Italian."""
    subject = f"Idea rapida per {business_name} su Google Maps"
    body = (
        f"Buongiorno team di {business_name},\n\n"
        f"vi contatto via email perché non siamo riusciti a raggiungervi su WhatsApp.\n"
        f"Abbiamo analizzato la presenza online della vostra attività e preparato alcuni spunti "
        f"pratici su {detected_angle or 'Local SEO e acquisizione clienti locali'}.\n\n"
        f"Se vi fa piacere ricevere un breve video audit gratuito di 2 minuti o fissare una "
        f"rapida chiamata conoscitiva di 15 minuti:\n{booking_link}\n\n"
        f"Un cordiale saluto,\n{sender_name}\n\n"
        f"Se non desiderate ricevere ulteriori comunicazioni, rispondete 'STOP' a questa email."
    )
    return {"subject": subject, "body": body}


async def send_fallback_email_for_lead(
    db: Database,
    lead_id: int,
    settings: Optional[AppSettings] = None,
) -> Dict[str, str]:
    """Extract email if missing, enforce daily cap, and send Italian cold email via SMTP."""
    cfg = settings or db.get_settings()
    lead = db.get_lead(lead_id)
    if not lead:
        return {"status": "error", "detail": "Lead not found"}

    email_addr = (lead.get("email") or "").strip()
    if not email_addr and lead.get("website"):
        extracted = await scrape_website_email(lead["website"])
        if extracted:
            email_addr = extracted
            db.update_lead_email(lead_id, email_addr, "Found")

    if not email_addr:
        db.update_lead_email(lead_id, "", "No Email")
        return {"status": "skipped", "detail": "No public email found"}

    if not cfg.smtp_user or not cfg.smtp_pass:
        db.update_lead_email(lead_id, email_addr, "Queued (SMTP Missing)")
        return {"status": "queued", "detail": "SMTP credentials not configured", "email": email_addr}

    sent_today = db.get_emails_sent_today_count()
    if sent_today >= cfg.daily_email_cap:
        return {"status": "capped", "detail": f"Daily email cap reached ({sent_today}/{cfg.daily_email_cap})"}

    booking_link = f"{cfg.public_base_url.rstrip('/')}/b/{lead_id}"
    content = build_italian_fallback_email(
        business_name=lead.get("business_name", ""),
        detected_angle=lead.get("detected_angle", ""),
        booking_link=booking_link,
        sender_name=cfg.smtp_from_name,
    )

    msg = EmailMessage()
    sender_email = cfg.smtp_from_email or cfg.smtp_user
    msg["From"] = f"{cfg.smtp_from_name} <{sender_email}>"
    msg["To"] = email_addr
    msg["Subject"] = content["subject"]
    msg["List-Unsubscribe"] = f"<mailto:{sender_email}?subject=unsubscribe>"
    msg.set_content(content["body"])

    try:
        await aiosmtplib.send(
            msg,
            hostname=cfg.smtp_host,
            port=cfg.smtp_port,
            username=cfg.smtp_user,
            password=cfg.smtp_pass,
            start_tls=True,
            timeout=15,
        )
        db.update_lead_email(lead_id, email_addr, "Sent")
        db.log_event(
            "email_fallback_sent",
            f"Sent Italian fallback email to {email_addr} ({lead.get('business_name', lead_id)}).",
            lead_id=lead_id,
        )
        return {"status": "sent", "email": email_addr}
    except Exception as exc:
        db.update_lead_email(lead_id, email_addr, "Failed")
        return {"status": "error", "detail": str(exc)[:180]}

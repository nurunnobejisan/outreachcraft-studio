"""Calendar booking link generator, click tracker, and conversion status helper."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from app.database import Database


def build_tracked_external_url(base_booking_url: str, lead_id: int, source: str = "whatsapp") -> str:
    """Append UTM tracking parameters to an external Cal.com / Calendly / Google Calendar URL."""
    url = (base_booking_url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["utm_source"] = source
    query["utm_campaign"] = "outreachcraft"
    query["utm_content"] = str(lead_id)
    new_query = urlencode(query)
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment)
    )


def build_redirect_link(public_base_url: str, lead_id: int) -> str:
    """Build local tracked redirect link http://127.0.0.1:8000/b/{lead_id}."""
    base = (public_base_url or "http://127.0.0.1:8000").rstrip("/")
    return f"{base}/b/{lead_id}"


def inject_booking_link(message: str, booking_link: str) -> str:
    """Replace {Booking_Link} placeholder cleanly if present."""
    if not message:
        return ""
    if "{Booking_Link}" in message:
        return message.replace("{Booking_Link}", booking_link).strip()
    return message


def record_click_and_get_destination(db: Database, lead_id: int) -> str:
    """Increment booking click count for a lead and return the destination URL."""
    settings = db.get_settings()
    lead = db.get_lead(lead_id)
    if lead:
        clicks = db.increment_booking_click(lead_id)
        db.log_event(
            "booking_click",
            f"{lead.get('business_name', f'Lead #{lead_id}')} clicked booking link (total: {clicks}).",
            lead_id=lead_id,
        )
    return build_tracked_external_url(settings.booking_url, lead_id=lead_id, source="whatsapp")

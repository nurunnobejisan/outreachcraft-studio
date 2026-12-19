"""Unit tests for email extraction regex and booking UTM/redirect tracking."""

from app.booking import build_redirect_link, build_tracked_external_url, inject_booking_link
from app.database import Database
from app.email_fallback import build_italian_fallback_email, extract_emails_from_html


def test_extract_emails_from_html_prefers_info_and_mailto():
    html = """
    <html><body>
      <img src="banner@2x.png" />
      <p>Scrivici a team@esempio.it oppure</p>
      <a href="mailto:info@ristorantemilano.it">Email</a>
    </body></html>
    """
    emails = extract_emails_from_html(html)
    assert "info@ristorantemilano.it" in emails
    assert emails[0] == "info@ristorantemilano.it"
    assert all(".png" not in e for e in emails)


def test_build_italian_fallback_email():
    mail = build_italian_fallback_email(
        business_name="Bar Centrale",
        detected_angle="Local SEO & Google Maps",
        booking_link="http://127.0.0.1:8000/b/42",
    )
    assert "Bar Centrale" in mail["subject"]
    assert "http://127.0.0.1:8000/b/42" in mail["body"]
    assert "STOP" in mail["body"]


def test_booking_utm_and_click_tracking(tmp_path):
    url = build_tracked_external_url("https://cal.com/agency/15min", lead_id=9, source="whatsapp")
    assert "utm_source=whatsapp" in url
    assert "utm_campaign=outreachcraft" in url
    assert "utm_content=9" in url

    redirect = build_redirect_link("http://127.0.0.1:8000/", 9)
    assert redirect == "http://127.0.0.1:8000/b/9"
    assert inject_booking_link("Prenota qui: {Booking_Link}", redirect).endswith("/b/9")

    db = Database(tmp_path / "booking.db")
    cid = db.create_campaign("Booking Test")
    lid = db.insert_leads(cid, [{"business_name": "Hotel Roma", "cleaned_phone": "393470001122", "number_type": "Mobile"}])[0]
    assert db.increment_booking_click(lid) == 1
    assert db.increment_booking_click(lid) == 2
    db.mark_lead_booked(lid)
    assert db.get_lead(lid)["booking_status"] == "Booked"

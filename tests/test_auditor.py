"""Unit tests for v3 live website auditor and 1-page Italian PDF generator."""

from app.auditor import analyze_html_signals
from app.pdf_audit import generate_italian_audit_pdf


def test_analyze_html_signals_detects_missing_and_present():
    html = """
    <html>
      <head>
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <title>Trattoria Bella Roma</title>
        <script type="application/ld+json">{"@type": "Restaurant", "name": "Trattoria Bella Roma"}</script>
      </head>
      <body>
        <a href="https://www.thefork.it/ristorante">Prenota ora</a>
        <a href="/menu.pdf">Il nostro menu</a>
        <a href="https://instagram.com/trattoria">IG</a>
      </body>
    </html>
    """
    res = analyze_html_signals(html, "https://trattoriabellaroma.it", load_ms=850)
    assert res["has_https"] is True
    assert res["has_viewport"] is True
    assert res["has_booking"] is True
    assert res["has_menu"] is True
    assert res["has_instagram"] is True
    assert res["has_local_schema"] is True
    assert res["slow_warning"] is False
    assert "missing meta description" in res["issues"]


def test_generate_italian_audit_pdf(tmp_path):
    audit = {
        "score": 64,
        "has_https": True,
        "has_viewport": True,
        "meta_description": "",
        "has_booking": False,
        "has_menu": True,
        "has_local_schema": False,
        "issues": ["missing meta description", "no online reservation or booking link"],
    }
    pdf = generate_italian_audit_pdf(
        lead_id=101,
        business_name="Osteria Centrale",
        website="https://osteriacentrale.it",
        audit_data=audit,
        output_dir=tmp_path,
    )
    assert pdf.exists()
    assert pdf.stat().st_size > 500

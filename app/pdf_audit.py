"""v3 Upgrade 1B: 1-page branded Italian diagnostic mini-audit PDF generator (ReportLab)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.config import AUDITS_DIR


def generate_italian_audit_pdf(
    lead_id: int,
    business_name: str,
    website: str,
    audit_data: Dict[str, Any],
    output_dir: Path = AUDITS_DIR,
) -> Path:
    """Create a clean 1-page Italian diagnostic PDF snapshot for a lead."""
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = output_dir / f"audit_{lead_id}.pdf"

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AuditTitle",
        parent=styles["Heading1"],
        fontSize=19,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        "AuditSub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#475569"),
        spaceAfter=14,
    )
    body_style = ParagraphStyle(
        "AuditBody",
        parent=styles["Normal"],
        fontSize=10.5,
        textColor=colors.HexColor("#1E293B"),
        leading=15,
    )

    score = audit_data.get("score", 50)
    date_str = datetime.now().strftime("%d/%m/%Y")

    story = [
        Paragraph("Mini-Audit Digitale Gratuito", title_style),
        Paragraph(
            f"<b>Attività:</b> {business_name} &nbsp;|&nbsp; "
            f"<b>Sito:</b> {website or 'Non presente'} &nbsp;|&nbsp; "
            f"<b>Data:</b> {date_str}",
            sub_style,
        ),
        Paragraph(
            f"Punteggio Tecnico &amp; Visibilità Locale: <b>{score} / 100</b>",
            ParagraphStyle(
                "Score",
                parent=styles["Heading2"],
                fontSize=14,
                textColor=colors.HexColor("#059669" if score >= 70 else "#4F46E5"),
                spaceAfter=10,
            ),
        ),
    ]

    checks = [
        ["Controllo Tecnico", "Esito"],
        ["Sicurezza HTTPS / SSL", "OK" if audit_data.get("has_https") else "Da attivare"],
        ["Ottimizzazione Mobile (Viewport)", "OK" if audit_data.get("has_viewport") else "Mancante"],
        ["Meta Description SEO", "OK" if audit_data.get("meta_description") else "Mancante"],
        ["Link Prenotazioni Online", "Presente" if audit_data.get("has_booking") else "Assente"],
        ["Menu Digitale / Pagina Dedicata", "Presente" if audit_data.get("has_menu") else "Non rilevato"],
        ["Dati Strutturati LocalBusiness", "Presenti" if audit_data.get("has_local_schema") else "Assenti"],
    ]

    table = Table(checks, colWidths=[11 * cm, 6 * cm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                ("TOPPADDING", (0, 0), (-1, 0), 8),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                ("PADDING", (0, 1), (-1, -1), 7),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 16))

    issues = audit_data.get("issues") or []
    story.append(Paragraph("<b>Principali opportunità rilevate:</b>", body_style))
    story.append(Spacer(1, 6))
    if issues:
        for item in issues[:6]:
            story.append(Paragraph(f"&bull; {item}", body_style))
    else:
        story.append(
            Paragraph("&bull; Ottima base tecnica: è possibile scalare con Local SEO e campagne mirate.", body_style)
        )

    story.append(Spacer(1, 20))
    story.append(
        Paragraph(
            "Report generato automaticamente da <b>OutreachCraft Studio v3</b>. "
            "Per discutere questi punti in una breve chiamata conoscitiva di 15 minuti, "
            "rispondi direttamente a questo messaggio.",
            sub_style,
        )
    )

    doc.build(story)
    return pdf_path

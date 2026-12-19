"""CSV and XLSX campaign report exporter for OutreachCraft Studio."""

from __future__ import annotations

import io
import json
from typing import Any, Dict, List

import pandas as pd


def _leads_to_dataframe(leads: List[Dict[str, Any]]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for lead in leads:
        raw_extra: Dict[str, Any] = {}
        try:
            raw_extra = json.loads(lead.get("raw_data_json", "{}") or "{}")
        except json.JSONDecodeError:
            raw_extra = {}

        row: Dict[str, Any] = {
            "Business_Name": lead.get("business_name", ""),
            "Raw_Phone": lead.get("raw_phone", ""),
            "Cleaned_Phone": lead.get("cleaned_phone", ""),
            "Number_Type": lead.get("number_type", ""),
            "Website": lead.get("website", ""),
            "Address": lead.get("address", ""),
            "Category": lead.get("category", ""),
            "Detected_Angle": lead.get("detected_angle", ""),
            "Italian_Message": lead.get("italian_message", ""),
            "Generation_Source": lead.get("generation_source", ""),
            "WhatsApp_Status": lead.get("status", ""),
            "Error_Message": lead.get("error_message", ""),
            "Sent_At": lead.get("sent_at") or "",
        }

        for k, v in raw_extra.items():
            if k not in row:
                row[k] = v

        rows.append(row)

    return pd.DataFrame(rows)


def export_leads_csv(leads: List[Dict[str, Any]]) -> bytes:
    df = _leads_to_dataframe(leads)
    buf = io.StringIO()
    df.to_csv(buf, index=False, encoding="utf-8-sig")
    return buf.getvalue().encode("utf-8-sig")


def export_leads_xlsx(leads: List[Dict[str, Any]]) -> bytes:
    df = _leads_to_dataframe(leads)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Campaign Report")
    return buf.getvalue()

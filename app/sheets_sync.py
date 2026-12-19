"""Module 2: Two-way Google Sheets synchronizer using gspread + google-auth."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

from app.database import Database
from app.parser import auto_detect_columns, parse_leads_from_dataframe
from app.personalizer import detect_service_angle

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

MANAGED_COLUMNS = [
    "Cleaned_Phone",
    "Number_Type",
    "Detected_Angle",
    "WhatsApp_Status",
    "Followup_Step",
    "Reply_Sentiment",
    "Reply_Snippet",
    "Email_Fallback_Status",
    "Booking_Status",
    "Booking_Clicks",
]


def _get_worksheet(credentials_path: str, sheet_id: str, tab_name: str):
    cred_file = Path(credentials_path)
    if not cred_file.exists():
        raise FileNotFoundError(
            f"Google credentials file not found at '{credentials_path}'. "
            "Place your Service Account JSON key there to enable Sheets sync."
        )
    if not sheet_id.strip():
        raise ValueError("Google Sheet ID is empty. Configure it in Google Sheets Sync tab.")

    creds = Credentials.from_service_account_file(str(cred_file), scopes=SCOPES)
    client = gspread.authorize(creds)
    spreadsheet = client.open_by_key(sheet_id.strip())
    return spreadsheet.worksheet(tab_name or "Leads")


def sync_google_sheet_two_way(db: Database) -> Dict[str, Any]:
    """Pull new rows from Google Sheets (inbound) and push live statuses back (outbound)."""
    cfg = db.get_settings()
    try:
        ws = _get_worksheet(cfg.google_credentials_path, cfg.google_sheet_id, cfg.google_sheet_tab)
        records = ws.get_all_records()
        headers = ws.row_values(1)

        # Ensure managed status columns exist in header row
        missing_cols = [c for c in MANAGED_COLUMNS if c not in headers]
        if missing_cols:
            headers.extend(missing_cols)
            ws.update("A1", [headers])

        inbound_added = 0
        if records:
            df = pd.DataFrame(records).fillna("")
            mapping = auto_detect_columns(list(df.columns))
            contacted = db.get_contacted_phones()
            parsed, _ = parse_leads_from_dataframe(df, mapping, contacted_phones=contacted)

            new_leads: List[Dict[str, Any]] = []
            for idx, lead in enumerate(parsed):
                existing = db.find_lead_by_phone(lead["cleaned_phone"]) if lead["cleaned_phone"] else None
                if not existing and lead["cleaned_phone"]:
                    _, angle_label = detect_service_angle(lead["website"], "auto")
                    lead["detected_angle"] = angle_label
                    lead["sheet_row_number"] = idx + 2  # row 1 is header
                    new_leads.append(lead)

            if new_leads:
                campaign_id = db.create_campaign(
                    name=f"Google Sheets Sync ({cfg.google_sheet_tab})",
                    source_filename=f"gsheet:{cfg.google_sheet_id[:10]}",
                )
                db.insert_leads(campaign_id, new_leads)
                inbound_added = len(new_leads)

        # Outbound sync: write status updates back to matching rows
        outbound_updated = 0
        col_index = {name: i + 1 for i, name in enumerate(headers)}
        all_leads = db.get_all_leads(limit=500)
        for lead in all_leads:
            row_num = lead.get("sheet_row_number")
            if not row_num:
                continue
            updates = {
                "Cleaned_Phone": lead.get("cleaned_phone", ""),
                "Number_Type": lead.get("number_type", ""),
                "Detected_Angle": lead.get("detected_angle", ""),
                "WhatsApp_Status": lead.get("status", ""),
                "Followup_Step": str(lead.get("followup_step", 0)),
                "Reply_Sentiment": lead.get("reply_sentiment", ""),
                "Reply_Snippet": lead.get("reply_snippet", ""),
                "Email_Fallback_Status": lead.get("email_fallback_status", ""),
                "Booking_Status": lead.get("booking_status", ""),
                "Booking_Clicks": str(lead.get("booking_clicks", 0)),
            }
            for col_name, val in updates.items():
                if col_name in col_index:
                    ws.update_cell(row_num, col_index[col_name], val)
            outbound_updated += 1

        db.update_sheet_sync_state(
            cfg.google_sheet_id, cfg.google_sheet_tab, inbound_added, outbound_updated, ""
        )
        db.log_event(
            "sheets_sync",
            f"Google Sheets sync complete: +{inbound_added} inbound, {outbound_updated} outbound updated.",
        )
        return {
            "status": "ok",
            "inbound_added": inbound_added,
            "outbound_updated": outbound_updated,
        }
    except Exception as exc:
        err = str(exc)
        db.update_sheet_sync_state(cfg.google_sheet_id, cfg.google_sheet_tab, 0, 0, err)
        return {"status": "error", "detail": err}

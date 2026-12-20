"""CSV/XLSX lead importer, auto-column mapper, and phone sanitizer/classifier."""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd

# Candidate header patterns for Google Maps / lead generation exports.
COLUMN_PATTERNS: Dict[str, List[str]] = {
    "business_name": [
        "place name",
        "business name",
        "company",
        "name",
        "title",
        "ragione sociale",
        "attività",
        "nome",
    ],
    "phone": [
        "phone unformatted",
        "phone number",
        "whatsapp",
        "mobile",
        "telephone",
        "phone",
        "telefono",
        "cellulare",
        "tel",
        "numero",
    ],
    "website": [
        "website",
        "web site",
        "site",
        "url",
        "sito web",
        "sito",
        "domain",
    ],
    "address": [
        "full address",
        "street address",
        "address",
        "indirizzo",
        "location",
        "city",
        "città",
        "via",
    ],
    "category": [
        "primary category",
        "category",
        "categories",
        "type",
        "categoria",
        "settore",
    ],
    "email": [
        "email address",
        "email",
        "e-mail",
        "mail",
        "contatto email",
    ],
}


def load_dataframe(content: bytes, filename: str) -> pd.DataFrame:
    """Load an uploaded CSV or Excel file into a pandas DataFrame."""
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xls"):
        df = pd.read_excel(io.BytesIO(content), dtype=str)
    elif lower.endswith(".csv"):
        # Try UTF-8 with BOM first, fall back to latin-1 for Italian Excel exports
        try:
            df = pd.read_csv(io.BytesIO(content), dtype=str, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(io.BytesIO(content), dtype=str, encoding="latin-1")
    else:
        raise ValueError("Unsupported file format. Please upload a .csv or .xlsx file.")

    df.columns = [str(c).strip() for c in df.columns]
    df = df.fillna("")
    return df


def auto_detect_columns(columns: List[str]) -> Dict[str, Optional[str]]:
    """Automatically map spreadsheet headers to logical OutreachCraft fields."""
    normalized = {col: col.strip().lower() for col in columns}
    mapping: Dict[str, Optional[str]] = {
        "business_name": None,
        "phone": None,
        "website": None,
        "address": None,
        "category": None,
        "email": None,
    }

    for field, patterns in COLUMN_PATTERNS.items():
        # Exact match pass first
        for pattern in patterns:
            for col, norm in normalized.items():
                if norm == pattern:
                    mapping[field] = col
                    break
            if mapping[field]:
                break

        if mapping[field]:
            continue

        # Substring match pass
        for pattern in patterns:
            for col, norm in normalized.items():
                if pattern in norm:
                    mapping[field] = col
                    break
            if mapping[field]:
                break

    return mapping


def sanitize_phone(raw: Any, default_country_code: str = "39") -> str:
    """Clean a raw phone string into digits with leading country code (no '+').

    Examples:
        '+39 347 123-4567' -> '393471234567'
        '0039 347 1234567' -> '393471234567'
        '347 123 4567'     -> '393471234567' (default Italy +39)
        '02 1234 5678'     -> '390212345678'
    """
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text or text.lower() in {"nan", "none", "null", "n/a", "-"}:
        return ""

    # Strip Excel scientific/float suffix like "393471234567.0"
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]

    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)

    if not digits:
        return ""

    # Convert international 00 prefix to bare country code
    if digits.startswith("00"):
        digits = digits[2:]
        has_plus = True

    if not has_plus and default_country_code:
        cc = re.sub(r"\D", "", str(default_country_code))
        if cc == "39":
            # Italian mobile numbers (3xx, 9-10 digits) without country code
            if re.fullmatch(r"3\d{8,9}", digits):
                digits = f"{cc}{digits}"
            # Italian landlines (0x..., 6-11 digits) keep leading 0
            elif re.fullmatch(r"0\d{5,10}", digits):
                digits = f"{cc}{digits}"
        elif cc and not digits.startswith(cc):
            # Strip national trunk prefix '0' (e.g. UK 07..., BD 017..., DE 015...)
            if digits.startswith("0") and len(digits) >= 8:
                digits = f"{cc}{digits[1:]}"
            elif 7 <= len(digits) <= 11:
                digits = f"{cc}{digits}"

    # Basic E.164 sanity check (7 to 15 digits)
    if len(digits) < 7 or len(digits) > 15:
        return ""

    return digits


def classify_phone(cleaned_phone: str) -> str:
    """Classify a sanitized phone number as 'Mobile', 'Landline', or 'Invalid'.

    Italian rules (+39):
        - Mobile: 393xxxxxxxxx (starts with 393, total 11-12 digits)
        - Landline: 390xxxxxxxx (starts with 390, total 8-13 digits)

    International fallback:
        - Common mobile prefixes for UK (+44 7), Spain (+34 6/7), France (+33 6/7),
          Germany (+49 15/16/17), Bangladesh (+880 1), Switzerland (+41 7).
        - Numbers not matching known landline prefixes default to 'Mobile'.
    """
    if not cleaned_phone or len(cleaned_phone) < 7 or len(cleaned_phone) > 15:
        return "Invalid"

    # Italy
    if cleaned_phone.startswith("39"):
        national = cleaned_phone[2:]
        if national.startswith("3") and 9 <= len(national) <= 10:
            return "Mobile"
        if national.startswith("0") and 6 <= len(national) <= 11:
            return "Landline"
        if national.startswith("800") or national.startswith("840") or national.startswith("848"):
            return "Landline"
        return "Invalid"

    # UK
    if cleaned_phone.startswith("44"):
        national = cleaned_phone[2:]
        return "Mobile" if national.startswith("7") else "Landline"

    # France
    if cleaned_phone.startswith("33"):
        national = cleaned_phone[2:]
        return "Mobile" if national[:1] in {"6", "7"} else "Landline"

    # Spain
    if cleaned_phone.startswith("34"):
        national = cleaned_phone[2:]
        return "Mobile" if national[:1] in {"6", "7"} else "Landline"

    # Germany
    if cleaned_phone.startswith("49"):
        national = cleaned_phone[2:]
        return "Mobile" if national[:2] in {"15", "16", "17"} else "Landline"

    # Switzerland
    if cleaned_phone.startswith("41"):
        national = cleaned_phone[2:]
        return "Mobile" if national.startswith("7") else "Landline"

    # Bangladesh
    if cleaned_phone.startswith("880"):
        national = cleaned_phone[3:]
        return "Mobile" if national.startswith("1") else "Landline"

    # Default for other international numbers of valid length
    return "Mobile" if 9 <= len(cleaned_phone) <= 15 else "Invalid"


def parse_leads_from_dataframe(
    df: pd.DataFrame,
    mapping: Dict[str, Optional[str]],
    contacted_phones: Optional[Set[str]] = None,
    phone_filter: str = "mobile_only",
    custom_prefix: str = "",
    default_country_code: str = "39",
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Convert DataFrame rows into normalized lead records with duplicate checks."""
    contacted = contacted_phones or set()
    seen_in_file: Set[str] = set()
    leads: List[Dict[str, Any]] = []

    stats = {
        "total": 0,
        "mobile": 0,
        "landline": 0,
        "invalid": 0,
        "duplicates": 0,
        "included": 0,
    }

    name_col = mapping.get("business_name")
    phone_col = mapping.get("phone")
    web_col = mapping.get("website")
    addr_col = mapping.get("address")
    cat_col = mapping.get("category")

    clean_prefix = re.sub(r"\D", "", custom_prefix or "")

    for idx, row in df.iterrows():
        raw_data = {str(k): str(v).strip() for k, v in row.to_dict().items()}
        business_name = raw_data.get(name_col, "") if name_col else ""
        raw_phone = raw_data.get(phone_col, "") if phone_col else ""
        website = raw_data.get(web_col, "") if web_col else ""
        address = raw_data.get(addr_col, "") if addr_col else ""
        category = raw_data.get(cat_col, "") if cat_col else ""

        if website.lower() in {"nan", "none", "null", "n/a", "-"}:
            website = ""

        cleaned_phone = sanitize_phone(raw_phone, default_country_code=default_country_code)
        number_type = classify_phone(cleaned_phone)

        stats["total"] += 1
        if number_type == "Mobile":
            stats["mobile"] += 1
        elif number_type == "Landline":
            stats["landline"] += 1
        else:
            stats["invalid"] += 1

        is_dup = False
        if cleaned_phone:
            if cleaned_phone in contacted or cleaned_phone in seen_in_file:
                is_dup = True
                stats["duplicates"] += 1
            seen_in_file.add(cleaned_phone)

        status = "Queued"
        included = True

        if number_type == "Invalid":
            status = "Invalid"
            included = False
        elif is_dup:
            status = "Duplicate"
            included = False
        elif phone_filter == "mobile_only" and number_type != "Mobile":
            included = False
        elif phone_filter == "custom_prefix" and clean_prefix and not cleaned_phone.startswith(clean_prefix):
            included = False

        if included:
            stats["included"] += 1

        leads.append(
            {
                "row_index": int(idx) + 1,
                "business_name": business_name or f"Lead #{int(idx) + 1}",
                "raw_phone": raw_phone,
                "cleaned_phone": cleaned_phone,
                "number_type": number_type,
                "website": website,
                "address": address,
                "category": category,
                "status": status,
                "included": included,
                "raw_data": raw_data,
            }
        )

    return leads, stats

"""Unit tests for CSV/XLSX column auto-mapping and phone sanitization/classification."""

import pandas as pd

from app.parser import (
    auto_detect_columns,
    classify_phone,
    parse_leads_from_dataframe,
    sanitize_phone,
)


def test_auto_detect_columns_google_maps_export():
    cols = ["#", "Place Name", "Phone", "Phone Unformatted", "Website", "Address", "Category"]
    mapping = auto_detect_columns(cols)
    assert mapping["business_name"] == "Place Name"
    assert mapping["phone"] == "Phone Unformatted"
    assert mapping["website"] == "Website"
    assert mapping["address"] == "Address"
    assert mapping["category"] == "Category"


def test_sanitize_phone_variants():
    assert sanitize_phone("+39 347 123-4567") == "393471234567"
    assert sanitize_phone("0039 347 1234567") == "393471234567"
    assert sanitize_phone("347 123 4567") == "393471234567"
    assert sanitize_phone("02 1234 5678") == "390212345678"
    assert sanitize_phone("393471234567.0") == "393471234567"
    assert sanitize_phone("N/A") == ""
    assert sanitize_phone("") == ""


def test_classify_phone_italian_and_international():
    assert classify_phone("393471234567") == "Mobile"
    assert classify_phone("390212345678") == "Landline"
    assert classify_phone("39061234567") == "Landline"
    assert classify_phone("39800123456") == "Landline"
    assert classify_phone("447700900123") == "Mobile"
    assert classify_phone("442079460958") == "Landline"
    assert classify_phone("123") == "Invalid"


def test_parse_leads_deduplication_and_mobile_filter():
    df = pd.DataFrame(
        [
            {"Place Name": "Trattoria Roma", "Phone": "+39 347 111 2222", "Website": "", "Address": "Via Cavour 10, Roma"},
            {"Place Name": "Bar Milano", "Phone": "+39 02 9999 8888", "Website": "https://barmilano.it", "Address": "Via Torino 5, Milano"},
            {"Place Name": "Dup Place", "Phone": "+39 347 111 2222", "Website": "", "Address": "Via Roma 1"},
        ]
    )
    mapping = auto_detect_columns(list(df.columns))
    leads, stats = parse_leads_from_dataframe(df, mapping, contacted_phones=set(), phone_filter="mobile_only")
    assert stats["total"] == 3
    assert stats["mobile"] == 2
    assert stats["landline"] == 1
    assert stats["duplicates"] == 1
    assert leads[0]["included"] is True
    assert leads[1]["included"] is False  # landline filtered out
    assert leads[2]["status"] == "Duplicate"

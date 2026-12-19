"""Unit tests for Italian service angle detection, Spintax resolution, and fallback templates."""

import random

from app.personalizer import (
    build_fallback_message,
    detect_service_angle,
    extract_location_hint,
    resolve_spintax,
)


def test_detect_service_angle_auto():
    key, label = detect_service_angle("", "auto")
    assert key == "no_website"
    assert "Website" in label

    key, _ = detect_service_angle("https://www.instagram.com/pizzeria_napoli/", "auto")
    assert key == "social_only"

    key, _ = detect_service_angle("https://www.facebook.com/trattoria", "auto")
    assert key == "social_only"

    key, _ = detect_service_angle("https://www.ristorantemilano.it", "auto")
    assert key == "local_seo"


def test_detect_service_angle_override():
    key, label = detect_service_angle("", "paid_ads")
    assert key == "paid_ads"
    assert "Ads" in label


def test_resolve_spintax_nested():
    rng = random.Random(42)
    result = resolve_spintax("{Ciao|{Salve|Buongiorno}} {a tutti|caro cliente}!", rng=rng)
    assert "{" not in result
    assert "}" not in result
    assert result.endswith("!")


def test_extract_location_hint():
    assert extract_location_hint("Via Cavour 10, 00184 Roma RM, Italia") == "Via Cavour 10"
    assert extract_location_hint("") == ""


def test_build_fallback_message_italian_content():
    rng = random.Random(1)
    msg = build_fallback_message(
        business_name="Osteria del Corso",
        address="Via del Corso 24, Roma",
        angle_key="no_website",
        rng=rng,
    )
    assert "Osteria del Corso" in msg
    assert "Via del Corso 24" in msg
    assert "{" not in msg and "}" not in msg
    assert len(msg) <= 380

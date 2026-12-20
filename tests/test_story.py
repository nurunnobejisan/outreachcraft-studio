"""Unit tests for WhatsApp Story Studio image generation and multilingual captions."""

from PIL import Image

from app.story import build_fallback_caption, generate_story_image


def test_generate_story_image_dimensions_and_file(tmp_path):
    out = generate_story_image(
        headline="Boost Local Bookings",
        subtitle="Get more Google Maps calls this month.",
        cta="DM 'INFO' Now",
        brand_name="OutreachCraft Studio",
        badge_text="NEW OFFER",
        theme="indigo_emerald",
        output_dir=tmp_path,
    )
    assert out.exists()
    with Image.open(out) as im:
        assert im.size == (1080, 1920)
        assert im.format == "PNG"


def test_build_fallback_caption_languages():
    en = build_fallback_caption("Free SEO Audit", "DM Now", lang="en")
    it = build_fallback_caption("Audit SEO Gratuito", "Scrivici", lang="it")
    bn = build_fallback_caption("ফ্রি SEO অডিট", "মেসেজ করুন", lang="bn")
    assert "Free SEO Audit" in en
    assert "Audit SEO Gratuito" in it
    assert "ফ্রি SEO অডিট" in bn

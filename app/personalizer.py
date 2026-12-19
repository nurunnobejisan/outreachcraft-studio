"""Context-aware Italian digital marketing pitch generator.

Supports:
1. Automatic service angle detection based on website presence/type.
2. Local Ollama generation (default: qwen3.5:9b) with strict 6s timeout.
3. Nested Spintax resolver and deterministic Italian fallback templates.
"""

from __future__ import annotations

import random
import re
from typing import Dict, Optional, Tuple

import httpx

OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_OLLAMA_MODEL = "qwen3.5:9b"

SOCIAL_DOMAINS = (
    "instagram.com",
    "facebook.com",
    "fb.com",
    "m.facebook.com",
    "tiktok.com",
    "linktr.ee",
    "linktree",
    "wa.me",
)

OFFER_LABELS: Dict[str, str] = {
    "no_website": "Website + Google Maps",
    "social_only": "Upgrade from Social to Website",
    "local_seo": "Local SEO & Google Maps",
    "website_design": "Website / Menu & Booking",
    "paid_ads": "Meta & Google Ads",
    "full_growth": "Full Digital Growth Package",
}

# Deterministic Italian Spintax templates (max ~320 chars, polite 'Lei' form).
ITALIAN_TEMPLATES: Dict[str, str] = {
    "no_website": (
        "{Buongiorno|Salve}, ho visto {business_name} su Google Maps{location_clause}. "
        "{Ottime potenzialità|Bella realtà locale}, ma senza un sito web si perdono molti "
        "clienti e turisti che cercano online. Posso {inviarLe|mandarLe} un breve video gratuito "
        "di 2 minuti su come acquisire più richieste dalla zona?"
    ),
    "social_only": (
        "{Buongiorno|Salve}, ho trovato {business_name}{location_clause} e ho notato che "
        "usate solo i social come sito principale. Con un sito veloce dedicato a prenotazioni "
        "e SEO locale potreste convertire molte più visite in clienti. "
        "Le andrebbe di ricevere una breve analisi video gratuita di 2 minuti?"
    ),
    "local_seo": (
        "{Buongiorno|Salve}, ho analizzato la scheda Google di {business_name}{location_clause}. "
        "Con alcuni interventi mirati di Local SEO e gestione recensioni potreste salire tra i "
        "primi risultati locali e attirare più clienti. Posso {inviarLe|condividerLe} un "
        "rapido video audit gratuito di 2 minuti?"
    ),
    "website_design": (
        "{Buongiorno|Salve}, ho visitato il sito di {business_name}{location_clause}. "
        "Rendere la pagina più veloce da smartphone e ottimizzare menu/prenotazioni aiuta ad "
        "aumentare subito le richieste dirette. Vuole che Le {invii|mandi} un breve video "
        "gratuito di 2 minuti con 2 idee pratiche?"
    ),
    "paid_ads": (
        "{Buongiorno|Salve}, seguivo {business_name}{location_clause}: avete un'attività "
        "ideale per campagne mirate su Meta e Google Ads rivolte a chi è vicino a voi. "
        "Posso {inviarLe|mostrarLe} in un video gratuito di 2 minuti come portare nuove "
        "prenotazioni ogni settimana?"
    ),
    "full_growth": (
        "{Buongiorno|Salve}, ho notato {business_name}{location_clause} su Google. "
        "Aiutiamo attività locali a crescere combinando sito web, posizionamento su Google Maps "
        "e campagne social mirate. Le farebbe piacere ricevere un breve video audit gratuito "
        "di 2 minuti senza impegno?"
    ),
}


def resolve_spintax(text: str, rng: Optional[random.Random] = None) -> str:
    """Resolve nested Spintax expressions like '{Ciao|{Salve|Buongiorno}}'."""
    chooser = rng if rng is not None else random
    pattern = re.compile(r"\{([^{}]+)\}")
    current = text
    for _ in range(10):
        match = pattern.search(current)
        if not match:
            break
        options = match.group(1).split("|")
        chosen = chooser.choice(options)
        current = current[: match.start()] + chosen + current[match.end() :]
    return re.sub(r"\s+", " ", current).strip()


def extract_location_hint(address: str) -> str:
    """Extract a short, natural street/city hint from a Google Maps address."""
    if not address:
        return ""
    cleaned = address.strip()
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if not parts:
        return ""
    # Prefer street name (first part) if concise, otherwise city
    street = parts[0]
    if len(street) <= 38 and not street.isdigit():
        return street
    if len(parts) >= 2:
        # Remove Italian postal code like "00184 Roma RM" -> "Roma"
        city = re.sub(r"\b\d{5}\b", "", parts[1]).strip()
        city = re.sub(r"\b[A-Z]{2}\b$", "", city).strip()
        return city[:38] if city else street[:38]
    return street[:38]


def detect_service_angle(website: str, offer_selector: str = "auto") -> Tuple[str, str]:
    """Return (angle_key, human_readable_label) for a lead."""
    selector = (offer_selector or "auto").strip().lower()
    if selector in OFFER_LABELS:
        return selector, OFFER_LABELS[selector]

    url = (website or "").strip().lower()
    if not url or url in {"nan", "none", "null", "n/a", "-"}:
        return "no_website", OFFER_LABELS["no_website"]

    if any(domain in url for domain in SOCIAL_DOMAINS):
        return "social_only", OFFER_LABELS["social_only"]

    return "local_seo", OFFER_LABELS["local_seo"]


def build_fallback_message(
    business_name: str,
    address: str,
    angle_key: str,
    rng: Optional[random.Random] = None,
) -> str:
    """Generate a fluent Italian outreach message via deterministic Spintax templates."""
    template = ITALIAN_TEMPLATES.get(angle_key, ITALIAN_TEMPLATES["full_growth"])
    loc = extract_location_hint(address)
    location_clause = f" in zona {loc}" if loc else ""
    safe_name = (business_name or "la vostra attività").strip()
    rendered = (
        template.replace("{business_name}", safe_name)
        .replace("{location_clause}", location_clause)
    )
    return resolve_spintax(rendered, rng=rng)


async def generate_ollama_message(
    business_name: str,
    address: str,
    category: str,
    website: str,
    angle_label: str,
    model: str = DEFAULT_OLLAMA_MODEL,
    ollama_url: str = OLLAMA_URL,
    timeout: float = 6.0,
) -> Optional[str]:
    """Request a personalized Italian pitch from local Ollama. Returns None on failure."""
    loc = extract_location_hint(address) or "your area"
    prompt = (
        "You are an expert Italian digital marketing consultant writing a cold WhatsApp message.\n"
        "RULES:\n"
        "- Output ONLY the message text in fluent, polite, native business Italian (use 'Lei' form).\n"
        "- Strictly 2 to 3 short sentences, maximum 310 characters total.\n"
        "- No hashtags, no emojis, no quotes around the message, no subject line, no explanations.\n"
        "- Mention the business name and their street/neighborhood naturally.\n"
        "- End with a soft, low-friction CTA offering a free 2-minute video audit.\n\n"
        f"Business Name: {business_name}\n"
        f"Category: {category or 'Local Business'}\n"
        f"Location: {loc}\n"
        f"Website: {website or 'None'}\n"
        f"Service Angle: {angle_label}\n\n"
        "Italian WhatsApp message:"
    )

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.65, "num_predict": 140},
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(ollama_url, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            text = str(data.get("response", "")).strip()
            # Clean wrapping quotes if the model added them
            text = text.strip('"').strip("'").strip()
            if len(text) < 40:
                return None
            # Hard guard so messages never exceed WhatsApp-friendly length
            if len(text) > 380:
                text = text[:377].rsplit(" ", 1)[0].rstrip(",;:") + "..."
            return text
    except Exception:
        return None


async def check_ollama_health(
    ollama_url: str = OLLAMA_URL, timeout: float = 2.0
) -> bool:
    """Quickly check whether the local Ollama server is reachable."""
    base = ollama_url.split("/api/")[0].rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(f"{base}/api/tags")
            return resp.status_code == 200
    except Exception:
        return False


async def generate_italian_pitch(
    business_name: str,
    address: str = "",
    category: str = "",
    website: str = "",
    offer_selector: str = "auto",
    use_ollama: bool = True,
    ollama_model: str = DEFAULT_OLLAMA_MODEL,
) -> Dict[str, str]:
    """Generate an Italian pitch plus detected service angle metadata."""
    angle_key, angle_label = detect_service_angle(website, offer_selector)

    if use_ollama:
        ai_msg = await generate_ollama_message(
            business_name=business_name,
            address=address,
            category=category,
            website=website,
            angle_label=angle_label,
            model=ollama_model,
        )
        if ai_msg:
            return {
                "angle_key": angle_key,
                "detected_angle": angle_label,
                "italian_message": ai_msg,
                "generation_source": "ollama",
            }

    fallback = build_fallback_message(
        business_name=business_name,
        address=address,
        angle_key=angle_key,
    )
    return {
        "angle_key": angle_key,
        "detected_angle": angle_label,
        "italian_message": fallback,
        "generation_source": "template",
    }

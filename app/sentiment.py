"""Italian reply sentiment classifier (Ollama qwen3.5:9b + deterministic keyword fallback)."""

from __future__ import annotations

import re
from typing import Dict, Optional

import httpx

from app.config import AppSettings
from app.database import Database

VALID_SENTIMENTS = (
    "Interested",
    "Question",
    "Objection",
    "Not Interested",
    "Unsubscribe",
)

# Ordered by priority so Unsubscribe / Not Interested always override softer cues.
KEYWORD_RULES = (
    (
        "Unsubscribe",
        [
            r"\bnon\s+scrivete\b",
            r"\bnon\s+scrivetemi\b",
            r"\bnon\s+contattatemi\b",
            r"\bcancellatemi\b",
            r"\brimuovetemi\b",
            r"\bnon\s+(mi\s+)?scriv",
            r"\bstop\b",
            r"\bbasta\b",
            r"\bspam\b",
            r"\bblocc",
            r"\bunsubscrib",
            r"\bopt[\s-]?out\b",
            r"\bremove\s+me\b",
            r"\bdo\s+not\s+(contact|message|call)\b",
            r"\bnessun\s+altro\s+messaggio\b",
        ],
    ),
    (
        "Not Interested",
        [
            r"\bno\s+grazie\b",
            r"\bnon\s+(ci|mi)\s+interessa\b",
            r"\bnon\s+sono\s+interessat",
            r"\bnon\s+siamo\s+interessat",
            r"\bnon\s+ne\s+abbiamo\s+bisogno\b",
            r"\blasciamo\s+perdere\b",
        ],
    ),
    (
        "Objection",
        [
            r"\bgià\s+un['’]?\s*agenzia\b",
            r"\bgia\s+un['’]?\s*agenzia\b",
            r"\bgià\s+seguit",
            r"\bnon\s+abbiamo\s+budget\b",
            r"\btroppo\s+caro\b",
            r"\bnon\s+è\s+il\s+momento\b",
            r"\bpiù\s+avanti\b",
            r"\bpiu\s+avanti\b",
            r"\bci\s+occupiamo\s+noi\b",
        ],
    ),
    (
        "Question",
        [
            r"\bquanto\s+costa\b",
            r"\bprezzo\b",
            r"\bprezzi\b",
            r"\bcome\s+funziona\b",
            r"\bin\s+cosa\s+consiste\b",
            r"\bavete\s+esempi\b",
            r"\bchi\s+siete\b",
            r"\?",
        ],
    ),
    (
        "Interested",
        [
            r"\bs[ìi]\b",
            r"\bdimmi\s+pure\b",
            r"\bvolentieri\b",
            r"\bmandami\b",
            r"\binviami\b",
            r"\bmandi\s+pure\b",
            r"\binteressa\b",
            r"\binteressat[oi]\b",
            r"\binfo\b",
            r"\bparliamone\b",
            r"\bchiam",
            r"\bvideo\b",
            r"\baudit\b",
        ],
    ),
)


def classify_sentiment_fallback(reply_text: str) -> str:
    """Fast deterministic Italian keyword/regex sentiment classifier."""
    text = (reply_text or "").strip().lower()
    if not text:
        return "Question"

    for label, patterns in KEYWORD_RULES:
        for pat in patterns:
            if re.search(pat, text, flags=re.IGNORECASE):
                return label
    return "Question"


def is_unsubscribe_request(reply_text: str) -> bool:
    """True when a reply explicitly asks to stop / unsubscribe (IT + EN keywords)."""
    text = (reply_text or "").strip().lower()
    if not text:
        return False

    # Bare keywords: a single-word "STOP" / "UNSUBSCRIBE" reply.
    if re.fullmatch(r"[\s.!?,;:_-]*(stop|unsubscribe|unsub|opt-?out|cancellami|cancellatemi|smetti|basta)[\s.!?,;:_-]*", text):
        return True

    for label, patterns in KEYWORD_RULES:
        if label != "Unsubscribe":
            continue
        if any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns):
            return True
    return False


async def classify_sentiment_ollama(
    reply_text: str,
    ollama_url: str = "http://localhost:11434/api/generate",
    model: str = "qwen3.5:9b",
    timeout: float = 6.0,
) -> Optional[str]:
    """Classify an Italian prospect reply using local Ollama."""
    prompt = (
        "Classify this Italian WhatsApp reply from a local business owner into EXACTLY ONE "
        "of these 5 labels: Interested, Question, Objection, Not Interested, Unsubscribe.\n"
        "Output ONLY the exact label with no punctuation or explanation.\n\n"
        f"Reply: {reply_text}\n"
        "Label:"
    )
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 16},
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(ollama_url, json=payload)
            if resp.status_code != 200:
                return None
            raw = str(resp.json().get("response", "")).strip()
            for label in VALID_SENTIMENTS:
                if label.lower() in raw.lower():
                    return label
            return None
    except Exception:
        return None


async def classify_italian_reply(
    reply_text: str,
    use_ollama: bool = True,
    ollama_url: str = "http://localhost:11434/api/generate",
    model: str = "qwen3.5:9b",
) -> Dict[str, str]:
    """Return {'sentiment': ..., 'source': 'ollama' | 'fallback'}."""
    if use_ollama:
        label = await classify_sentiment_ollama(reply_text, ollama_url=ollama_url, model=model)
        if label:
            return {"sentiment": label, "source": "ollama"}
    return {"sentiment": classify_sentiment_fallback(reply_text), "source": "fallback"}


def build_interested_booking_reply(business_name: str, booking_link: str) -> str:
    """Build a polite Italian auto-reply with the tracked booking link."""
    name = (business_name or "").strip()
    greeting = f"Perfetto, grazie per la risposta ({name})!" if name else "Perfetto, grazie mille per la risposta!"
    return (
        f"{greeting} Può scegliere direttamente un orario comodo di 15 minuti per vedere "
        f"insieme l'analisi gratuita qui: {booking_link}"
    )


async def process_incoming_reply(
    db: Database,
    lead_id: int,
    reply_text: str,
    settings: Optional[AppSettings] = None,
    use_ollama: bool = True,
) -> Dict[str, str]:
    """Store reply, classify sentiment, cancel pending follow-ups, and prepare optional booking reply."""
    cfg = settings or db.get_settings()
    lead = db.get_lead(lead_id)
    if not lead:
        return {"sentiment": "Question", "source": "fallback", "auto_reply": ""}

    result = await classify_italian_reply(
        reply_text,
        use_ollama=use_ollama,
        ollama_url=cfg.ollama_url,
        model=cfg.ollama_model,
    )
    sentiment = result["sentiment"]
    db.update_lead_reply(lead_id, sentiment, reply_text)

    # Always pause/cancel pending follow-ups on any reply
    reason = f"Cancelled (Reply: {sentiment})"
    db.cancel_lead_sequences(lead_id, reason=reason)
    db.log_event(
        "reply_received",
        f"{lead.get('business_name', lead_id)} replied [{sentiment}]: {reply_text[:100]}",
        lead_id=lead_id,
    )

    auto_reply = ""
    if sentiment == "Interested" and cfg.auto_reply_interested_with_booking:
        booking_link = f"{cfg.public_base_url.rstrip('/')}/b/{lead_id}"
        auto_reply = build_interested_booking_reply(lead.get("business_name", ""), booking_link)
        db.log_event(
            "auto_reply_queued",
            f"Queued booking link reply for {lead.get('business_name', lead_id)}.",
            lead_id=lead_id,
        )

    return {
        "sentiment": sentiment,
        "source": result["source"],
        "auto_reply": auto_reply,
    }

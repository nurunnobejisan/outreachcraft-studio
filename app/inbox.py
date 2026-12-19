"""v3 Upgrade 4: Interactive Reply Co-Pilot & objection-handling response drafts."""

from __future__ import annotations

from typing import Dict, List

OBJECTION_DRAFTS_IT: Dict[str, List[str]] = {
    "Question": [
        (
            "Ottima domanda! Il nostro pacchetto parte da una consulenza iniziale gratuita di 15 minuti "
            "per mostrare esattamente cosa migliorare su Google Maps e sito. Vuole che Le invii "
            "il link per scegliere un orario comodo?"
        ),
        (
            "Funziona in modo molto semplice: analizziamo la scheda Google e il sito, applichiamo "
            "gli interventi tecnici e monitoriamo le nuove richieste. Posso mandarLe un breve "
            "video di 2 minuti con un esempio pratico?"
        ),
    ],
    "Objection": [
        (
            "Capisco perfettamente e mi fa piacere che siate già seguiti! Molti clienti ci contattano "
            "solo per un secondo parere gratuito senza impegno sulla parte Local SEO e prenotazioni. "
            "Se vuole, Le lascio volentieri il mini-audit in PDF."
        ),
        (
            "Nessun problema, rispetto assolutamente il vostro budget e i vostri tempi. "
            "Le andrebbe se Le inviassi comunque 2 consigli rapidi gratuiti che potete applicare "
            "subito internamente?"
        ),
    ],
    "Interested": [
        (
            "Fantastico! Può scegliere direttamente uno slot gratuito di 15 minuti qui: {Booking_Link} "
            "Così guardiamo insieme l'analisi della vostra attività."
        ),
        (
            "Grazie mille per l'interesse! Le preparo subito il mini-audit personalizzato e intanto "
            "qui trova il calendario per fissare una rapida chiamata: {Booking_Link}"
        ),
    ],
}


def generate_copilot_drafts(sentiment: str, business_name: str = "", booking_link: str = "") -> List[str]:
    """Return 2 polite, persuasive Italian co-pilot reply drafts tailored to sentiment."""
    templates = OBJECTION_DRAFTS_IT.get(sentiment, OBJECTION_DRAFTS_IT["Question"])
    drafts: List[str] = []
    for tpl in templates:
        text = tpl.replace("{Booking_Link}", booking_link or "il nostro calendario")
        if business_name and sentiment == "Interested":
            text = f"{business_name} — {text}"
        drafts.append(text)
    return drafts

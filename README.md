# OutreachCraft Studio

Local, zero-cost, anti-ban WhatsApp Web cold outreach studio built for digital marketing agencies targeting Italian local businesses from Google Maps `.csv` and `.xlsx` exports.

- **UI Language:** English
- **Generated Outreach Messages:** 100% fluent, polite business Italian (`Lei` form)
- **Design System:** Clean light mode matching `nurunnobejisan/SEO-Studio` and `nurunnobejisan/metacraft-studio`

## Features

- **Smart Lead Importer & Auto-Column Mapper:** Drag-and-drop `.csv` / `.xlsx` uploads with Italian (`+39 3xx` mobile vs `+39 0xx` landline) and international phone classification.
- **Deduplication & History (`outreach.db`):** SQLite persistence prevents messaging the same phone number twice across campaigns.
- **Context-Aware Italian Pitch Generator:**
  - Empty website -> Website + Google Maps visibility pitch
  - Instagram / Facebook link only -> Dedicated booking/menu website + Local SEO pitch
  - Existing website -> Local SEO, Google Business Profile ranking, or Meta/Google Ads pitch
  - Local **Ollama** (`qwen3.5:9b`) generation with 6s timeout and deterministic Italian **Spintax** fallback.
- **Anti-Ban Safety Engine:**
  - Modes: `Auto Send`, `Draft Mode (Safe Review)`, `Verify WhatsApp Only`
  - Randomized inter-message delays (`28–52s` default)
  - Batch cooldown (`3–5 minutes` every `15` messages)
  - Daily cap guardrail (`40`/day default)
  - Live `Pause`, `Resume`, and `Emergency Stop` controls
- **One-Click CSV/XLSX Export:** Full campaign report including `Cleaned_Phone`, `Number_Type`, `Detected_Angle`, `Italian_Message`, `WhatsApp_Status`, and `Sent_At`.

## Quick Start (macOS / Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### Optional: Local Ollama AI Personalization

```bash
ollama pull qwen3.5:9b
ollama serve
```

If Ollama is offline, OutreachCraft Studio automatically falls back to its built-in Italian Spintax template engine.

### Run the App

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. On the first campaign launch, scan the WhatsApp Web QR code once — your session is saved locally in `./wa_session`.

### Run Tests

```bash
pytest -v
```

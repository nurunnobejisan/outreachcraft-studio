# OutreachCraft Studio v2

Local, zero-cost, multi-channel cold outreach studio for digital marketing agencies targeting Italian local businesses from `.csv`, `.xlsx`, and Google Sheets.

- **UI, Codebase & Logs:** 100% English
- **Outbound Messages & Follow-Ups:** 100% fluent business Italian (`Lei` / warm `Voi` form)
- **Design System:** Crisp light mode matching `nurunnobejisan/SEO-Studio` and `nurunnobejisan/metacraft-studio`

## Integrated Modules (v2)

1. **Core Importer & Phone Classifier (`app/parser.py`):** CSV/XLSX upload, auto-column mapping (including `Email`), Italian (`+39 3xx` mobile vs `+39 0xx` landline) and international phone classification, deduplication.
2. **Italian AI Pitch Engine (`app/personalizer.py`):** Service angle auto-detection (No Website, Social-Only, Existing Website) powered by local Ollama (`qwen3.5:9b`) with deterministic Italian Spintax fallback.
3. **Anti-Ban Playwright Worker (`app/worker.py`):** Persistent `./wa_session`, `Auto Send` / `Draft` / `Verify Only` modes, `28–52s` randomized delays, `3–5 min` batch cooldowns, daily cap (`40/day`), `Europe/Rome` business-hours guard.
4. **Smart Follow-Up Scheduler (`app/scheduler.py`):** APScheduler + SQLite job store for Day 3 / Day 7 / Day 14 Italian follow-ups; auto-cancels on reply or booking.
5. **Two-Way Google Sheets Sync (`app/sheets_sync.py`):** Inbound lead pull + outbound live status writeback via `gspread` and `credentials.json`.
6. **Reply Sentiment Analysis (`app/sentiment.py`):** Classifies Italian replies into `Interested`, `Question`, `Objection`, `Not Interested`, or `Unsubscribe` via Ollama or keyword fallback.
7. **Multi-Channel Email Fallback (`app/email_fallback.py`):** Async website email extractor (`httpx` + `BeautifulSoup`) + SMTP Italian cold email sender with `List-Unsubscribe`.
8. **Calendar Booking Link & Click Tracker (`app/booking.py`):** Generates tracked `/b/{lead_id}` redirect links with UTM parameters, logs clicks, and halts sequences when marked `Booked`.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

### Run Tests & Server

```bash
python -m pytest -v
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

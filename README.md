# OutreachCraft Studio v3 (Agency & Scale Edition)

A local, zero-cost, multi-channel cold outreach, automation, and WhatsApp Story studio built for agencies and businesses targeting local or international markets from `.csv`, `.xlsx`, and Google Sheets sources.

- **UI, Codebase & Logs:** 100% English
- **Outbound Messages & Stories:** Multi-language support (**Italian**, **English**, **Bangla**) with local **Ollama (`qwen3.5:9b`)** AI and deterministic Spintax/template fallbacks
- **Dual Interfaces:**
  - **Classic All-in-One Dashboard:** Served by FastAPI at `http://127.0.0.1:8000`
  - **Modern Next.js UI (`frontend/`):** Next.js + TypeScript + Tailwind CSS + shadcn/ui + Lucide + Motion + Recharts at `http://localhost:3000`

---

## Key Features

### Core Outreach Engine
- **Universal Multi-Country Lead Importer (`app/parser.py`):** Drag-and-drop `.csv` / `.xlsx` upload, automatic column mapping (`Place Name`, `Phone`, `Website`, `Address`, `Category`, `Email`), target country selector (`+39`, `+880`, `+44`, `+1`, `+49`, `+33`, `+34`, `+41`, `+971`, `+91`, `+966`, `+61`, or Auto), `Mobile` vs. `Landline` classification, and SQLite deduplication.
- **Interactive 3-Step Setup Wizard:** Automatically asks what you want to promote, your customer country/language, and your preferred outreach channel on first launch—persisted in `localStorage` and re-openable anytime from the header.
- **AI Pitch & Spintax Engine (`app/personalizer.py`):** Context-aware service angle detection (No Website, Social-Only, Existing Website) powered by local Ollama (`qwen3.5:9b`) with fast deterministic template fallbacks.
- **Anti-Ban Playwright Worker (`app/worker.py`):** Persistent `./wa_session` login, auto-cleans stale Chromium lock files (`SingletonLock`), falls back to system Google Chrome if bundled Chromium is unavailable, randomized delays (`28–52s`), batch cooldowns (`3–5 min` every `15`), daily send cap, business-hours guard (`Europe/Rome`), and live `Pause` / `Resume` / `Emergency Stop` / `Reset Status` controls.
- **Pluggable WhatsApp Send Providers (`app/providers/`):** Choose between the built-in Playwright WhatsApp Web worker and **WaAPI (waapi.app)** via `SEND_PROVIDER` in `.env` (or the Settings UI). Both share the same guardrails, global suppression list, and send audit trail — see [WhatsApp Send Providers](#whatsapp-send-providers-playwright--waapi).

### Agency & Scale Modules (v3)
1. **WhatsApp Story Studio (`app/story.py`):** Generates `1080×1920` vertical PNG status cards (3 themes) + AI captions (`EN` / `IT` / `BN`) and auto-uploads directly to WhatsApp Web Status.
2. **Live Website Auditor & PDF Reports (`app/auditor.py`, `app/pdf_audit.py`):** Non-intrusive 5-second website audit (HTTPS, viewport, meta tags, booking links, menu, LocalBusiness schema) + 1-page Italian diagnostic PDF export.
3. **Smart Follow-Up Scheduler (`app/scheduler.py`):** SQLite-backed `APScheduler` for Day 3 / Day 7 / Day 14 follow-ups inside business hours; auto-cancels on reply, unsubscribe, or booking.
4. **Two-Way Google Sheets Sync (`app/sheets_sync.py`):** Inbound lead pull + outbound live status writeback via `gspread` and Service Account `credentials.json`.
5. **Reply Sentiment Analysis & Co-Pilot (`app/sentiment.py`, `app/inbox.py`):** Classifies replies into `Interested`, `Question`, `Objection`, `Not Interested`, or `Unsubscribe` with suggested response drafts.
6. **Multi-Channel Email Fallback (`app/email_fallback.py`):** Async website email scraper (`/contatti`, `/contact`, `mailto:`) + SMTP sender with `List-Unsubscribe`.
7. **Booking Link & Click Tracker (`app/booking.py`):** Tracked `/b/{lead_id}` redirects with UTM parameters, click counting, and `Booked` conversion toggle.
8. **Multi-Account Pool, A/B Analytics & Webhooks (`app/accounts.py`, `app/analytics.py`, `app/webhooks.py`):** Progressive warm-up caps, sticky round-robin routing, variant conversion metrics, and outbound webhook events (n8n/Make/Zapier compatible).
9. **Inbound WaAPI Webhook (`app/waapi_webhook.py`):** Delivery-status updates (`message_ack`) and incoming replies (`message` / `message_create`) feed the inbox, sentiment analysis, follow-up cancellation and the global suppression list.

### Backend Hardening
- Centralized rotating file + console logging (`app/logging_config.py` → `logs/outreachcraft.log`)
- Request tracing (`X-Request-ID`, `X-Process-Time-Ms`), security headers (`nosniff`, `DENY`, `Referrer-Policy`), and global error handling (`app/middleware.py`)
- Sliding-window rate limiter, SSRF URL protection (`app/validation.py`), and strict upload validation (`.csv`/`.xlsx`/`.xls`, max `15 MB`)
- Health checks at both `/health` and `/api/health`, diagnostics at `/api/system/status`, and safe online SQLite hot backup at `POST /api/system/backup`

---

## Step-by-Step Setup Guide (Anyone Can Follow)

### 1. Prerequisites (One-Time Install)
- **Python 3.10+** (Python 3.9 compatible for core server via lazy `pdf_audit` import)
- **Git**
- **Node.js 18+** *(optional — only needed for the Next.js UI on `:3000`)*
- **Ollama** *(optional — local AI; built-in fallbacks work offline)*

### 2. Clone & Install Backend
```bash
git clone https://github.com/nurunnobejisan/outreachcraft-studio.git
cd outreachcraft-studio

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

### 3. Run the Backend & Classic Dashboard (`:8000`)
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Open **http://127.0.0.1:8000** in your browser.

### 4. Run the Modern Next.js UI (`:3000`, Optional)
Open a **new** Terminal tab:
```bash
cd outreachcraft-studio/frontend
npm install
npm run dev
```
Open **http://localhost:3000** in your browser (proxies `/api/*` and `/b/*` automatically to `:8000`).

### 5. Optional: Local Ollama AI
```bash
ollama pull qwen3.5:9b
ollama serve
```

---

## How to Use

1. **Complete the Setup Wizard:** On first visit, choose your offer/goal, target country, language, brand name, and preferred channel.
2. **Import Leads:** In **Campaigns & Leads**, drag and drop a `.csv` or `.xlsx` file. Verify auto-mapped columns (`Business Name`, `Phone`, `Website`, `Filter: Mobile Only`).
3. **Preview & Launch:** Click **Preview 5 Italian Pitches** to review/edit messages, then click **Start Campaign**. On the very first run, scan the WhatsApp Web QR code once (saved in `./wa_session`) — or switch to WaAPI in **Settings** as described below.
4. **Monitor & Export:** Watch live progress in the **Live Execution Console**, use **Pause / Resume / Emergency Stop** anytime, and export full reports as `.csv` or `.xlsx`.
5. **Story Studio:** Open **Story Studio**, enter headline/subtitle/CTA, pick a theme and language, click **Generate Story + Caption**, and click **Auto-Upload to WhatsApp Status**.

### Google Sheets Two-Way Sync (Optional)
1. Enable **Google Sheets API** & **Google Drive API** in Google Cloud Console.
2. Create a Service Account → download its JSON key → save as `credentials.json` inside `outreachcraft-studio/`.
3. Share your Google Sheet with the Service Account `client_email` as **Editor**.
4. In the **Google Sheets Sync** tab, enter your **Google Sheet ID** and **Tab Name** (default: `Leads`), click **Save Sheets Config**, and click **Sync Now**.

---

## WhatsApp Send Providers (Playwright / WaAPI)

Two backends implement the shared `SendProvider` interface (`app/providers/base.py`):

| Provider | File | Notes |
| --- | --- | --- |
| `playwright` (default) | `app/providers/playwright_provider.py` | Wraps the existing WhatsApp Web automation worker (`./wa_session`, QR scan). |
| `waapi` | `app/providers/waapi.py` | WaAPI cloud API (`https://waapi.app`) over `httpx` with Bearer auth, timeout, retries with backoff and error mapping. |

The active backend is selected by **`SEND_PROVIDER` in `.env` only** (or via the Settings page, which rewrites that key). `WAAPI_TOKEN`, `WAAPI_INSTANCE_ID`, `WAAPI_BASE_URL` and `SEND_PROVIDER` are read exclusively from `.env`; the token is never hardcoded, logged, or returned by an API endpoint.

### WaAPI Setup (waapi.app)

1. Create a WaAPI account and an instance at [waapi.app](https://waapi.app), then scan the QR code to connect your WhatsApp number.
2. Copy your API token and instance ID from the WaAPI dashboard into `.env` (see `.env.example`):

   ```dotenv
   SEND_PROVIDER=waapi
   WAAPI_TOKEN=your-waapi-api-token
   WAAPI_INSTANCE_ID=12345
   WAAPI_BASE_URL=https://waapi.app/api/v1
   ```

   `WAAPI_BASE_URL` defaults to `https://waapi.app/api/v1`; only change it for a self-hosted/proxy gateway.

3. Expose the backend publicly (WaAPI must reach it). For local development use a tunnel (e.g. `ngrok http 8000` or `cloudflared tunnel --url http://127.0.0.1:8000`) and set `PUBLIC_BASE_URL` accordingly.
4. In the WaAPI dashboard (instance → Webhooks) subscribe this URL with the `message` and `message_ack` events (optionally `message_create`):

   ```
   https://your-public-host/api/webhooks/waapi
   ```

   The endpoint matches `instanceId` against `WAAPI_INSTANCE_ID`, classifies replies through `app/inbox.py` + `app/sentiment.py`, auto-cancels follow-ups on any reply, and suppresses numbers that reply with stop/unsubscribe keywords. `message_ack` updates the send audit (`sent` → `delivered` → `read`, or `failed`).

5. Verify the connection and send a test message from **Settings → WhatsApp Send Provider** (uses `get_status()` and `POST /api/providers/test-send`), or with curl:

   ```bash
   curl -s http://127.0.0.1:8000/api/providers/status
   curl -s -X POST http://127.0.0.1:8000/api/providers/test-send \
     -H 'Content-Type: application/json' \
     -d '{"phone": "+39 333 123 4567", "message": "Test from OutreachCraft"}'
   ```

### WaAPI API calls used

| Purpose | Request |
| --- | --- |
| Send text | `POST /instances/{id}/client/action/send-message` — `{"chatId": "<digits>@c.us", "message": "..."}` |
| Send image | `POST /instances/{id}/client/action/send-media` — `{"chatId", "mediaBase64", "mediaName", "mediaCaption"}` |
| Verify number | `POST /instances/{id}/client/action/is-registered-user` — `{"contactId": "<digits>@c.us"}` |
| Connection status | `GET /instances/{id}/client/status` |

All calls use `Authorization: Bearer <WAAPI_TOKEN>`. WaAPI returns HTTP 200 with `data.status: "error"` for some action failures, so both the HTTP status and the envelope are checked. HTTP 401/403/404/409/422 are not retried; 429, 5xx, network errors and timeouts are retried with exponential backoff (3 attempts total). Phone numbers are normalized to digits-only E.164 and converted to the WaAPI `chatId` format (`<country><number>@c.us`).

### Suppression list & send audit

- Every send attempt (campaign, follow-up, test) is written to the `send_audit` table with lead, timestamp, provider and status.
- Unsubscribed numbers are stored in `suppression_list`; the worker, test-send endpoint and webhook handler block them. A reply classified as `Unsubscribe` (or containing stop/unsubscribe keywords) adds the number automatically and cancels pending follow-ups.
- Inspect via `GET /api/suppression` and `GET /api/sends/audit`; remove a number with `DELETE /api/suppression/{phone}`.

### Switching providers

Use the Settings page selector or edit `.env` directly:

```dotenv
SEND_PROVIDER=playwright   # existing WhatsApp Web worker
SEND_PROVIDER=waapi        # WaAPI cloud API
```

The worker keeps the same guardrails on both providers: randomized delays, batch cooldowns, daily cap, business-hours window, pause/resume/stop, suppression checks and audit logging.

### Provider tests

`tests/test_waapi_provider.py` mocks WaAPI with `httpx.MockTransport` and covers success, 4xx (auth/instance/not-registered), 5xx retries, 429 rate limiting, timeouts, network errors, media sends and status checks. `tests/test_waapi_webhook.py` covers incoming replies, unsubscribe suppression, delivery acks and the HTTP endpoints; `tests/test_provider_worker.py` covers the WaAPI campaign runner (suppression, daily cap, verify mode, audit).

---

## Running for Another Device or Client

To keep each company/client completely isolated (separate `wa_session/`, `outreach.db`, Google Sheet, SMTP, and Booking URL), clone into a separate folder and run on another port:

```bash
git clone https://github.com/nurunnobejisan/outreachcraft-studio.git client-2-outreach
cd client-2-outreach
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

---

## Testing

```bash
python -m pytest -v
```

All **83 unit & API integration tests** pass out of the box (including mocked WaAPI send, webhook, suppression, audit, and worker guardrail tests).

---

## Security & Safety Best Practices

- Never commit `.env`, `credentials.json`, `wa_session/`, `wa_sessions/`, `*.db`, `audits/`, `stories/`, `logs/`, or `backups/` (all pre-configured in `.gitignore`).
- For new WhatsApp numbers, start in **Draft Mode** or keep daily volume low (`10–20/day`) before scaling up.
- Create regular database snapshots via `POST /api/system/backup` or the **Settings** page in the Next.js UI.

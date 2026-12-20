"""FastAPI application entry point for OutreachCraft Studio v2."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.accounts import calculate_warmup_daily_cap
from app.analytics import compute_ab_variant_metrics
from app.auditor import audit_website
from app.booking import record_click_and_get_destination
from app.config import AppSettings, AUDITS_DIR, DB_PATH, SESSION_DIR, STATIC_DIR
from app.database import Database
from app.email_fallback import send_fallback_email_for_lead
from app.envfile import set_env_value
from app.exporter import export_leads_csv, export_leads_xlsx
from app.inbox import generate_copilot_drafts
from app.logging_config import logger
from app.middleware import SecurityAndTracingMiddleware
from app.parser import auto_detect_columns, load_dataframe, parse_leads_from_dataframe
from app.personalizer import (
    DEFAULT_OLLAMA_MODEL,
    check_ollama_health,
    detect_service_angle,
    generate_italian_pitch,
)
from app.providers import active_provider_name, get_provider, provider_catalog
from app.providers.waapi import normalize_e164
from app.scheduler import FollowUpScheduler, is_within_business_hours
from app.sentiment import process_incoming_reply
from app.sheets_sync import sync_google_sheet_two_way
from app.waapi_webhook import handle_waapi_webhook
from app.webhooks import dispatch_webhook
from app.worker import CampaignWorker

db = Database(DB_PATH)
worker = CampaignWorker(db=db, session_dir=SESSION_DIR)
followup_scheduler = FollowUpScheduler(db=db)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("OutreachCraft Studio v3 starting up...")
    followup_scheduler.start()
    yield
    followup_scheduler.shutdown()
    logger.info("OutreachCraft Studio v3 shut down cleanly.")


app = FastAPI(title="OutreachCraft Studio v3", version="3.0.0", lifespan=lifespan)
app.add_middleware(SecurityAndTracingMiddleware)

# In-memory cache of the most recently uploaded spreadsheet for column remapping.
_uploaded_cache: Dict[str, Any] = {"filename": "", "df": None, "columns": []}

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class PreviewRequest(BaseModel):
    mapping: Dict[str, Optional[str]]
    phone_filter: str = "mobile_only"
    custom_prefix: str = ""
    default_country_code: str = "39"
    offer_selector: str = "auto"
    use_ollama: bool = True
    ollama_model: str = DEFAULT_OLLAMA_MODEL
    preview_limit: int = 5


class CampaignCreateRequest(BaseModel):
    name: str = Field(default="Italian Local Outreach Campaign")
    mapping: Dict[str, Optional[str]]
    phone_filter: str = "mobile_only"
    custom_prefix: str = ""
    default_country_code: str = "39"
    offer_selector: str = "auto"
    execution_mode: str = "auto_send"
    use_ollama: bool = True
    ollama_model: str = DEFAULT_OLLAMA_MODEL
    min_delay: int = 28
    max_delay: int = 52
    batch_size: int = 15
    daily_cap: int = 40
    excluded_rows: List[int] = Field(default_factory=list)
    message_overrides: Dict[str, str] = Field(default_factory=dict)
    headless: bool = False


class LeadMessageUpdate(BaseModel):
    italian_message: str
    detected_angle: Optional[str] = None


class ReplyAnalyzeRequest(BaseModel):
    lead_id: int
    reply_text: str
    use_ollama: bool = True


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
@app.get("/api/health")
async def health() -> Dict[str, Any]:
    cfg = db.get_settings()
    ollama_ok = await check_ollama_health(cfg.ollama_url)
    return {
        "status": "ok",
        "version": "3.0.0",
        "ollama_online": ollama_ok,
        "ollama_model": cfg.ollama_model,
        "sent_today": db.get_sent_today_count(),
        "emails_sent_today": db.get_emails_sent_today_count(),
        "within_business_hours": is_within_business_hours(
            tz_name=cfg.timezone,
            start_str=cfg.business_hour_start,
            end_str=cfg.business_hour_end,
        ),
        "worker_state": worker.state,
    }


# ── Settings ─────────────────────────────────────────────────────────────────
@app.get("/api/settings")
async def get_settings() -> Dict[str, Any]:
    return db.get_settings().masked_dict()


@app.put("/api/settings")
async def update_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    current = db.get_settings().model_dump()
    for key, val in payload.items():
        if key == "smtp_pass" and val == "••••••••":
            continue
        if key in current:
            current[key] = val
    updated = AppSettings(**current)
    db.save_settings(updated)
    db.log_event("settings_updated", "Updated runtime settings.")
    return updated.masked_dict()


# ── Upload / Preview / Campaign Start ────────────────────────────────────────
@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)) -> Dict[str, Any]:
    from app.validation import validate_upload_file

    raw_name = file.filename or "leads.csv"
    content = await file.read()
    ok, result_name_or_err = validate_upload_file(raw_name, len(content))
    if not ok:
        raise HTTPException(status_code=400, detail=result_name_or_err)
    filename = result_name_or_err

    try:
        df = load_dataframe(content, filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    columns = list(df.columns)
    detected = auto_detect_columns(columns)

    _uploaded_cache["filename"] = filename
    _uploaded_cache["df"] = df
    _uploaded_cache["columns"] = columns

    contacted = db.get_contacted_phones()
    leads, stats = parse_leads_from_dataframe(df, detected, contacted_phones=contacted)

    return {
        "filename": filename,
        "columns": columns,
        "mapping": detected,
        "stats": stats,
        "sample_rows": leads[:10],
    }


@app.post("/api/preview")
async def preview_campaign(req: PreviewRequest) -> Dict[str, Any]:
    df = _uploaded_cache.get("df")
    if df is None:
        raise HTTPException(status_code=400, detail="Please upload a CSV or XLSX file first.")

    contacted = db.get_contacted_phones()
    leads, stats = parse_leads_from_dataframe(
        df,
        req.mapping,
        contacted_phones=contacted,
        phone_filter=req.phone_filter,
        custom_prefix=req.custom_prefix,
        default_country_code=req.default_country_code,
    )

    previews: List[Dict[str, Any]] = []
    preview_count = 0

    for lead in leads:
        angle_key, angle_label = detect_service_angle(lead["website"], req.offer_selector)
        lead["detected_angle"] = angle_label
        lead["angle_key"] = angle_key

        if lead["included"] and preview_count < req.preview_limit:
            pitch = await generate_italian_pitch(
                business_name=lead["business_name"],
                address=lead["address"],
                category=lead["category"],
                website=lead["website"],
                offer_selector=req.offer_selector,
                use_ollama=req.use_ollama,
                ollama_model=req.ollama_model,
            )
            lead["italian_message"] = pitch["italian_message"]
            lead["generation_source"] = pitch["generation_source"]
            lead["detected_angle"] = pitch["detected_angle"]
            previews.append(
                {
                    "row_index": lead["row_index"],
                    "business_name": lead["business_name"],
                    "cleaned_phone": lead["cleaned_phone"],
                    "number_type": lead["number_type"],
                    "detected_angle": lead["detected_angle"],
                    "italian_message": lead["italian_message"],
                    "generation_source": lead["generation_source"],
                }
            )
            preview_count += 1
        else:
            pitch = await generate_italian_pitch(
                business_name=lead["business_name"],
                address=lead["address"],
                category=lead["category"],
                website=lead["website"],
                offer_selector=req.offer_selector,
                use_ollama=False,
            )
            lead["italian_message"] = pitch["italian_message"]
            lead["generation_source"] = "template"

    return {"stats": stats, "leads": leads[:200], "previews": previews}


@app.post("/api/campaigns/start")
async def start_campaign(req: CampaignCreateRequest) -> Dict[str, Any]:
    df = _uploaded_cache.get("df")
    if df is None:
        raise HTTPException(status_code=400, detail="Please upload a CSV or XLSX file first.")

    contacted = db.get_contacted_phones()
    leads, _ = parse_leads_from_dataframe(
        df,
        req.mapping,
        contacted_phones=contacted,
        phone_filter=req.phone_filter,
        custom_prefix=req.custom_prefix,
        default_country_code=req.default_country_code,
    )

    excluded = set(req.excluded_rows)
    for lead in leads:
        if lead["row_index"] in excluded:
            lead["included"] = False
            if lead["status"] == "Queued":
                lead["status"] = "Excluded"

        override = req.message_overrides.get(str(lead["row_index"]))
        if override:
            _, angle_label = detect_service_angle(lead["website"], req.offer_selector)
            lead["italian_message"] = override.strip()
            lead["detected_angle"] = angle_label
            lead["generation_source"] = "manual"
        else:
            # Generate pitches instantly with deterministic templates so WhatsApp Web
            # opens immediately instead of blocking for minutes on sequential Ollama calls.
            pitch = await generate_italian_pitch(
                business_name=lead["business_name"],
                address=lead["address"],
                category=lead["category"],
                website=lead["website"],
                offer_selector=req.offer_selector,
                use_ollama=False,
                ollama_model=req.ollama_model,
            )
            lead["italian_message"] = pitch["italian_message"]
            lead["detected_angle"] = pitch["detected_angle"]
            lead["generation_source"] = pitch["generation_source"]

    campaign_id = db.create_campaign(
        name=req.name,
        source_filename=_uploaded_cache.get("filename", ""),
        execution_mode=req.execution_mode,
        offer_selector=req.offer_selector,
        use_ollama=req.use_ollama,
        ollama_model=req.ollama_model,
        min_delay=req.min_delay,
        max_delay=req.max_delay,
        batch_size=req.batch_size,
        daily_cap=req.daily_cap,
    )
    inserted_ids = db.insert_leads(campaign_id, leads)

    # Enroll eligible leads in follow-up sequences
    for lead_id, lead in zip(inserted_ids, leads):
        if lead["included"] and lead["status"] == "Queued":
            followup_scheduler.enroll_lead(lead_id, lead["business_name"])

    started = await worker.start_campaign(
        campaign_id=campaign_id,
        execution_mode=req.execution_mode,
        min_delay=req.min_delay,
        max_delay=req.max_delay,
        batch_size=req.batch_size,
        daily_cap=req.daily_cap,
        headless=req.headless,
    )
    if not started:
        raise HTTPException(status_code=409, detail="Another campaign is currently running.")

    return {"campaign_id": campaign_id, "status": "started"}


@app.get("/api/campaigns")
async def list_campaigns() -> Dict[str, Any]:
    return {"campaigns": db.list_campaigns()}


@app.get("/api/campaigns/{campaign_id}")
async def get_campaign(campaign_id: int) -> Dict[str, Any]:
    campaign = db.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"campaign": campaign, "leads": db.get_campaign_leads(campaign_id)}


@app.patch("/api/leads/{lead_id}")
async def update_lead_message(lead_id: int, body: LeadMessageUpdate) -> Dict[str, Any]:
    db.update_lead_message(lead_id, body.italian_message, body.detected_angle)
    return {"status": "updated", "lead_id": lead_id}


# ── Worker Controls ──────────────────────────────────────────────────────────
@app.get("/api/worker/status")
async def worker_status() -> Dict[str, Any]:
    status = worker.get_status()
    if worker.active_campaign_id:
        status["leads"] = db.get_campaign_leads(worker.active_campaign_id)
    return status


@app.post("/api/worker/pause")
async def worker_pause() -> Dict[str, str]:
    worker.pause()
    return {"state": worker.state}


@app.post("/api/worker/resume")
async def worker_resume() -> Dict[str, str]:
    worker.resume()
    return {"state": worker.state}


@app.post("/api/worker/stop")
async def worker_stop() -> Dict[str, str]:
    worker.stop()
    return {"state": worker.state}


@app.post("/api/worker/reset")
async def worker_reset() -> Dict[str, str]:
    if not (worker._task and not worker._task.done()):
        worker.state = "idle"
        worker.current_lead_id = None
        worker.current_lead_name = ""
        worker.cooldown_remaining = 0
        worker.logs.clear()
    return {"state": worker.state}


# ── Module 1: Follow-Up Sequences ────────────────────────────────────────────
@app.get("/api/followups")
async def list_followups() -> Dict[str, Any]:
    return {"sequences": db.list_sequences(limit=150)}


@app.post("/api/followups/{lead_id}/cancel")
async def cancel_followups(lead_id: int) -> Dict[str, Any]:
    count = followup_scheduler.cancel_for_lead(lead_id, reason="Cancelled (Manual)")
    return {"cancelled": count}


# ── Module 2: Google Sheets Sync ─────────────────────────────────────────────
@app.get("/api/sheets/status")
async def sheets_status() -> Dict[str, Any]:
    return db.get_sheet_sync_state()


@app.post("/api/sheets/sync")
async def sheets_sync_now() -> Dict[str, Any]:
    return sync_google_sheet_two_way(db)


# ── Module 3: Inbox & Sentiment Analysis ─────────────────────────────────────
@app.get("/api/inbox")
async def get_inbox() -> Dict[str, Any]:
    return {
        "replies": db.get_leads_with_replies(limit=200),
        "events": db.get_recent_events(limit=40),
    }


@app.post("/api/inbox/analyze")
async def analyze_reply(req: ReplyAnalyzeRequest) -> Dict[str, Any]:
    return await process_incoming_reply(
        db=db,
        lead_id=req.lead_id,
        reply_text=req.reply_text,
        use_ollama=req.use_ollama,
    )


# ── Module 4: Email Fallback ─────────────────────────────────────────────────
@app.post("/api/email-fallback/run/{lead_id}")
async def run_email_fallback(lead_id: int) -> Dict[str, Any]:
    return await send_fallback_email_for_lead(db, lead_id)


# ── Module 5: Booking Link Redirect & Conversion Toggle ──────────────────────
@app.get("/b/{lead_id}")
async def booking_redirect(lead_id: int) -> RedirectResponse:
    dest = record_click_and_get_destination(db, lead_id)
    if not dest:
        raise HTTPException(status_code=404, detail="Booking URL not configured.")
    return RedirectResponse(url=dest, status_code=302)


@app.post("/api/leads/{lead_id}/book")
async def mark_booked(lead_id: int) -> Dict[str, Any]:
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    db.mark_lead_booked(lead_id)
    db.log_event("booking_confirmed", f"{lead.get('business_name', lead_id)} marked as Booked.", lead_id=lead_id)
    return {"status": "Booked", "lead_id": lead_id}


# ── Export ───────────────────────────────────────────────────────────────────
@app.get("/api/campaigns/{campaign_id}/export/{fmt}")
async def export_campaign(campaign_id: int, fmt: str) -> Response:
    campaign = db.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    leads = db.get_campaign_leads(campaign_id)
    safe_name = f"outreachcraft_campaign_{campaign_id}"

    if fmt.lower() == "csv":
        data = export_leads_csv(leads)
        return Response(
            content=data,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.csv"'},
        )
    if fmt.lower() == "xlsx":
        data = export_leads_xlsx(leads)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported format. Use 'csv' or 'xlsx'.")


# ── v3: Live Website Auditor & 1-Page Italian PDF ────────────────────────────
class AuditRequest(BaseModel):
    website_url: str = ""
    business_name: str = "Business"
    lead_id: Optional[int] = None


@app.post("/api/audit")
async def run_live_audit(req: AuditRequest) -> Dict[str, Any]:
    return await audit_website(req.website_url)


@app.get("/api/audit/{lead_id}/pdf")
async def download_audit_pdf(lead_id: int) -> FileResponse:
    from app.pdf_audit import generate_italian_audit_pdf

    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    audit_data = await audit_website(lead.get("website", ""))
    pdf_path = generate_italian_audit_pdf(
        lead_id=lead_id,
        business_name=lead.get("business_name", f"Lead #{lead_id}"),
        website=lead.get("website", ""),
        audit_data=audit_data,
        output_dir=AUDITS_DIR,
    )
    return FileResponse(
        str(pdf_path),
        media_type="application/pdf",
        filename=f"audit_{lead_id}.pdf",
    )


# ── v3: A/B Pitch Testing & Conversion Analytics ─────────────────────────────
@app.get("/api/analytics/{campaign_id}")
async def campaign_analytics(campaign_id: int) -> Dict[str, Any]:
    leads = db.get_campaign_leads(campaign_id)
    return {"variants": compute_ab_variant_metrics(leads)}


# ── v3: Reply Co-Pilot Drafts ────────────────────────────────────────────────
@app.get("/api/inbox/{lead_id}/copilot")
async def inbox_copilot(lead_id: int) -> Dict[str, Any]:
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    cfg = db.get_settings()
    booking_link = f"{cfg.public_base_url.rstrip('/')}/b/{lead_id}"
    drafts = generate_copilot_drafts(
        sentiment=lead.get("reply_sentiment") or "Question",
        business_name=lead.get("business_name", ""),
        booking_link=booking_link,
    )
    return {"lead_id": lead_id, "sentiment": lead.get("reply_sentiment"), "drafts": drafts}


# ── v3: Outbound Webhook Test ────────────────────────────────────────────────
@app.post("/api/webhooks/test")
async def test_webhook() -> Dict[str, Any]:
    return await dispatch_webhook(
        db,
        event_name="webhook.test",
        payload={"message": "OutreachCraft Studio v3 webhook check"},
    )


# ── WhatsApp Send Providers (Playwright worker / WaAPI) ──────────────────────
class ProviderSelectRequest(BaseModel):
    provider: str


class TestSendRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)
    message: str = Field(default="OutreachCraft Studio test message", max_length=1000)


@app.get("/api/providers")
async def list_providers() -> Dict[str, Any]:
    return {"active": active_provider_name(), "providers": provider_catalog()}


@app.get("/api/providers/status")
async def provider_connection_status() -> Dict[str, Any]:
    provider = get_provider(worker=worker, session_dir=SESSION_DIR)
    status = await provider.get_status()
    return {
        "active": status.provider,
        "ok": status.ok,
        "state": status.state,
        "detail": status.detail,
        "extra": status.extra,
    }


@app.post("/api/providers/select")
async def select_provider(req: ProviderSelectRequest) -> Dict[str, Any]:
    name = req.provider.strip().lower()
    if name not in ("playwright", "waapi"):
        raise HTTPException(status_code=400, detail="Unsupported provider. Use 'playwright' or 'waapi'.")
    # SEND_PROVIDER lives in .env only — persist the choice there and reload it.
    set_env_value("SEND_PROVIDER", name)
    db.log_event("provider_changed", f"Send provider changed to '{name}' from the settings UI.")
    return {"active": active_provider_name(), "providers": provider_catalog()}


@app.post("/api/providers/test-send")
async def provider_test_send(req: TestSendRequest) -> Dict[str, Any]:
    phone = normalize_e164(req.phone)
    if len(phone) < 7:
        raise HTTPException(status_code=400, detail="Invalid phone number.")
    if db.is_suppressed(phone):
        raise HTTPException(
            status_code=409,
            detail="This number is on the suppression list (unsubscribed) and cannot be messaged.",
        )

    provider = get_provider(worker=worker, session_dir=SESSION_DIR)
    result = await provider.send_text(phone, req.message)
    db.log_send_audit(
        None,
        phone,
        provider.name,
        "sent" if result.ok else result.status,
        message_id=result.message_id,
        detail="test send",
    )
    return {
        "ok": result.ok,
        "provider": result.provider,
        "status": result.status,
        "message_id": result.message_id,
        "error": result.error,
    }


# ── Inbound WaAPI Webhook (delivery status + incoming replies) ───────────────
@app.post("/api/webhooks/waapi")
async def waapi_inbound_webhook(payload: Dict[str, Any]) -> Dict[str, Any]:
    result = await handle_waapi_webhook(db, payload)
    if result.get("status") == "rejected":
        raise HTTPException(status_code=400, detail=result.get("detail", "Webhook rejected"))
    return result


# ── Global Suppression List & Send Audit ─────────────────────────────────────
@app.get("/api/suppression")
async def list_suppression() -> Dict[str, Any]:
    return {"suppressions": db.list_suppressions()}


@app.delete("/api/suppression/{phone}")
async def delete_suppression(phone: str) -> Dict[str, Any]:
    removed = db.remove_suppression(phone)
    if removed:
        db.log_event("suppression_removed", f"+{phone} removed from the suppression list.")
    return {"removed": removed}


@app.get("/api/sends/audit")
async def send_audit(limit: int = 100) -> Dict[str, Any]:
    return {"audit": db.list_send_audit(limit=min(max(limit, 1), 500))}


# ── WhatsApp Story Studio ────────────────────────────────────────────────────
class StoryGenerateRequest(BaseModel):
    headline: str = "Boost Your Google Maps Ranking"
    subtitle: str = "Get more local calls, bookings & reviews in 30 days."
    cta: str = "DM 'INFO' Now"
    brand_name: str = "OutreachCraft Studio"
    badge_text: str = "LIMITED OFFER"
    theme: str = "indigo_emerald"
    lang: str = "en"
    use_ollama: bool = True


class StoryUploadRequest(BaseModel):
    filename: str
    caption: str = ""
    headless: bool = False


@app.post("/api/story/generate")
async def api_story_generate(req: StoryGenerateRequest) -> Dict[str, Any]:
    from app.story import generate_story_caption, generate_story_image

    cfg = db.get_settings()
    img_path = generate_story_image(
        headline=req.headline,
        subtitle=req.subtitle,
        cta=req.cta,
        brand_name=req.brand_name,
        badge_text=req.badge_text,
        theme=req.theme,
    )
    cap = await generate_story_caption(
        headline=req.headline,
        subtitle=req.subtitle,
        cta=req.cta,
        lang=req.lang,
        use_ollama=req.use_ollama,
        ollama_url=cfg.ollama_url,
        model=cfg.ollama_model,
    )
    return {
        "filename": img_path.name,
        "image_url": f"/api/story/image/{img_path.name}",
        "caption": cap["caption"],
        "caption_source": cap["source"],
    }


@app.get("/api/story/image/{filename}")
async def api_story_image(filename: str) -> FileResponse:
    from app.story import STORIES_DIR

    safe_name = Path(filename).name
    target = STORIES_DIR / safe_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Story image not found")
    return FileResponse(str(target), media_type="image/png", filename=safe_name)


@app.post("/api/story/upload")
async def api_story_upload(req: StoryUploadRequest) -> Dict[str, Any]:
    from app.story import STORIES_DIR, upload_whatsapp_status

    safe_name = Path(req.filename).name
    target = STORIES_DIR / safe_name
    result = await upload_whatsapp_status(
        image_path=target,
        caption=req.caption,
        session_dir=SESSION_DIR,
        headless=req.headless,
    )
    if result.get("status") == "uploaded":
        db.log_event("story_uploaded", f"Uploaded WhatsApp Status: {safe_name}")
    return result


# ── System Diagnostics & Hot SQLite Backup ───────────────────────────────────
@app.get("/api/system/status")
async def api_system_status() -> Dict[str, Any]:
    import sys

    cfg = db.get_settings()
    ollama_ok = await check_ollama_health(cfg.ollama_url)
    return {
        "status": "ok",
        "version": "3.0.0",
        "python": sys.version.split()[0],
        "db_connected": db.ping(),
        "db_stats": db.get_db_stats(),
        "ollama_online": ollama_ok,
        "worker_state": worker.state,
    }


@app.post("/api/system/backup")
async def api_system_backup() -> Dict[str, Any]:
    backup_path = db.backup_database()
    logger.info("Created SQLite backup at %s", backup_path)
    return {
        "status": "ok",
        "backup_file": backup_path.name,
        "size_bytes": backup_path.stat().st_size,
    }

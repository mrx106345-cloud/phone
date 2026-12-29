#!/usr/bin/env python3
"""
AI Phone Agent - Main Application (Production Hardened)
Handles incoming/outgoing calls, SMS, and web dashboard.
"""
import os
import re
import csv
import io
import json
import asyncio
import hashlib
import hmac
import base64
import html as html_module
import logging
import time
from datetime import datetime
from contextlib import asynccontextmanager
from urllib.parse import urlencode

from fastapi import FastAPI, Request, Response, UploadFile, File, Form, WebSocket, WebSocketDisconnect, Depends, HTTPException
from fastapi.responses import PlainTextResponse, HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn
from dotenv import load_dotenv

import paths as _paths_mod
_paths_mod.data_root()  # ensure %LOCALAPPDATA%\PhoneBot exists when frozen


def customer_env_path() -> str:
    return _paths_mod.customer_env_file()


def is_first_run() -> bool:
    """Frozen first run: wizard not finished yet (customer .env missing or only
    partially written — e.g. SERVER_URL persisted by the tunnel before setup)."""
    return _paths_mod.is_frozen() and not _paths_mod.setup_completed()


if _paths_mod.is_frozen():
    # Never walk parent dirs when frozen (avoids a stray .env above the install).
    for _p in (
        os.path.join(_paths_mod.install_root(), ".env"),
        customer_env_path(),
    ):
        if os.path.exists(_p):
            load_dotenv(_p, override=True)
else:
    # Dev: project .env first; process env wins (load_dotenv default override=False).
    load_dotenv()
    _install_env = os.path.join(_paths_mod.install_root(), ".env")
    if os.path.exists(_install_env) and os.path.abspath(_install_env) != os.path.abspath(customer_env_path()):
        load_dotenv(_install_env)

# ── Logging ──────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("phone_agent")
# Silence noisy libs in prod
logging.getLogger("httpx").setLevel(logging.WARNING)

# ── Optional rate limiting (slowapi) ─────────────────────────
try:
    from slowapi import Limiter
    from slowapi.util import get_remote_address
    from slowapi.errors import RateLimitExceeded
    from slowapi.middleware import SlowAPIMiddleware
    limiter = Limiter(key_func=get_remote_address, default_limits=["100/minute"])
    HAS_SLOWAPI = True
except ImportError:
    limiter = None
    HAS_SLOWAPI = False
    logger.warning("slowapi not installed - rate limiting disabled")

import models
from models import (
    init_db, get_or_create_call, get_call, update_call, append_transcript,
    get_active_calls, get_call_history, get_call_stats,
    create_job, get_job, get_jobs, get_pending_jobs, update_job, delete_job,
    get_job_stats, create_jobs_bulk, create_contacts_bulk, get_contacts,
    get_job_by_call_sid, get_kill_switches as db_get_kill_switches, set_kill_switch as db_set_kill_switch,
    get_customer_by_phone, get_customer, list_customers, create_customer, update_customer,
)
from services.twilio_service import (
    create_greeting_twiml, create_response_twiml, create_play_twiml, create_hangup_twiml,
    create_escalation_twiml, make_outbound_call, send_sms,
)
from services.ai_service import generate_greeting, generate_response, should_escalate, generate_outbound_greeting, chat, get_customer_prompt
from engine import process_queue, kill_switches as engine_kill_switches

TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
API_KEY = os.getenv("API_KEY", "")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
PHONE_REGEX = re.compile(r"^\+?[1-9]\d{6,14}$")

# ── Production guards ────────────────────────────────────────
# Scaled for 10M: CSV up to 500MB, 10M rows, streaming + chunked insert avoids OOM (env overrideable)
MAX_CSV_SIZE = int(os.getenv("MAX_CSV_SIZE", str(500 * 1024 * 1024)))  # 500 MB default for 10M (~25 bytes/row)
MAX_CSV_ROWS = int(os.getenv("MAX_CSV_ROWS", "10000000"))
MAX_JOBS_BULK = int(os.getenv("MAX_JOBS_BULK", "10000000"))
TWILIO_VERIFY = os.getenv("TWILIO_VERIFY", "true" if ENVIRONMENT == "production" else "false").lower() == "true"
# 1M + many inbound concurrent tuning
OUTBOUND_CPS = float(os.getenv("OUTBOUND_CPS", "1"))

_dashboard_html = None


def validate_required_env():
    """Validate critical env vars on startup; warn or fail in production."""
    errors = []
    warnings = []
    if not os.getenv("TWILIO_ACCOUNT_SID"):
        msg = "TWILIO_ACCOUNT_SID not set"
        (errors if ENVIRONMENT == "production" else warnings).append(msg)
    if not os.getenv("TWILIO_AUTH_TOKEN"):
        msg = "TWILIO_AUTH_TOKEN not set"
        (errors if ENVIRONMENT == "production" else warnings).append(msg)
    if not os.getenv("TWILIO_PHONE_NUMBER"):
        msg = "TWILIO_PHONE_NUMBER not set"
        (errors if ENVIRONMENT == "production" else warnings).append(msg)
    if ENVIRONMENT == "production" and not API_KEY:
        errors.append("API_KEY must be set in production (ENVIRONMENT=production)")
    server_url = os.getenv("SERVER_URL", "")
    if ENVIRONMENT == "production" and server_url and not server_url.startswith("https://"):
        warnings.append("SERVER_URL should be https:// in production")
    if not os.getenv("OLLAMA_BASE_URL"):
        warnings.append("OLLAMA_BASE_URL not set, using default")
    # Detect Twilio test creds (will give 20008 on real +16284444168)
    tw_sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    if tw_sid.startswith("ACdf63788") or "test" in tw_sid.lower():
        warnings.append("TWILIO test creds detected (ACdf63788...) - live calls to +16284444168 will fail 20008, use LIVE creds from Twilio Console")
    if os.getenv("SERVER_URL", "") and "subuncinal-nonexpansively-rosaline" in os.getenv("SERVER_URL", ""):
        warnings.append("SERVER_URL still points to expired ngrok (404) - run ngrok http 8000 and update .env:11 and Twilio webhook")
    for w in warnings:
        logger.warning(f"Env warning: {w}")
    if errors:
        for e in errors:
            logger.error(f"Env error: {e}")
        raise RuntimeError("Missing required environment variables: " + "; ".join(errors))


def validate_phone(phone: str) -> bool:
    return bool(PHONE_REGEX.match(phone.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")))


def verify_twilio_signature(request_url: str, params: dict, signature: str) -> bool:
    if not TWILIO_AUTH_TOKEN:
        return True
    data = request_url + "".join(f"{k}{v}" for k, v in sorted(params.items()))
    mac = hmac.new(TWILIO_AUTH_TOKEN.encode(), data.encode(), hashlib.sha1).digest()
    expected = base64.b64encode(mac).decode()
    return hmac.compare_digest(expected, signature)


async def verify_twilio_request(request: Request):
    """Dependency to verify Twilio signature on webhook endpoints."""
    if not TWILIO_VERIFY or not TWILIO_AUTH_TOKEN:
        return
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        logger.warning(f"Missing Twilio signature for {request.url.path}")
        raise HTTPException(status_code=403, detail="Missing Twilio signature")
    # Reconstruct full URL as Twilio sees it (SERVER_URL + path)
    server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
    # Prefer SERVER_URL for signature; fallback to request.url
    request_url = f"{server_url}{request.url.path}"
    form = await request.form()
    params = dict(form)
    # Need to re-consume form: FastAPI caches it, so we store for later use
    # But after reading once, subsequent await request.form() returns same cached data
    if not verify_twilio_signature(request_url, params, signature):
        # Also try with request.url as seen by server (for ngrok/local dev)
        alt_url = str(request.url)
        if not verify_twilio_signature(alt_url, params, signature):
            logger.warning(f"Invalid Twilio signature for {request_url}")
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")


async def _require_auth_core(request: Request):
    # Accept X-API-Key (API clients) OR session cookie (dashboard/pywebview)
    key = request.headers.get("X-API-Key", "")
    if key and API_KEY and hmac.compare_digest(key, API_KEY):
        return
    import auth as _auth
    cookie = request.cookies.get(_auth.COOKIE, "")
    if _auth.valid_session(cookie):
        return
    # Dev with no API key configured: allow localhost browser
    if not API_KEY and ENVIRONMENT != "production":
        host = request.client.host if request.client else ""
        if host in ("127.0.0.1", "::1"):
            return
    if not API_KEY:
        if ENVIRONMENT == "production":
            raise HTTPException(status_code=401, detail="API key not configured")
        return
    raise HTTPException(status_code=401, detail="Invalid API key")


async def require_auth_only(request: Request):
    """Auth WITHOUT the licence gate; used only to diagnose licence state."""
    return await _require_auth_core(request)


async def require_api_key(request: Request):
    # License gate RESTORED: Ed25519 machine-bound key from pryonx. ONE key per machine id.
    # If machine id changes -> 'wrong-machine' -> 403. No PHONEBOT_DEV_LICENSE / prod bypass.
    # Twilio webhooks don't use this dep. Auth = license + (X-API-Key OR session cookie).
    try:
        import license as _lic
        _lv = _lic.verify()
        if not _lv["ok"]:
            raise HTTPException(status_code=403, detail=f"License {_lv['reason']}")
    except HTTPException:
        raise
    except Exception:
        if os.getenv("ENVIRONMENT", "").lower() == "production":
            raise HTTPException(status_code=403, detail="License invalid")
    return await _require_auth_core(request)


def esc(text):
    """Escape HTML to prevent XSS."""
    return html_module.escape(str(text))


def safe_api_key():
    """Safely encode API_KEY for JavaScript via json.dumps (prevents XSS/breakout)."""
    if not API_KEY:
        return ""
    # Use json.dumps to properly escape all JS string characters
    return json.dumps(API_KEY)[1:-1]


active_websockets = []
kill_switches = {"main": False, "inbound": False, "outbound": False}


def load_kill_switches():
    try:
        persisted = db_get_kill_switches()
        for k in kill_switches:
            if k in persisted:
                kill_switches[k] = persisted[k]
                engine_kill_switches[k] = persisted[k]
        logger.info(f"Kill switches loaded: {kill_switches}")
    except Exception as e:
        logger.warning(f"Failed to load kill switches: {e}")


def persist_kill_switch(name, enabled):
    try:
        db_set_kill_switch(name, enabled)
    except Exception as e:
        logger.error(f"Failed to persist kill switch {name}: {e}")


# Instant kill switch check for multi-worker: check memory + DB (poll cache 1s)
_kill_cache = {"ts": 0, "data": {}}
def is_kill_active(name: str) -> bool:
    # Fast path: memory check first (same worker instant)
    if kill_switches.get(name):
        return True
    # Poll DB every 1s for cross-worker sync (low latency, not every request)
    now = time.time()
    if now - _kill_cache["ts"] > 1.0:
        try:
            _kill_cache["data"] = db_get_kill_switches()
            _kill_cache["ts"] = now
        except Exception:
            return kill_switches.get(name, False)
    return _kill_cache["data"].get(name, False) or kill_switches.get(name, False)


def resolve_customer_by_to(to_number):
    """Lookup customer by dialed Twilio number (To). Returns customer dict or None."""
    if not to_number:
        return None
    try:
        return get_customer_by_phone(to_number)
    except Exception:
        return None


def resolve_customer_for_job(job):
    if not job or not job.get("customer_id"):
        return None
    try:
        return get_customer(job["customer_id"])
    except Exception:
        return None


DISPOSITIONS = {"resolved", "callback_requested", "inquiry", "complaint", "hangup", "failed"}


def infer_disposition(transcript, escalated=False, status="completed"):
    """Auto-disposition: rule-based from transcript + escalated flag."""
    if status == "failed":
        return "failed"
    if escalated:
        return "callback_requested"
    text = " ".join(m.get("content", "").lower() for m in transcript[-4:] if m.get("role") == "user")
    if any(w in text for w in ["goodbye", "bye", "thanks", "thank you"]):
        return "resolved" if len(transcript) > 2 else "hangup"
    if any(w in text for w in ["complaint", "angry", "refund", "cancel"]):
        return "complaint"
    if transcript:
        return "inquiry"
    return "hangup"


def reload_env_globals():
    """Refresh module-level env-derived state after /setup writes customer .env."""
    global TWILIO_AUTH_TOKEN, API_KEY, ENVIRONMENT, TWILIO_VERIFY
    TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
    API_KEY = os.getenv("API_KEY", "")
    ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
    TWILIO_VERIFY = os.getenv(
        "TWILIO_VERIFY", "true" if ENVIRONMENT == "production" else "false"
    ).lower() == "true"


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _dashboard_html
    if is_first_run():
        logger.warning("First run: setup wizard pending; deferring license/env hard checks")
    else:
        validate_required_env()
        # License check RESTORED: Ed25519 machine-bound licence (no bypass in production).
        # Do NOT exit here: every protected route is 403-gated and "/" shows a blocking
        # "License Required" screen with the Machine ID, so the customer can still
        # read the id and request a valid key (recovery path).
        try:
            import license as _lic
            _lv = _lic.verify()
            if not _lv["ok"]:
                logger.error(f"LICENSE INVALID: {_lv['reason']} - protected features are disabled")
            elif _lv["reason"] == "grace":
                logger.warning("LICENSE IN GRACE PERIOD - renew soon")
        except Exception as e:
            logger.warning(f"License check skipped: {e}")
    # Auto-start tunnel + sync webhooks (bundled cloudflared/ngrok)
    try:
        import services.tunnel as _tun
        if _tun.start(cloud_port=int(os.getenv("PORT", "8000"))):
            logger.info("Tunnel starting (cloudflared/ngrok)...")
    except Exception as e:
        logger.warning(f"Tunnel start failed: {e}")
    # Auto-start bundled Ollama if nothing is serving (customer machines).
    try:
        import services.ollama_service as _oll
        if _oll.start():
            logger.info("Ollama serving")
    except Exception as e:
        logger.warning(f"Ollama auto-start skipped: {e}")
    init_db()
    load_kill_switches()
    
    # Initialize TTS pool for natural voice
    try:
        from services.tts_pool import get_tts_pool
        await get_tts_pool()
        # Warm up TTS pool
        from services.tts_pool import tts_pool
        if tts_pool:
            await tts_pool.warmup()
        logger.info("TTS pool initialized and warmed up")
    except Exception as e:
        logger.warning(f"Failed to initialize TTS pool: {e}")
    
    # Initialize STT pool for local speech-to-text
    try:
        from services.stt_service import get_stt_pool
        await get_stt_pool()
        logger.info("STT pool initialized (Whisper)")
    except Exception as e:
        logger.warning(f"Failed to initialize STT pool: {e}")
    
    # Background pre-synthesis of FAQ instant answers (Amy voice, <400ms tier).
    # Non-blocking: boot continues, LLM path covers callers until audio is ready.
    try:
        async def _presynth_faq():
            try:
                from services.faq_cache import presynthesize_faq_audio
                from services.tts_pool import get_tts_pool
                pool = await get_tts_pool()
                n = await presynthesize_faq_audio(pool.synthesize)
                logger.info(f"FAQ instant-audio ready: {n} entries")
            except Exception as e:
                logger.warning(f"FAQ presynthesis failed (LLM path still works): {e}")
        asyncio.create_task(_presynth_faq())
    except Exception:
        pass
    # Pre-warm greeting cache for <50ms first inbound (sub-1s guarantee)
    try:
        from services.ai_service import warm_greeting_cache
        warm_greeting_cache()
    except Exception:
        pass
    import paths
    with open(paths.dashboard_html(), "r", encoding="utf-8") as f:
        _dashboard_html = f.read().replace("{{API_KEY}}", safe_api_key())
    task = asyncio.create_task(process_queue())
    # Background AI warm-up (don't block startup)
    try:
        async def _warm_ai():
            try:
                from services.ai_service import warm_ollama_model
                await warm_ollama_model()
            except Exception:
                pass
            try:
                from services.ai_service import generate_greeting
                await asyncio.wait_for(generate_greeting(os.getenv("BUSINESS_NAME", "our business")), timeout=3.0)
            except Exception:
                pass
        asyncio.create_task(_warm_ai())
    except Exception:
        pass
    logger.info("AI Phone Agent started")
    logger.info(f"Dashboard: http://localhost:{os.getenv('PORT','8000')}")
    logger.info(f"Environment: {ENVIRONMENT} | TWILIO_VERIFY={TWILIO_VERIFY} | RateLimit={HAS_SLOWAPI}")
    yield
    task.cancel()
    try:
        import services.tunnel as _tun2
        _tun2.stop()
    except Exception:
        pass
    try:
        await task
    except asyncio.CancelledError:
        pass
    logger.info("Shutdown complete")


app = FastAPI(title="AI Phone Agent", description="AI-powered calling and SMS agent", lifespan=lifespan)


@app.post("/api/login")
async def api_login(request: Request):
    """Exchange API key for a session cookie (dashboard + pywebview)."""
    data = await request.json()
    provided = (data.get("api_key") or "").strip()
    if not API_KEY or not hmac.compare_digest(provided, API_KEY):
        return JSONResponse({"error": "Invalid key"}, status_code=401)
    import auth as _auth
    token = _auth.new_session()
    resp = JSONResponse({"status": "ok"})
    resp.set_cookie(**_auth.session_cookie(token))
    return resp


@app.post("/api/logout")
async def api_logout(request: Request):
    import auth as _auth
    tok = request.cookies.get(_auth.COOKIE, "")
    if tok:
        _auth.revoke(tok)
    resp = JSONResponse({"status": "ok"})
    resp.delete_cookie(_auth.COOKIE, path="/")
    return resp

# ── First-run wizard must be public (no license/session yet) ─
# Registered before auth-related mounts so it always answers.

# Serve pre-synthesized FAQ audio (instant tier <400ms) for Twilio <Play>
import paths as _paths
app.mount("/audio", StaticFiles(directory=_paths.audio_dir()), name="audio")

# ── CORS ─────────────────────────────────────────────────────
cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    logger.info(f"CORS enabled for: {cors_origins}")
else:
    # In dev allow all for dashboard; in prod log warning if not set
    if ENVIRONMENT == "production":
        logger.warning("CORS_ORIGINS not set in production - tight CORS recommended")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if ENVIRONMENT != "production" else [],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

# ── Rate limiting ────────────────────────────────────────────
if HAS_SLOWAPI and limiter:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, lambda r, e: JSONResponse({"error": "Rate limit exceeded"}, status_code=429))
    app.add_middleware(SlowAPIMiddleware)


_ws_lock = asyncio.Lock()
MAX_WS_CONNECTIONS = 100

@app.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket):
    token = websocket.query_params.get("token", "")
    # Use constant-time compare with proper lengths
    if API_KEY:
        if not token or not hmac.compare_digest(token, API_KEY):
            await websocket.close(code=4001, reason="Unauthorized")
            return
    # Limit concurrent websockets
    if len(active_websockets) >= MAX_WS_CONNECTIONS:
        await websocket.close(code=1013, reason="Too many connections")
        return
    await websocket.accept()
    async with _ws_lock:
        active_websockets.append(websocket)
    try:
        while True:
            # Add timeout for idle connections (60s pong)
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=60.0)
            except asyncio.TimeoutError:
                # Send ping to keep alive
                try:
                    await websocket.ping()
                    continue
                except Exception:
                    break
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception:
        pass
    finally:
        async with _ws_lock:
            if websocket in active_websockets:
                active_websockets.remove(websocket)


async def broadcast_update(data):
    # Non-blocking broadcast with timeout to avoid delaying TwiML
    async with _ws_lock:
        websockets = active_websockets[:]
    for ws in websockets:
        try:
            await asyncio.wait_for(ws.send_json(data), timeout=1.0)
        except Exception:
            async with _ws_lock:
                if ws in active_websockets:
                    active_websockets.remove(ws)


def broadcast_update_bg(data):
    # Fire-and-forget background broadcast (doesn't block Twilio response)
    try:
        asyncio.create_task(broadcast_update(data))
    except Exception:
        pass


@app.get("/api/dashboard", dependencies=[Depends(require_api_key)])
async def get_dashboard(request: Request):
    # Licence + auth enforced by require_api_key on the route decorator.
    if HAS_SLOWAPI and limiter:
        # manual check if limiter exists; decorated alternative would be @limiter.limit("30/minute")
        pass
    call_stats = get_call_stats()
    job_stats = get_job_stats()
    active = get_active_calls()
    recent_inbound = get_call_history(limit=10, direction="inbound")
    recent_outbound = get_call_history(limit=10, direction="outbound")
    recent_all = get_call_history(limit=10)
    return {
        "call_stats": call_stats,
        "job_stats": job_stats,
        "active_calls": active,
        "recent_calls": recent_all,
        "recent_inbound": recent_inbound,
        "recent_outbound": recent_outbound,
    }


@app.post("/voice")
async def handle_incoming_call(request: Request):
    try:
        if not _license_ai_receptionist():
            return PlainTextResponse("<Response><Say>AI receptionist is not licensed.</Say></Response>", media_type="application/xml")
        # Twilio verify (if enabled) - must have signature, no bypass
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                logger.warning(f"Missing Twilio sig for /voice from {request.client.host if request.client else 'unknown'}")
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                logger.warning(f"Invalid Twilio sig for /voice from {request.client.host if request.client else 'unknown'}")
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        if is_kill_active("main") or is_kill_active("inbound"):
            return PlainTextResponse(
                content=create_hangup_twiml("We are currently unavailable. Please try again later."),
                media_type="text/xml",
            )

        form_data = await request.form()
        call_sid = form_data.get("CallSid", "")
        from_number = form_data.get("From", "")
        to_number = form_data.get("To", "")

        if not call_sid or not from_number:
            logger.warning(f"Invalid incoming call payload: sid={call_sid} from={from_number}")
            return PlainTextResponse(content=create_hangup_twiml("Invalid request."), media_type="text/xml")

        # Resolve customer by dialed number (multi-tenant routing)
        customer = resolve_customer_by_to(to_number)
        customer_id = customer["id"] if customer else None
        # Non-blocking DB for multi-concurrent inbound (10k): don't block TwiML path on sync SQLite
        try:
            await asyncio.to_thread(get_or_create_call, call_sid, from_number, direction="inbound", customer_id=customer_id)
        except Exception as e:
            logger.warning(f"get_or_create_call failed for {call_sid}: {e}")
        logger.info(f"Incoming call: {from_number} -> {to_number} sid={call_sid} customer={customer_id}")

        # Optional full-duplex Media Streams (barge-in). Default remains <Gather>.
        if os.getenv("USE_MEDIA_STREAMS", "false").lower() in ("1", "true", "yes") and _license_feature("streaming"):
            try:
                from services.twilio_service import create_media_stream_twiml
                return PlainTextResponse(content=create_media_stream_twiml(call_sid), media_type="text/xml")
            except Exception as e:
                logger.warning(f"Media Streams TwiML failed, falling back to Gather: {e}")

        business_name = (customer.get("business_name") if customer else None) or os.getenv("BUSINESS_NAME", "our business")
        # Sub-1s min / 1.5s max: cached greeting ~0.05s (0 latency), cold 1.0s + 1.5s outer guard
        try:
            greeting = await asyncio.wait_for(generate_greeting(business_name, customer=customer), timeout=1.5)
        except asyncio.TimeoutError:
            greeting = f"Hello! Thank you for calling {business_name}. I'm your AI assistant, how can I help you today?"
            logger.warning("Greeting outer timeout fallback")
        # Async transcript append + broadcast don't block TwiML response for low latency
        try:
            await asyncio.to_thread(append_transcript, call_sid, "assistant", greeting)
        except Exception:
            pass
        broadcast_update_bg({"type": "call_started", "phone": from_number, "direction": "inbound"})

        return PlainTextResponse(
            content=create_greeting_twiml(greeting),
            media_type="text/xml",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error handling call: {e}", exc_info=True)
        return PlainTextResponse(
            content=create_hangup_twiml("Thank you for calling. Please try again later."),
            media_type="text/xml",
        )


@app.post("/process-speech")
async def process_customer_speech(request: Request):
    try:
        if not _license_ai_receptionist():
            return PlainTextResponse("<Response><Say>AI receptionist is not licensed.</Say></Response>", media_type="application/xml")
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        if is_kill_active("main") or is_kill_active("inbound"):
            return PlainTextResponse(
                content=create_hangup_twiml("Call terminated by administrator. Goodbye."),
                media_type="text/xml",
            )

        form_data = await request.form()
        call_sid = form_data.get("CallSid", "")
        speech_result = form_data.get("SpeechResult", "")
        
        # If no SpeechResult text, try local STT from audio data (if provided) - runs in thread, non-blocking
        if not speech_result and request.headers.get("Content-Type", "").startswith("audio/"):
            try:
                from services.stt_service import get_stt_pool
                stt = await get_stt_pool()
                body = await request.body()
                speech_result = await stt.transcribe(body)
                if speech_result:
                    logger.info(f"Local STT transcribed: {speech_result}")
            except Exception as e:
                logger.warning(f"Local STT fallback failed: {e}")
        
        if not speech_result:
            speech_result = ""

        # Non-blocking DB lookup for multi-concurrent burst (avoid blocking event loop on SQLite)
        try:
            call = await asyncio.to_thread(get_call, call_sid)
        except Exception:
            call = get_call(call_sid)
        if not call:
            return PlainTextResponse(
                content=create_hangup_twiml("I'm sorry, I'm having trouble. Please call back."),
                media_type="text/xml",
            )
        try:
            await asyncio.to_thread(append_transcript, call_sid, "user", speech_result)
        except Exception:
            pass
        logger.info(f"Customer {call_sid}: {speech_result}")

        try:
            transcript = json.loads(call["transcript"] or "[]")
        except Exception:
            transcript = []
        transcript.append({"role": "user", "content": speech_result})

        broadcast_update_bg({
            "type": "transcript_update",
            "call_sid": call_sid,
            "speaker": "Customer",
            "text": speech_result,
            "phone": call["phone"],
            "direction": call["direction"],
        })

        turn_count = len(transcript) // 2
        escalate, reason = should_escalate(transcript, turn_count)

        if escalate:
            update_call(call_sid, escalated=1, escalation_reason=reason, disposition="callback_requested")
            escalation_number = (os.getenv("ESCALATION_NUMBER", "") or "").strip()
            logger.info(f"Escalating call {call_sid}: {reason}")
            await broadcast_update({"type": "call_escalated", "call_sid": call_sid, "reason": reason, "disposition": "callback_requested"})
            if not escalation_number or escalation_number == "+1234567890":
                logger.warning(f"No valid ESCALATION_NUMBER for {call_sid}; offering callback instead of transfer")
                try:
                    await asyncio.to_thread(append_transcript, call_sid, "assistant", "I'll have a team member call you back shortly.")
                except Exception:
                    pass
                return PlainTextResponse(
                    content=create_hangup_twiml("I understand. I'll have a team member call you back shortly. Thank you, goodbye."),
                    media_type="text/xml",
                )
            return PlainTextResponse(
                content=create_escalation_twiml(
                    "I understand. Let me connect you with a team member who can help.",
                    escalation_number,
                ),
                media_type="text/xml",
            )

        # Resolve customer for per-tenant FAQ/LLM
        customer = None
        try:
            cid = call.get("customer_id")
            if cid:
                customer = get_customer(cid)
        except Exception:
            pass
        # Instant tier (<400ms): FAQ cache + pre-synthesized Amy audio skips the ~4s LLM call
        from services.faq_cache import instant_answer
        turn_t0 = time.time()
        faq_answer, faq_audio = instant_answer(speech_result, customer=customer)
        tier = "faq"
        llm_ms = (time.time() - turn_t0) * 1000
        if faq_answer is not None:
            ai_response = faq_answer
            logger.info(f"FAQ instant hit for {call_sid} in {llm_ms:.0f}ms")
        else:
            # Generative tier: full LLM call (~4s warm)
            llm_t0 = time.time()
            try:
                ai_response = await asyncio.wait_for(generate_response(transcript, customer=customer), timeout=12.0)
                tier = "llm"
            except asyncio.TimeoutError:
                ai_response = "I'm sorry, could you please repeat that?"
                tier = "fallback"
                logger.warning(f"AI timeout for {call_sid}, fallback")
            llm_ms = (time.time() - llm_t0) * 1000
        lat = {"tier": tier, "llm_ms": round(llm_ms, 1), "turn_ms": round((time.time() - turn_t0) * 1000, 1)}
        logger.info(f"Turn {call_sid}: tier={tier} llm={llm_ms:.0f}ms turn={lat['turn_ms']:.0f}ms")
        try:
            await asyncio.to_thread(append_transcript, call_sid, "assistant", ai_response, {"lat": lat})
        except Exception:
            pass
        logger.info(f"AI {call_sid}: {ai_response}")

        broadcast_update_bg({
            "type": "transcript_update",
            "call_sid": call_sid,
            "speaker": "AI",
            "text": ai_response,
            "phone": call["phone"],
            "direction": call["direction"],
        })

        # Use word boundaries to avoid false positives like "thanks" in "thanksgiving"
        lower_speech = f" {speech_result.lower()} "
        goodbye_phrases = [" goodbye ", " bye ", " thank you ", " thanks ", " see you ", " take care ", " no thank ", " not interested ", " stop calling "]
        if any(phrase in lower_speech for phrase in goodbye_phrases):
            try:
                transcript.append({"role": "assistant", "content": ai_response})
                disp = infer_disposition(transcript, escalated=False, status="completed")
            except Exception:
                disp = "resolved"
            update_call(call_sid, status="completed", ended_at=datetime.now().isoformat(), disposition=disp)
            broadcast_update_bg({"type": "call_ended", "call_sid": call_sid, "disposition": disp})
            return PlainTextResponse(
                content=create_hangup_twiml(ai_response),
                media_type="text/xml",
            )

        broadcast_update_bg({"type": "call_update", "call_sid": call_sid})
        if faq_audio:
            twiml = create_play_twiml(faq_audio)
        else:
            twiml = create_response_twiml(ai_response)
        return PlainTextResponse(
            content=twiml,
            media_type="text/xml",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing speech: {e}", exc_info=True)
        return PlainTextResponse(
            content=create_response_twiml("I'm sorry, could you please repeat that?"),
            media_type="text/xml",
        )


@app.post("/transcribe-audio")
async def transcribe_audio(request: Request):
    """Local STT endpoint using faster-whisper. Accepts raw 16-bit PCM audio (16kHz mono)
    and returns transcribed text. Zero API costs.
    """
    try:
        body = await request.body()
        if not body:
            raise HTTPException(status_code=400, detail="Empty audio payload")
        
        from services.stt_service import get_stt_pool
        stt = await get_stt_pool()
        
        text = await stt.transcribe(body)
        if not text:
            return {"text": "", "language": None, "confidence": 0.0}
        
        return {"text": text, "language": None, "confidence": 0.9}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Transcription error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Transcription failed")


@app.post("/call-status")
async def handle_call_status(request: Request):
    try:
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        form_data = await request.form()
        call_sid = form_data.get("CallSid", "")
        status = form_data.get("CallStatus", "")
        try:
            duration = int(form_data.get("CallDuration", "0") or "0")
        except (ValueError, TypeError):
            duration = 0

        status_map = {
            "completed": "completed",
            "busy": "failed",
            "no-answer": "failed",
            "canceled": "failed",
            "failed": "failed",
        }
        mapped_status = status_map.get(status, status)

        if mapped_status in ("completed", "failed"):
            # auto-disposition from transcript if not already set
            disp = None
            try:
                call = get_call(call_sid)
                if call and not call.get("disposition"):
                    transcript = json.loads(call.get("transcript") or "[]")
                    disp = infer_disposition(transcript, escalated=bool(call.get("escalated")), status=mapped_status)
            except Exception:
                pass
            kwargs = {"status": mapped_status, "duration_seconds": duration, "ended_at": datetime.now().isoformat()}
            if disp:
                kwargs["disposition"] = disp
            update_call(call_sid, **kwargs)
            await broadcast_update({"type": "call_ended", "call_sid": call_sid, "status": mapped_status, "disposition": disp})

        return JSONResponse({"status": "ok"})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error handling call status: {e}", exc_info=True)
        return JSONResponse({"status": "error"}, status_code=500)


@app.post("/voice-outbound")
async def handle_outbound_call_answered(request: Request):
    try:
        if not _license_outbound_allowed():
            return PlainTextResponse("<Response><Reject/></Response>", media_type="application/xml")
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        if is_kill_active("main") or is_kill_active("outbound"):
            return PlainTextResponse(
                content=create_hangup_twiml("Call terminated by administrator."),
                media_type="text/xml",
            )

        form_data = await request.form()
        call_sid = form_data.get("CallSid", "")
        to_number = form_data.get("To", "")

        job = get_job_by_call_sid(call_sid)
        customer = resolve_customer_for_job(job) if job else None

        purpose = job["purpose"] if job else "outreach"
        context = job["message"] if job else ""
        try:
            greeting = await asyncio.wait_for(generate_outbound_greeting(purpose, context, customer=customer), timeout=3.0)
        except (asyncio.TimeoutError, Exception):
            greeting = f"Hello! Thank you for calling. This is an AI assistant. How can I help you today?"

        transcript = [{"role": "assistant", "content": greeting}]
        if job:
            update_job(job["id"], ai_transcript=json.dumps(transcript))

        return PlainTextResponse(
            content=create_response_twiml(greeting, action="/process-outbound-speech"),
            media_type="text/xml",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error handling outbound call: {e}", exc_info=True)
        return PlainTextResponse(
            content=create_hangup_twiml("Thank you for your time. Goodbye."),
            media_type="text/xml",
        )


@app.post("/process-outbound-speech")
async def process_outbound_speech(request: Request):
    try:
        if not _license_outbound_allowed():
            return PlainTextResponse("<Response><Reject/></Response>", media_type="application/xml")
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        if is_kill_active("main") or is_kill_active("outbound"):
            return PlainTextResponse(
                content=create_hangup_twiml("Call terminated by administrator. Goodbye."),
                media_type="text/xml",
            )

        form_data = await request.form()
        call_sid = form_data.get("CallSid", "")
        speech_result = form_data.get("SpeechResult", "")

        job = get_job_by_call_sid(call_sid)
        transcript = []
        if job and job.get("ai_transcript"):
            transcript = json.loads(job["ai_transcript"])

        transcript.append({"role": "user", "content": speech_result})

        await broadcast_update({
            "type": "transcript_update",
            "call_sid": call_sid,
            "speaker": "Customer",
            "text": speech_result,
            "phone": job["phone"] if job else "",
            "direction": "outbound",
        })

        customer = resolve_customer_for_job(job)
        system_prompt = customer.get("business_name") + " assistant" if customer else "helpful phone assistant making an outbound call"
        messages = [
            {"role": "system", "content": get_customer_prompt(customer) if customer else "You are a helpful phone assistant making an outbound call. Be concise and professional."},
            *transcript,
        ]
        # Instant tier (<400ms): FAQ cache first, LLM only for novel questions
        from services.faq_cache import instant_answer as outbound_instant_answer
        turn_t0 = time.time()
        faq_answer, faq_audio = outbound_instant_answer(speech_result, customer=customer)
        tier = "faq"
        llm_ms = (time.time() - turn_t0) * 1000
        if faq_answer is not None:
            ai_response = faq_answer
            logger.info(f"FAQ instant hit (outbound) for {call_sid} in {llm_ms:.0f}ms")
        else:
            llm_t0 = time.time()
            try:
                ai_response = await asyncio.wait_for(chat(messages), timeout=15.0)
                tier = "llm"
            except asyncio.TimeoutError:
                ai_response = "Thank you for your time. Could you please repeat that?"
                tier = "fallback"
                logger.warning(f"Outbound AI timeout for {call_sid}")
            llm_ms = (time.time() - llm_t0) * 1000
        lat = {"tier": tier, "llm_ms": round(llm_ms, 1), "turn_ms": round((time.time() - turn_t0) * 1000, 1)}
        logger.info(f"Turn {call_sid} (outbound): tier={tier} llm={llm_ms:.0f}ms turn={lat['turn_ms']:.0f}ms")

        transcript.append({"role": "assistant", "content": ai_response, "lat": lat})
        if job:
            update_job(job["id"], ai_transcript=json.dumps(transcript))

        logger.info(f"Outbound AI {call_sid}: {ai_response}")

        await broadcast_update({
            "type": "transcript_update",
            "call_sid": call_sid,
            "speaker": "AI",
            "text": ai_response,
            "phone": job["phone"] if job else "",
            "direction": "outbound",
        })

        goodbye_words = ["goodbye", "bye", "no thank", "not interested", "stop calling"]
        if any(word in speech_result.lower() for word in goodbye_words):
            return PlainTextResponse(
                content=create_hangup_twiml(ai_response),
                media_type="text/xml",
            )

        if faq_audio:
            twiml = create_play_twiml(faq_audio, action="/process-outbound-speech")
        else:
            twiml = create_response_twiml(ai_response, action="/process-outbound-speech")
        return PlainTextResponse(
            content=twiml,
            media_type="text/xml",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing outbound speech: {e}", exc_info=True)
        return PlainTextResponse(
            content=create_hangup_twiml("Thank you for your time. Goodbye."),
            media_type="text/xml",
        )


@app.post("/sms-status")
async def handle_sms_status(request: Request):
    try:
        form_data = await request.form()
        message_sid = form_data.get("MessageSid", "")
        status = form_data.get("MessageStatus", "")
        logger.info(f"SMS {message_sid} status: {status}")
        return JSONResponse({"status": "ok"})
    except Exception as e:
        logger.error(f"Error handling SMS status: {e}", exc_info=True)
        return JSONResponse({"status": "error"}, status_code=500)


@app.post("/sms")
async def handle_incoming_sms(request: Request):
    """Inbound SMS webhook: log message, send polite auto-reply. Zero AI cost."""
    from twilio.twiml.messaging_response import MessagingResponse
    try:
        if TWILIO_VERIFY and TWILIO_AUTH_TOKEN:
            sig = request.headers.get("X-Twilio-Signature", "")
            if not sig:
                raise HTTPException(status_code=403, detail="Missing Twilio signature")
            server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/")
            req_url = f"{server_url}{request.url.path}"
            form_tmp = await request.form()
            if not verify_twilio_signature(req_url, dict(form_tmp), sig) and not verify_twilio_signature(str(request.url), dict(form_tmp), sig):
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")

        form_data = await request.form()
        if not _license_feature("sms"):
            return PlainTextResponse(content="<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response></Response>", media_type="text/xml")
        from_number = form_data.get("From", "")
        body = (form_data.get("Body", "") or "")[:1000]
        logger.info(f"Inbound SMS from {from_number}: {body[:200]}")
        broadcast_update_bg({"type": "sms_received", "phone": from_number, "text": body})

        business_name = os.getenv("BUSINESS_NAME", "our business")
        resp = MessagingResponse()
        resp.message(f"Thanks for texting {business_name}! We got your message and will reply shortly.")
        return PlainTextResponse(content=str(resp), media_type="text/xml")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error handling inbound SMS: {e}", exc_info=True)
        return PlainTextResponse(
            content="<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response></Response>",
            media_type="text/xml",
        )


@app.post("/api/jobs", dependencies=[Depends(require_api_key)])
async def add_job(request: Request):
    try:
        if is_kill_active("main") or is_kill_active("outbound"):
            return JSONResponse({"error": "Outbound calls are disabled by kill switch"}, status_code=403)

        data = await request.json()
        phone = data.get("phone", "").strip()
        if not phone:
            return JSONResponse({"error": "Phone number required"}, status_code=400)
        phone = re.sub(r"[\s\-\(\)]", "", phone)
        if not phone.startswith("+"):
            phone = "+" + phone
        if len(phone) > 20:
            return JSONResponse({"error": "Phone number too long"}, status_code=400)
        # Validate type/purpose
        job_type = data.get("type", "call")
        if job_type not in ("call", "sms", "both"):
            return JSONResponse({"error": "Invalid job type"}, status_code=400)
        if job_type in ("call", "both") and not _license_outbound_allowed():
            raise HTTPException(status_code=403, detail="outbound: not licensed (or inbound_only)")
        if job_type in ("sms", "both") and not _license_feature("sms"):
            raise HTTPException(status_code=403, detail="feature_required:sms")

        job_id = create_job(
            phone=phone,
            job_type=job_type,
            message=(data.get("message") or "")[:1000],
            purpose=data.get("purpose", "outreach"),
            scheduled_for=data.get("scheduled_for"),
        )
        await broadcast_update({"type": "job_created", "job_id": job_id})
        logger.info(f"Job created {job_id} for {phone}")
        return JSONResponse({"id": job_id, "status": "pending"})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"add_job error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/api/jobs/csv", dependencies=[Depends(require_api_key)])
async def upload_csv(file: UploadFile = File(...), job_type: str = Form("call"), purpose: str = Form("outreach"), message: str = Form("")):
    try:
        if is_kill_active("main") or is_kill_active("outbound"):
            return JSONResponse({"error": "Outbound calls are disabled by kill switch"}, status_code=403)

        if job_type not in ("call", "sms", "both"):
            return JSONResponse({"error": "Invalid job type"}, status_code=400)
        if job_type in ("call", "both") and not _license_outbound_allowed():
            raise HTTPException(status_code=403, detail="outbound: not licensed (or inbound_only)")
        if job_type in ("sms", "both") and not _license_feature("sms"):
            raise HTTPException(status_code=403, detail="feature_required:sms")

        # 10M streaming: write to temp file chunk-by-chunk (1MB) to avoid OOM; enforce MAX_CSV_SIZE while streaming
        import tempfile
        import os as _os
        tmp_path = None
        total_size = 0
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".csv", dir=_os.getenv("TMPDIR", None)) as tmp:
                tmp_path = tmp.name
                while True:
                    chunk = await file.read(1024 * 1024)  # 1MB chunks
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > MAX_CSV_SIZE:
                        # cleanup and reject
                        try:
                            _os.unlink(tmp_path)
                        except Exception:
                            pass
                        return JSONResponse({"error": f"File too large. Max {MAX_CSV_SIZE // (1024*1024)} MB"}, status_code=413)
                    tmp.write(chunk)
            if total_size == 0:
                try:
                    _os.unlink(tmp_path)
                except Exception:
                    pass
                return JSONResponse({"error": "Empty file"}, status_code=400)
        except HTTPException:
            raise
        except Exception as e:
            if tmp_path:
                try:
                    _os.unlink(tmp_path)
                except Exception:
                    pass
            logger.error(f"CSV temp write error: {e}", exc_info=True)
            return JSONResponse({"error": "Failed to read upload"}, status_code=500)

        # Streaming CSV for 10M: iterate line-by-line from temp file, chunked insert, counter-only (no full list in RAM)
        jobs_created = 0
        skipped = 0
        seen = set()
        duplicates = 0
        row_count = 0
        chunk_jobs = []
        chunk_contacts = []
        CHUNK_FLUSH = 5000  # 5k per transaction for 10M throughput (fewer transactions)
        safe_filename = (file.filename or "upload.csv").split("/")[-1].split("\\")[-1][:100] or "upload.csv"
        try:
            # utf-8-sig handles BOM; newline='' for csv
            with open(tmp_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                try:
                    header = next(reader, None)
                except UnicodeDecodeError:
                    try:
                        _os.unlink(tmp_path)
                    except Exception:
                        pass
                    return JSONResponse({"error": "File must be UTF-8 encoded CSV"}, status_code=400)
                except Exception:
                    try:
                        _os.unlink(tmp_path)
                    except Exception:
                        pass
                    return JSONResponse({"error": "Invalid CSV"}, status_code=400)
                if header is None:
                    try:
                        _os.unlink(tmp_path)
                    except Exception:
                        pass
                    return JSONResponse({"error": "CSV has no rows"}, status_code=400)
                header_lower = [h.strip().lower() for h in header]
                has_phone_header = any("phone" in h for h in header_lower)
                # For 10M we avoid list(reader) - handle no-header by processing header as first data row
                first_data_row = None
                if not has_phone_header:
                    first_data_row = header
                    logger.info("CSV no header detected, treating first row as data")

                def process_row(row):
                    nonlocal jobs_created, skipped, duplicates, row_count
                    row_count += 1
                    if row_count > MAX_CSV_ROWS:
                        skipped += 1
                        return
                    if jobs_created + len(chunk_jobs) >= MAX_JOBS_BULK:
                        skipped += 1
                        return
                    if not row:
                        skipped += 1
                        return
                    phone = row[0].strip() if len(row) >= 1 else ""
                    name = row[1].strip() if len(row) >= 2 else ""
                    if len(phone) > 20:
                        skipped += 1
                        return
                    normalized = phone.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
                    if phone and validate_phone(phone):
                        if normalized in seen:
                            duplicates += 1
                            skipped += 1
                            return
                        seen.add(normalized)
                        chunk_jobs.append({"phone": phone, "type": job_type, "message": message[:1000], "purpose": purpose})
                        chunk_contacts.append({"phone": phone, "name": name[:100], "list_name": safe_filename})
                        if len(chunk_jobs) >= CHUNK_FLUSH:
                            _flush()
                    else:
                        skipped += 1

                def _flush():
                    nonlocal jobs_created, skipped
                    if not chunk_jobs:
                        return
                    try:
                        create_jobs_bulk(chunk_jobs)
                        create_contacts_bulk(chunk_contacts)
                    except Exception as e:
                        logger.error(f"Chunk insert failed: {e}")
                        skipped += len(chunk_jobs)
                    else:
                        jobs_created += len(chunk_jobs)
                    chunk_jobs.clear()
                    chunk_contacts.clear()

                if first_data_row is not None:
                    process_row(first_data_row)
                for row in reader:
                    process_row(row)
                _flush()
        finally:
            try:
                _os.unlink(tmp_path)
            except Exception:
                pass

        if jobs_created:
            await broadcast_update({"type": "csv_uploaded", "count": jobs_created})
            logger.info(f"CSV {file.filename}: {jobs_created} jobs created, {skipped} skipped, {duplicates} duplicates")

        result = {"jobs_created": jobs_created, "filename": file.filename}
        if skipped:
            result["skipped_invalid"] = skipped
        if duplicates:
            result["duplicates"] = duplicates
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"upload_csv error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/jobs", dependencies=[Depends(require_api_key)])
async def list_jobs(status: str = None, job_type: str = None, limit: int = 50, offset: int = 0):
    limit = min(limit, 200)
    jobs = get_jobs(limit=limit, offset=offset, status=status, job_type=job_type)
    stats = get_job_stats()
    return {"jobs": jobs, "stats": stats}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_api_key)])
async def get_job_detail(job_id: int):
    job = get_job(job_id)
    if not job:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    return job


@app.delete("/api/jobs/{job_id}", dependencies=[Depends(require_api_key)])
async def remove_job(job_id: int):
    job = get_job(job_id)
    if not job:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    delete_job(job_id)
    logger.info(f"Job {job_id} deleted")
    return JSONResponse({"status": "deleted"})


@app.post("/api/jobs/{job_id}/retry", dependencies=[Depends(require_api_key)])
async def retry_job(job_id: int):
    job = get_job(job_id)
    if not job:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    if job["status"] != "failed":
        return JSONResponse({"error": "Can only retry failed jobs"}, status_code=400)
    update_job(job_id, status="pending", retry_count=0, last_error=None)
    await broadcast_update({"type": "job_retried", "job_id": job_id})
    return JSONResponse({"status": "pending"})


@app.get("/api/calls", dependencies=[Depends(require_api_key)])
async def list_calls(direction: str = None, status: str = None, limit: int = 50, offset: int = 0):
    limit = min(limit, 200)
    calls = get_call_history(limit=limit, offset=offset, direction=direction, status=status)
    stats = get_call_stats()
    return {"calls": calls, "stats": stats}


@app.get("/api/calls/active", dependencies=[Depends(require_api_key)])
async def list_active_calls():
    return {"calls": get_active_calls()}


@app.get("/api/calls/{call_sid}", dependencies=[Depends(require_api_key)])
async def get_call_detail(call_sid: str):
    if not re.match(r"^CA[0-9a-fA-F]{32}$", call_sid):
        raise HTTPException(status_code=400, detail="Invalid call_sid")
    call = get_call(call_sid)
    if not call:
        return JSONResponse({"error": "Call not found"}, status_code=404)
    call["transcript"] = json.loads(call.get("transcript", "[]"))
    return call


def require_feature(feature: str):
    """Licence feature checkbox; server-side, not just UI."""
    def _check():
        try:
            import license as _lic
            if not _lic.has_feature(feature):
                raise HTTPException(status_code=403, detail=f"feature_required:{feature}")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=403, detail=f"feature_required:{feature}")
    return _check


def _license_inbound_only() -> bool:
    try:
        import license as _lic
        return _lic.inbound_only()
    except Exception:
        return False


def _license_ai_receptionist() -> bool:
    try:
        import license as _lic
        return _lic.ai_receptionist()
    except Exception:
        return True


def _license_feature(name: str) -> bool:
    try:
        import license as _lic
        return _lic.has_feature(name)
    except Exception:
        return False


def _license_outbound_allowed() -> bool:
    """Licence must grant `outbound` and must not be inbound-only."""
    try:
        import license as _lic
        if _lic.inbound_only():
            return False
        return _lic.has_feature("outbound")
    except Exception:
        return False


@app.post("/api/license/machine-id")
async def api_license_machine_id():
    import license as _lic
    return {"machine_id": _lic.machine_id(), "send_to": "pryonx team"}


@app.get("/api/license/machine-id")
async def api_license_machine_id_get():
    import license as _lic
    return {"machine_id": _lic.machine_id(), "send_to": "pryonx team"}


@app.get("/api/license/features", dependencies=[Depends(require_api_key)])
async def api_license_features():
    import license as _lic
    return _lic.get_license_status()


@app.post("/api/dial", dependencies=[Depends(require_api_key)])
async def dial_number(request: Request):
    try:
        if not _license_outbound_allowed():
            raise HTTPException(status_code=403, detail="outbound: not licensed (or inbound_only)")
        if is_kill_active("main") or is_kill_active("outbound"):
            return JSONResponse({"error": "Outbound calls are disabled by kill switch"}, status_code=403)

        data = await request.json()
        phone = data.get("phone", "").strip()
        purpose = data.get("purpose", "outreach")
        message = (data.get("message", "") or "")[:1000]
        customer_id = data.get("customer_id")
        try:
            customer_id = int(customer_id) if customer_id is not None else None
        except Exception:
            customer_id = None

        if not phone:
            return JSONResponse({"error": "Phone number required"}, status_code=400)
        phone = re.sub(r"[\s\-\(\)]", "", phone)
        if not phone.startswith("+"):
            phone = "+" + phone
        if len(phone) > 20:
            return JSONResponse({"error": "Phone number too long"}, status_code=400)
        if not validate_phone(phone):
            return JSONResponse({"error": "Invalid phone number format. Use E.164 format (e.g. +15551234567)"}, status_code=400)

        try:
            # Honor OUTBOUND_CPS even for direct dial (Twilio per-number safety)
            try:
                import engine as _eng
                await _eng._throttle_outbound()
            except Exception:
                pass
            call = await asyncio.to_thread(make_outbound_call, phone)
            job_id = create_job(
                phone=phone,
                job_type="call",
                message=message,
                purpose=purpose,
                customer_id=customer_id,
            )
            update_job(job_id, call_sid=call.sid, status="completed")
            get_or_create_call(call.sid, phone, direction="outbound", customer_id=customer_id)
            await broadcast_update({"type": "call_started", "phone": phone, "direction": "outbound", "call_sid": call.sid})
            logger.info(f"Dial initiated {call.sid} -> {phone}")
            return JSONResponse({"call_sid": call.sid, "job_id": job_id, "status": "initiated"})
        except Exception as e:
            logger.error(f"Dial failed for {phone}: {e}", exc_info=True)
            return JSONResponse({"error": f"Failed to initiate call: {str(e)}"}, status_code=500)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"dial error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/contacts", dependencies=[Depends(require_api_key)])
async def list_contacts(list_name: str = None, limit: int = 100):
    limit = min(limit, 200)
    return {"contacts": get_contacts(limit=limit, list_name=list_name)}


@app.get("/api/kill-switch", dependencies=[Depends(require_api_key)])
async def get_kill_switches():
    return {"kill_switches": kill_switches}


@app.post("/api/kill-switch", dependencies=[Depends(require_api_key)])
async def toggle_kill_switch(request: Request):
    try:
        if not _license_feature("kill_switch"):
            raise HTTPException(status_code=403, detail="feature_required:kill_switch")
        data = await request.json()
        switch_name = str(data.get("switch", "")).strip()
        raw_enabled = data.get("enabled", True)
        # Strict boolean coercion - accept bool, 'true'/'false', 1/0
        if isinstance(raw_enabled, bool):
            enabled = raw_enabled
        elif isinstance(raw_enabled, str):
            enabled = raw_enabled.lower() in ("true", "1", "yes", "on")
        elif isinstance(raw_enabled, int):
            enabled = bool(raw_enabled)
        else:
            enabled = bool(raw_enabled)

        if switch_name not in kill_switches:
            return JSONResponse({"error": "Invalid switch name. Use: main, inbound, outbound"}, status_code=400)

        kill_switches[switch_name] = enabled
        engine_kill_switches[switch_name] = enabled
        persist_kill_switch(switch_name, enabled)
        # Invalidate caches for instant cross-worker sync
        _kill_cache["ts"] = 0
        try:
            import engine as eng_mod
            eng_mod._kill_cache["ts"] = 0
        except Exception:
            pass

        if enabled:
            if switch_name in ("main", "inbound"):
                active = get_active_calls()
                inbound_calls = [c for c in active if c["direction"] == "inbound"]
                for call in inbound_calls:
                    try:
                        await asyncio.to_thread(_hangup_call, call["call_sid"])
                        update_call(call["call_sid"], status="failed", ended_at=datetime.now().isoformat(), escalation_reason="Kill switch activated")
                    except Exception as e:
                        logger.error(f"Failed to hangup {call['call_sid']}: {e}")

            if switch_name in ("main", "outbound"):
                active = get_active_calls()
                outbound_calls = [c for c in active if c["direction"] == "outbound"]
                for call in outbound_calls:
                    try:
                        await asyncio.to_thread(_hangup_call, call["call_sid"])
                        update_call(call["call_sid"], status="failed", ended_at=datetime.now().isoformat(), escalation_reason="Kill switch activated")
                    except Exception as e:
                        logger.error(f"Failed to hangup {call['call_sid']}: {e}")

            await broadcast_update({"type": "kill_switch", "switch": switch_name, "enabled": True})

        label = switch_name.upper()
        state = "ACTIVATED" if enabled else "DEACTIVATED"
        logger.info(f"Kill switch {label} {state}")

        return JSONResponse({"switch": switch_name, "enabled": enabled})
    except Exception as e:
        logger.error(f"kill_switch error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


def _hangup_call(call_sid):
    try:
        from services.twilio_service import get_client
        client = get_client()
        client.calls(call_sid).update(status="completed")
    except Exception as e:
        logger.error(f"Twilio hangup error for {call_sid}: {e}")


# ── Multi-tenant: Customers (Phase A/B) ─────────────────────
@app.post("/api/customers", dependencies=[Depends(require_api_key)])
async def create_customer_api(request: Request):
    try:
        data = await request.json()
        name = (data.get("business_name") or "").strip()
        phone = (data.get("twilio_phone_number") or "").strip()
        if not name:
            return JSONResponse({"error": "business_name required"}, status_code=400)
        if not phone or not validate_phone(phone):
            return JSONResponse({"error": "valid twilio_phone_number required (E.164)"}, status_code=400)
        cid = create_customer(
            business_name=name,
            twilio_phone_number=phone,
            business_type=data.get("business_type", "general business"),
            business_services=data.get("business_services", "customer support"),
            business_faq=data.get("business_faq", ""),
            business_hours_start=int(data.get("business_hours_start", 0) or 0),
            business_hours_end=int(data.get("business_hours_end", 23) or 23),
            voice=data.get("voice", "en_US-amy-medium"),
        )
        return JSONResponse({"id": cid, "business_name": name, "twilio_phone_number": phone}, status_code=201)
    except Exception as e:
        if "UNIQUE" in str(e):
            return JSONResponse({"error": "twilio_phone_number already exists"}, status_code=409)
        logger.error(f"create_customer error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/customers", dependencies=[Depends(require_api_key)])
async def list_customers_api():
    return {"customers": list_customers()}


@app.get("/api/customers/{customer_id}", dependencies=[Depends(require_api_key)])
async def get_customer_api(customer_id: int):
    c = get_customer(customer_id)
    if not c:
        return JSONResponse({"error": "Customer not found"}, status_code=404)
    return c


@app.put("/api/customers/{customer_id}", dependencies=[Depends(require_api_key)])
async def update_customer_api(customer_id: int, request: Request):
    c = get_customer(customer_id)
    if not c:
        return JSONResponse({"error": "Customer not found"}, status_code=404)
    data = await request.json()
    allowed = {"business_name", "business_type", "business_services", "business_faq", "business_hours_start", "business_hours_end", "twilio_phone_number", "voice", "active"}
    kwargs = {k: v for k, v in data.items() if k in allowed}
    if "twilio_phone_number" in kwargs and not validate_phone(kwargs["twilio_phone_number"]):
        return JSONResponse({"error": "invalid twilio_phone_number"}, status_code=400)
    try:
        update_customer(customer_id, **kwargs)
    except Exception as e:
        if "UNIQUE" in str(e):
            return JSONResponse({"error": "twilio_phone_number already exists"}, status_code=409)
        raise
    return get_customer(customer_id)


# ── Dispositions + Callbacks (Phase C/D) ────────────────────
@app.post("/api/calls/{call_sid}/disposition", dependencies=[Depends(require_api_key)])
async def set_disposition(call_sid: str, request: Request):
    if not re.match(r"^CA[0-9a-fA-F]{32}$", call_sid):
        raise HTTPException(status_code=400, detail="Invalid call_sid")
    data = await request.json()
    disp = (data.get("disposition") or "").strip()
    if disp not in DISPOSITIONS:
        return JSONResponse({"error": f"Invalid disposition. Use: {', '.join(sorted(DISPOSITIONS))}"}, status_code=400)
    call = get_call(call_sid)
    if not call:
        return JSONResponse({"error": "Call not found"}, status_code=404)
    update_call(call_sid, disposition=disp)
    return {"call_sid": call_sid, "disposition": disp}


@app.get("/api/reports/dispositions", dependencies=[Depends(require_api_key)])
async def report_dispositions(customer_id: int = None):
    import sqlite3
    q = "SELECT disposition, COUNT(*) as cnt FROM calls WHERE disposition IS NOT NULL"
    params = []
    if customer_id:
        q += " AND customer_id=?"
        params.append(customer_id)
    q += " GROUP BY disposition"
    with models.db_session() as conn:
        rows = conn.execute(q, params).fetchall()
        by_disp = {r["disposition"]: r["cnt"] for r in rows}
    # per-customer breakdown
    return {"dispositions": by_disp, "customer_id": customer_id}


@app.get("/api/reports/callbacks", dependencies=[Depends(require_api_key)])
async def report_callbacks(customer_id: int = None):
    with models.db_session() as conn:
        if customer_id:
            rows = conn.execute("SELECT * FROM calls WHERE disposition='callback_requested' AND customer_id=? ORDER BY started_at DESC LIMIT 100", (customer_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM calls WHERE disposition='callback_requested' ORDER BY started_at DESC LIMIT 100").fetchall()
        return {"callbacks": [dict(r) for r in rows]}


@app.get("/api/reports/summary", dependencies=[Depends(require_api_key)])
async def report_summary(customer_id: int = None):
    # per-customer volume, resolution rate, avg handle time
    import sqlite3, json as _json
    base = " WHERE 1=1" + (" AND customer_id=?" if customer_id else "")
    params = [customer_id] if customer_id else []
    with models.db_session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM calls{base}", params).fetchone()[0]
        completed = conn.execute(f"SELECT COUNT(*) FROM calls{base} AND status='completed'", params).fetchone()[0]
        avg_dur = conn.execute(f"SELECT AVG(duration_seconds) FROM calls{base} AND duration_seconds>0", params).fetchone()[0] or 0
        rows = conn.execute(f"SELECT disposition, COUNT(*) as cnt FROM calls{base} AND disposition IS NOT NULL GROUP BY disposition", params).fetchall()
        by_disp = {r["disposition"]: r["cnt"] for r in rows}
    resolved = by_disp.get("resolved", 0)
    resolution_rate = (resolved / total * 100) if total else 0
    return {"total": total, "completed": completed, "avg_duration_seconds": round(avg_dur, 1), "resolution_rate": round(resolution_rate, 1), "by_disposition": by_disp, "customer_id": customer_id}


# ── Real-time Media Streams (barge-in, utterance VAD, STT→LLM→TTS) ───
@app.websocket("/media-stream/{call_sid}")
async def media_stream(websocket: WebSocket, call_sid: str):
    """Twilio bidirectional Media Streams over WebSocket.

    Twilio 8 kHz mu-law -> VAD utterance -> Whisper (16 kHz PCM) -> Ollama ->
    Piper (16 kHz PCM) -> 8 kHz mu-law -> Twilio. Barge-in sends `clear`.
    Requires licence features `streaming` + `ai_receptionist`.
    """
    try:
        import license as _lic
        if not (_lic.has_feature("streaming") and _lic.ai_receptionist()):
            await websocket.close(code=4003, reason="streaming/ai_receptionist not licensed")
            return
    except Exception:
        await websocket.close(code=4003, reason="license invalid")
        return
    await websocket.accept()
    logger.info(f"Media stream connected: {call_sid}")

    from services.media_stream import MediaStreamSession

    async def _send(payload: dict):
        await websocket.send_text(json.dumps(payload))

    async def _stt(pcm16k: bytes):
        from services.stt_service import get_stt_pool
        pool = await get_stt_pool()
        return await pool.transcribe(pcm16k)

    async def _llm(history):
        return await asyncio.wait_for(generate_response(history), timeout=12.0)

    async def _tts(text: str):
        from services.tts_pool import get_tts_pool
        pool = await get_tts_pool()
        return await pool.synthesize(text)

    greeting = ""
    try:
        greeting = await asyncio.wait_for(
            generate_greeting(os.getenv("BUSINESS_NAME", "our business")), timeout=2.0
        )
    except Exception as e:
        logger.warning(f"Stream greeting unavailable for {call_sid}: {e}")

    session = MediaStreamSession(call_sid, _send, _stt, _llm, _tts, greeting=greeting)
    try:
        while True:
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=60)
                try:
                    await session.handle_event(json.loads(msg))
                except json.JSONDecodeError:
                    pass
            except asyncio.TimeoutError:
                await websocket.ping()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"Media stream error {call_sid}: {e}")
    finally:
        await session.close()
        try:
            await websocket.close()
        except Exception:
            pass


@app.get("/health")
async def health_check():
    checks = {"status": "healthy", "timestamp": datetime.now().isoformat(), "environment": ENVIRONMENT}
    # DB check - don't leak error details
    try:
        get_call_stats()
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        checks["status"] = "degraded"
        logger.error("Health DB check failed", exc_info=True)
    # Ollama check (non-fatal) - don't leak details.
    # Keep well under wait_health's client timeout: a down ollama with a
    # black-holing loopback can consume the full budget otherwise.
    try:
        import httpx
        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        async with httpx.AsyncClient(timeout=0.75) as client:
            r = await client.get(f"{ollama_url}/api/tags")
            checks["ollama"] = "ok" if r.status_code == 200 else "degraded"
    except Exception:
        checks["ollama"] = "unreachable"
    # Twilio check (config only)
    checks["twilio_configured"] = bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN"))
    if checks["status"] != "healthy":
        return JSONResponse(checks, status_code=503)
    return checks


def _license_blocked_html(status: dict) -> str:
    import html as _html
    reason = _html.escape(str(status.get("reason", "invalid")))
    machine = _html.escape(str(status.get("machine") or ""))
    try:
        import license as _lic
        machine = _html.escape(_lic.machine_id())
    except Exception:
        pass
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>License Required</title>
<style>body{{font-family:Segoe UI,system-ui,sans-serif;background:#0f172a;color:#e2e8f0;display:flex;
align-items:center;justify-content:center;min-height:100vh;margin:0}}.card{{background:#1e293b;padding:36px;
border-radius:14px;max-width:620px;box-shadow:0 20px 60px rgba(0,0,0,.5)}}h1{{margin:0 0 8px;font-size:22px}}
p{{color:#94a3b8;line-height:1.55}}code{{display:block;background:#0f172a;padding:12px;border-radius:8px;
word-break:break-all;color:#7dd3fc;margin:12px 0;font-size:12px}}.r{{color:#f87171}}</style></head>
<body><div class="card"><h1>License Required</h1>
<p>PhoneBot is not activated on this machine. Reason: <span class="r">{reason}</span></p>
<p>Send this Machine ID to the <b>pryonx team</b> to receive your License Key:</p>
<code>{machine}</code>
<p>Then run the setup again (or add <code style="display:inline">LICENSE_KEY=...</code> to your .env) and restart PhoneBot.</p>
</div></body></html>"""


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard(request: Request):
    # Licence gate: invalid/missing/machine-changed key shows a blocking screen.
    try:
        import license as _lic
        _st = _lic.get_license_status()
        if not _st["valid"]:
            return HTMLResponse(content=_license_blocked_html(_st), status_code=403)
    except Exception as e:
        logger.warning(f"Dashboard licence check failed: {e}")
    if _dashboard_html is None:
        raise HTTPException(status_code=503, detail="Dashboard not ready")
    # Establish session cookie for this browser window (pywebview loads '/' once)
    import auth as _auth
    existing = request.cookies.get(_auth.COOKIE, "")
    resp = HTMLResponse(content=_dashboard_html)
    if not _auth.valid_session(existing):
        resp.set_cookie(**_auth.session_cookie(_auth.new_session()))
    return resp


# ── First-run wizard (desktop shell /__setup + /setup) ──────
@app.get("/__setup", response_class=HTMLResponse)
async def serve_setup():
    import app as shell
    return HTMLResponse(content=shell.WIZARD_HTML)


@app.post("/setup")
async def setup_endpoint(request: Request):
    try:
        data = await request.json()
        import app as shell
        path = shell.save_setup(data)
        from dotenv import load_dotenv
        load_dotenv(path, override=True)
        reload_env_globals()
        # Post-setup licence check: the key written to .env must be valid for THIS machine.
        try:
            import license as _lic
            _lv = _lic.verify()
            if not _lv["ok"]:
                logger.error(f"Post-setup licence invalid: {_lv['reason']}")
                if os.getenv("ENVIRONMENT", "").lower() == "production":
                    return JSONResponse({"error": f"License invalid: {_lv['reason']}"}, status_code=400)
        except Exception as e:
            logger.warning(f"Post-setup licence check skipped: {e}")
        # Tunnel was skipped at first-run boot (no SERVER_URL yet) — start now.
        try:
            import services.tunnel as _tun
            if _tun.start(cloud_port=int(os.getenv("PORT", "8000"))):
                logger.info("Tunnel starting after setup...")
        except Exception as e:
            logger.warning(f"Tunnel start after setup failed: {e}")
        return JSONResponse({"status": "ok", "env": os.path.basename(path)})
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        logger.error(f"setup error: {e}", exc_info=True)
        return JSONResponse({"error": str(e)}, status_code=500)


from phonebot_extensions import router as phonebot_ext_router
app.include_router(phonebot_ext_router)

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    logger.info("AI Phone Agent Starting...")
    logger.info(f"Dashboard: http://{host}:{port}")
    logger.info(f"Health: http://{host}:{port}/health")
    uvicorn.run(app, host=host, port=port)

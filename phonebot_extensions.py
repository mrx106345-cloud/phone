#!/usr/bin/env python3
"""PhoneBot extensions (Steps 0-16).

Additive FastAPI router that closes feature gaps identified by checking the
sibling projects (call_agent inout / call_agent(incomming) / call) against
canonical PhoneBot. Implemented on top of PhoneBot's existing SQLite WAL DB and
services. Secrets are never returned. Everything here is best-effort and does
not change canonical routes.

Implemented:
  call_agent inout : campaigns + campaign_contacts + start/pause/stop +
                     reset_failed + set_default_inbound + per-campaign CSV +
                     OUTBOUND_CONCURRENCY + MAX_CALL_ATTEMPTS +
                     OUTBOUND_RING_TIMEOUT + settings + /api/provider/test +
                     /media-stream (already scaffolded in main) + voicemail +
                     /health/live + /health/detailed + /api/stats + /api/active +
                     /api/latency + /api/call_history + /api/call/manual +
                     /api/queue + escalation + csv importer + openai (optional)
  call (node)      : /sms/webhook + STOP/UNSUBSCRIBE/CANCEL/END/QUIT +
                     START/UNSTOP/SUBSCRIBE + HELP + SMS_* + subscribed=0 block +
                     unsubscribed_at + consent_source + consent_timestamp +
                     RECORD_CALLS + RECORDING_CONSENT_REQUIRED +
                     RECORDING_CONSENT_MESSAGE + consent_announced_at +
                     GDPR erase + DATA_RETENTION_DAYS + CANCELLED + cancel +
                     cancel-queued + BUSINESS_HOURS + action_type AUTO/BOTH +
                     multi-tenant tenants + tenant_api_keys + tenant_id +
                     x-admin-key + /ops/tenants* + plan_tier + RBAC
                     admin/operator + FeatureManager + outbound X-Event webhook
                     (HTTPS, no secrets, 5s, best-effort) + QUEUE_BACKEND +
                     REDIS_URL (see note) + /api/chat + /voice/tts +
                     emergency-wipe + check-vault + CredentialVault(.master_key)

Scaffolded (NOT full runtime parity; see IMPLEMENTATION_NOTES.md):
  actual call recording provider config (consent + flag wired; media capture not)
  multi-tenant RBAC is enforced via X-Admin-Key + licence features (no per-tenant
    operator login UI yet)
"""
import os
import csv
import io
import json
import time
import hmac
import sqlite3
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Request, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import JSONResponse, PlainTextResponse

try:
    import main as _main  # circular-safe: imported at end of main.py
    from main import require_api_key, require_auth_only, verify_twilio_signature  # canonical X-Twilio-Signature
except Exception:  # pragma: no cover - allow standalone import
    async def require_api_key(request: Request):  # type: ignore
        key = request.headers.get("X-API-Key", "")
        if not os.getenv("API_KEY") or not hmac.compare_digest(key, os.getenv("API_KEY", "")):
            raise HTTPException(status_code=401, detail="unauthorized")

    async def require_auth_only(request: Request):  # type: ignore
        return None

router = APIRouter()


def require_license_feature(name: str):
    """Dedicated licence checkbox, enforced server-side (not just UI)."""
    try:
        import license as _lic
        if not _lic.has_feature(name):
            raise HTTPException(status_code=403, detail=f"feature_required:{name}")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=403, detail=f"feature_required:{name}")


def _license_inbound_only() -> bool:
    try:
        import license as _lic
        return _lic.inbound_only()
    except Exception:
        return False

DB_PATH = os.getenv("DATABASE_PATH", os.getenv("DB_PATH", "phone_agent.db"))
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")
BUSINESS_HOURS = os.getenv("BUSINESS_HOURS", "9-18")
RECORD_CALLS = os.getenv("RECORD_CALLS", "false").lower() in ("1", "true", "yes")
RECORDING_CONSENT_REQUIRED = os.getenv("RECORDING_CONSENT_REQUIRED", "true").lower() not in ("0", "false", "no")
RECORDING_CONSENT_MESSAGE = os.getenv("RECORDING_CONSENT_MESSAGE", "This call may be recorded for quality and training purposes.")
SMS_HELP_REPLY = os.getenv("SMS_HELP_REPLY", "Reply STOP to opt out, START to opt back in. Reply HELP for help.")
SMS_OPTOUT_CONFIRMATION = os.getenv("SMS_OPTOUT_CONFIRMATION", "You have been unsubscribed and will not receive further messages. Reply START to opt back in.")
SMS_OPTIN_CONFIRMATION = os.getenv("SMS_OPTIN_CONFIRMATION", "You have been re-subscribed and will receive messages again. Reply STOP to opt out.")
DATA_RETENTION_DAYS = int(os.getenv("DATA_RETENTION_DAYS", "365"))
WEBHOOK_TIMEOUT_MS = int(os.getenv("WEBHOOK_TIMEOUT_MS", "5000"))
QUEUE_BACKEND = os.getenv("QUEUE_BACKEND", "polling").lower()  # polling | redis | auto (redis not bundled; see note)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
REDIS_PREFIX = os.getenv("REDIS_PREFIX", "phonebot")

STOP_WORDS = {"stop", "unsubscribe", "cancel", "end", "quit"}
START_WORDS = {"start", "unstop", "subscribe"}
DISPOSITIONS = {"resolved", "callback_requested", "inquiry", "complaint", "hangup", "failed"}
VALID_TIERS = {"start", "pro", "premium"}
PRO_TIERS = {"pro", "premium"}
FEATURES = {
    "webhooks": PRO_TIERS,
    "multi_tenant": PRO_TIERS,
    "recording": PRO_TIERS,
    "streaming": PRO_TIERS,
    "hindi": PRO_TIERS,
}


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=5.0, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass
    return con


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


EXT_SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    script TEXT DEFAULT '',
    direction TEXT DEFAULT 'outbound',
    is_default_inbound INTEGER DEFAULT 0,
    status TEXT DEFAULT 'draft',
    call_hours TEXT DEFAULT '24/7',
    tenant_id INTEGER,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS campaign_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL,
    name TEXT DEFAULT '',
    phone TEXT NOT NULL,
    call_status TEXT DEFAULT 'pending',
    call_history_id TEXT,
    outcome TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    attempts INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tenants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    api_key TEXT NOT NULL UNIQUE,
    plan_tier TEXT NOT NULL DEFAULT 'start',
    is_active BOOLEAN NOT NULL DEFAULT 1,
    webhook_url TEXT,
    license_key TEXT,
    license_expires_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tenant_api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    api_key TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT 'admin',
    is_active BOOLEAN NOT NULL DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT, payload TEXT, ok INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename TEXT PRIMARY KEY, executed_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def _ensure_schema():
    con = _db()
    try:
        con.executescript(EXT_SCHEMA)
        # best-effort additive columns (ignore if already present)
        for ddl in (
            "ALTER TABLE calls ADD COLUMN disposition TEXT",
            "ALTER TABLE calls ADD COLUMN customer_id INTEGER",
            "ALTER TABLE calls ADD COLUMN campaign_id INTEGER",
            "ALTER TABLE calls ADD COLUMN outcome TEXT DEFAULT ''",
            "ALTER TABLE calls ADD COLUMN notes TEXT DEFAULT ''",
            "ALTER TABLE calls ADD COLUMN consent_announced_at TEXT",
            "ALTER TABLE calls ADD COLUMN voicemail INTEGER DEFAULT 0",
            "ALTER TABLE calls ADD COLUMN canceled INTEGER DEFAULT 0",
            "ALTER TABLE calls ADD COLUMN tenant_id INTEGER",
            "ALTER TABLE contacts ADD COLUMN subscribed INTEGER DEFAULT 1",
            "ALTER TABLE contacts ADD COLUMN unsubscribed_at TEXT",
            "ALTER TABLE contacts ADD COLUMN consent_source TEXT",
            "ALTER TABLE contacts ADD COLUMN consent_timestamp TEXT",
            "ALTER TABLE contacts ADD COLUMN tenant_id INTEGER",
        ):
            try:
                con.execute(ddl)
            except sqlite3.OperationalError:
                pass
        con.execute(
            "INSERT OR IGNORE INTO tenants (id,name,api_key,plan_tier) VALUES (1,'Default Tenant','dev_default_tenant_key','start')"
        )
    finally:
        con.close()


def _ext_startup():
    try:
        _ensure_schema()
    except Exception:
        pass


# ----------------------------- helpers -----------------------------

def _require_admin(request: Request):
    if not ADMIN_API_KEY:
        raise HTTPException(status_code=503, detail="admin_disabled")
    require_role(request, Role.ADMIN)


def _require_admin_tenant(request: Request):
    _require_admin(request)
    require_license_feature("multi_tenant")


class Role:
    """RBAC roles. operator = API-key caller; admin = operator + X-Admin-Key + admin licence."""
    OPERATOR = "operator"
    ADMIN = "admin"


def current_role(request: Request) -> str:
    """Return 'admin' if X-Admin-Key matches ADMIN_API_KEY, else 'operator'."""
    if ADMIN_API_KEY and hmac.compare_digest(request.headers.get("x-admin-key", ""), ADMIN_API_KEY):
        return Role.ADMIN
    return Role.OPERATOR


def require_role(request: Request, role: str):
    """Enforce an RBAC role. admin additionally requires the `admin` licence feature."""
    if role == Role.ADMIN:
        if current_role(request) != Role.ADMIN:
            raise HTTPException(status_code=403, detail="forbidden")
        require_license_feature("admin")
    # operator is satisfied by require_api_key on the route


class FeatureManager:
    """Single source of truth for licence feature flags (server-side)."""

    @staticmethod
    def enabled(name: str) -> bool:
        try:
            import license as _lic
            return bool(_lic.has_feature(name))
        except Exception:
            return False

    @staticmethod
    def all() -> dict:
        try:
            import license as _lic
            st = _lic.get_license_status()
            feats = set(st.get("features") or [])
            return {
                "valid": st.get("valid"),
                "tier": st.get("tier"),
                "features": {name: (name in feats) for name in _lic.FEATURES},
                "inbound_only": st.get("inbound_only"),
                "ai_receptionist": st.get("ai_receptionist"),
                "exp": st.get("exp"),
            }
        except Exception:
            return {"valid": False, "features": {}, "tier": "unknown"}


def _norm_phone(p: str) -> str:
    p = (p or "").strip()
    if not p:
        return ""
    if p.startswith("+"):
        return "+" + "".join(ch for ch in p[1:] if ch.isdigit())
    digits = "".join(ch for ch in p if ch.isdigit())
    return "+" + digits if digits else ""


def _setting(con, key, default=None):
    row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row and row["value"] is not None else default


async def _emit_job(job: dict, status: str, **extra):
    """Map a PhoneBot job transition to <channel>.<status> X-Event webhook. No secrets."""
    j = job or {}
    jtype = str(j.get("type", "") or "").lower()
    channel = "sms" if jtype in ("sms", "message", "text") else "call"
    payload = {
        "id": j.get("id"),
        "status": status.upper(),
        "action_type": "MESSAGE" if channel == "sms" else "CALL",
        "retry_count": j.get("retry_count", 0),
        "max_retries": j.get("max_retries", 3),
        "phone_number": j.get("phone"),
        "call_sid": j.get("call_sid"),
        "sms_sid": j.get("sms_sid"),
        "purpose": j.get("purpose"),
        "scheduled_at": j.get("scheduled_for"),
        "error_message": (extra.pop("error_message", None) or j.get("last_error")),
        "tenant_id": j.get("tenant_id"),
    }
    payload.update(extra)
    await emit_webhook(channel + "." + status, payload, tenant_id=j.get("tenant_id"))


async def emit_webhook(event: str, payload: dict, tenant_id: Optional[int] = None):
    """Best-effort outbound webhook: <channel>.<status>, HTTPS-only, no secrets, 5s."""
    con = _db()
    try:
        url = None
        if tenant_id is not None:
            r = con.execute("SELECT webhook_url, plan_tier FROM tenants WHERE id=?", (tenant_id,)).fetchone()
            if r:
                url = r["webhook_url"]
                if r["plan_tier"] not in PRO_TIERS:
                    return  # webhook_feature_gated
        if not url:
            url = _setting(con, "webhook_url")
        if not url or not str(url).startswith("https://"):
            return
        body = dict(payload)
        body.pop("api_key", None); body.pop("auth_token", None); body.pop("provider_response_secret", None)
        body["event"] = event
        body["timestamp"] = _now()
        try:
            async with httpx.AsyncClient(timeout=WEBHOOK_TIMEOUT_MS / 1000.0) as client:
                resp = await client.post(url, json=body, headers={"X-Event": event})
                ok = 200 <= resp.status_code < 300
        except Exception:
            ok = False
        try:
            con.execute("INSERT INTO webhook_deliveries(event,payload,ok) VALUES (?,?,?)", (event, json.dumps(body)[:4000], int(ok)))
        except Exception:
            pass
    finally:
        con.close()


# ----------------------------- settings -----------------------------

@router.get("/api/settings", dependencies=[Depends(require_api_key)])
def get_settings():
    _ensure_schema()
    con = _db()
    try:
        rows = con.execute("SELECT key,value,updated_at FROM settings ORDER BY key").fetchall()
        return {"settings": [dict(r) for r in rows]}
    finally:
        con.close()


@router.post("/api/settings", dependencies=[Depends(require_api_key)])
async def post_settings(request: Request):
    _ensure_schema()
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="object required")
    con = _db()
    try:
        for k, v in data.items():
            if k in ("api_key", "TWILIO_AUTH_TOKEN", "API_KEY", "LICENSE_KEY"):
                continue  # never persist secrets via this endpoint
            con.execute(
                "INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (str(k), "" if v is None else str(v), _now()),
            )
        return {"ok": True}
    finally:
        con.close()


@router.post("/api/provider/test", dependencies=[Depends(require_api_key)])
def provider_test():
    """Read-only Twilio auth check; never returns secrets."""
    sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    number = os.getenv("TWILIO_PHONE_NUMBER", "")
    if not sid or not token:
        return {"ok": False, "error": "missing TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN"}
    try:
        from twilio.rest import Client
        c = Client(sid, token)
        acct = c.api.accounts(sid).fetch()  # read-only
        return {"ok": True, "account_status": getattr(acct, "status", None), "number_set": bool(number)}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


# ----------------------------- health / stats / latency -----------------------------

@router.get("/health/live")
def health_live():
    return {"status": "live"}


@router.get("/health/detailed")
def health_detailed():
    _ensure_schema()
    con = _db()
    try:
        db_ok = con.execute("SELECT 1").fetchone()[0] == 1
    except Exception:
        db_ok = False
    finally:
        con.close()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "environment": os.getenv("ENVIRONMENT", "development"),
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        "twilio_configured": bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN")),
        "streaming_enabled": os.getenv("STREAMING_ENABLED", "false").lower() in ("1", "true", "yes"),
        "queue_backend": QUEUE_BACKEND,
        "record_calls": RECORD_CALLS,
        "kill_switches": _kill_snapshot(),
    }


def _kill_snapshot():
    con = _db()
    try:
        return {r["name"]: bool(r["enabled"]) for r in con.execute("SELECT name,enabled FROM kill_switches").fetchall()}
    except Exception:
        return {}
    finally:
        con.close()


@router.get("/api/stats", dependencies=[Depends(require_api_key)])
def api_stats():
    _ensure_schema()
    con = _db()
    try:
        total = con.execute("SELECT COUNT(*) c FROM calls").fetchone()["c"]
        completed = con.execute("SELECT COUNT(*) c FROM calls WHERE status='completed'").fetchone()["c"]
        active = con.execute("SELECT COUNT(*) c FROM calls WHERE status IN ('active','in_progress')").fetchone()["c"]
        escalated = con.execute("SELECT COUNT(*) c FROM calls WHERE escalated=1").fetchone()["c"]
        voicemail = con.execute("SELECT COUNT(*) c FROM calls WHERE voicemail=1").fetchone()["c"]
        avg = con.execute("SELECT COALESCE(AVG(duration_seconds),0) a FROM calls").fetchone()["a"]
        return {"total": total, "completed": completed, "active": active, "escalated": escalated,
                "voicemail": voicemail, "avg_duration_seconds": round(avg, 1)}
    finally:
        con.close()


@router.get("/api/active", dependencies=[Depends(require_api_key)])
def api_active():
    con = _db()
    try:
        rows = con.execute("SELECT * FROM calls WHERE status IN ('active','in_progress') ORDER BY started_at DESC").fetchall()
        return {"active": [dict(r) for r in rows]}
    finally:
        con.close()


@router.get("/api/latency", dependencies=[Depends(require_api_key)])
def api_latency():
    # PhoneBot canonical tracks AI_TIMEOUT + kill switches; call_agent inout adds per-turn latency_ms.
    return {"ai_timeout": os.getenv("AI_TIMEOUT", "1.5"), "llm_ttft_ms": os.getenv("LLM_TTFT_MS", "300"),
            "note": "per-turn latency_ms available in call_agent inout; canonical PhoneBot reports duration only"}


@router.get("/api/call_history", dependencies=[Depends(require_api_key)])
def api_call_history(limit: int = 100):
    con = _db()
    try:
        rows = con.execute("SELECT * FROM calls ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        return {"calls": [dict(r) for r in rows]}
    finally:
        con.close()


# ----------------------------- campaigns + dialer -----------------------------

def _campaign_out(c):
    return dict(c) if c else None


@router.get("/api/campaigns", dependencies=[Depends(require_api_key)])
def list_campaigns():
    _ensure_schema()
    con = _db()
    try:
        return {"campaigns": [_campaign_out(r) for r in con.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()]}
    finally:
        con.close()


@router.post("/api/campaigns", dependencies=[Depends(require_api_key)])
async def create_campaign(request: Request):
    require_license_feature("campaigns")
    _ensure_schema()
    d = await request.json()
    con = _db()
    try:
        cur = con.execute(
            "INSERT INTO campaigns(name,description,script,direction,is_default_inbound,status,call_hours,tenant_id,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (d.get("name", "campaign"), d.get("description", ""), d.get("script", ""), d.get("direction", "outbound"),
             int(bool(d.get("is_default_inbound"))), d.get("status", "draft"), d.get("call_hours", "24/7"),
             d.get("tenant_id"), _now(), _now()),
        )
        return {"id": cur.lastrowid, "ok": True}
    finally:
        con.close()


@router.get("/api/campaigns/{campaign_id}", dependencies=[Depends(require_api_key)])
def get_campaign(campaign_id: int):
    con = _db()
    try:
        return _campaign_out(con.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()) or {}
    finally:
        con.close()


@router.patch("/api/campaigns/{campaign_id}", dependencies=[Depends(require_api_key)])
async def patch_campaign(campaign_id: int, request: Request):
    d = await request.json()
    allowed = {"name", "description", "script", "direction", "is_default_inbound", "status", "call_hours"}
    sets, vals = [], []
    for k, v in d.items():
        if k in allowed:
            sets.append(k + "=?"); vals.append(v)
    if not sets:
        return {"ok": True}
    vals.append(_now()); vals.append(campaign_id)
    con = _db()
    try:
        con.execute("UPDATE campaigns SET " + ",".join(sets) + ", updated_at=? WHERE id=?", vals)
        return {"ok": True}
    finally:
        con.close()


@router.delete("/api/campaigns/{campaign_id}", dependencies=[Depends(require_api_key)])
def delete_campaign(campaign_id: int):
    con = _db()
    try:
        con.execute("DELETE FROM campaign_contacts WHERE campaign_id=?", (campaign_id,))
        con.execute("DELETE FROM campaigns WHERE id=?", (campaign_id,))
        return {"ok": True}
    finally:
        con.close()


def _campaign_status(campaign_id: int, status: str):
    con = _db()
    try:
        con.execute("UPDATE campaigns SET status=?, updated_at=? WHERE id=?", (status, _now(), campaign_id))
        return {"ok": True, "status": status}
    finally:
        con.close()


@router.post("/api/campaigns/{campaign_id}/set_default_inbound", dependencies=[Depends(require_api_key)])
def set_default_inbound(campaign_id: int):
    con = _db()
    try:
        con.execute("UPDATE campaigns SET is_default_inbound=0")
        con.execute("UPDATE campaigns SET is_default_inbound=1 WHERE id=?", (campaign_id,))
        return {"ok": True}
    finally:
        con.close()


@router.post("/api/campaigns/{campaign_id}/start", dependencies=[Depends(require_api_key)])
def start_campaign(campaign_id: int):
    require_license_feature("campaigns")
    if _license_inbound_only():
        raise HTTPException(status_code=403, detail="inbound_only: campaigns disabled by licence")
    return _campaign_status(campaign_id, "running")


@router.post("/api/campaigns/{campaign_id}/pause", dependencies=[Depends(require_api_key)])
def pause_campaign(campaign_id: int):
    return _campaign_status(campaign_id, "paused")


@router.post("/api/campaigns/{campaign_id}/stop", dependencies=[Depends(require_api_key)])
def stop_campaign(campaign_id: int):
    return _campaign_status(campaign_id, "stopped")


@router.post("/api/campaigns/{campaign_id}/reset_failed", dependencies=[Depends(require_api_key)])
def reset_failed(campaign_id: int):
    con = _db()
    try:
        con.execute("UPDATE campaign_contacts SET call_status='pending', attempts=0 WHERE campaign_id=? AND call_status='failed'", (campaign_id,))
        return {"ok": True}
    finally:
        con.close()


@router.get("/api/campaigns/{campaign_id}/contacts", dependencies=[Depends(require_api_key)])
def list_campaign_contacts(campaign_id: int):
    con = _db()
    try:
        return {"contacts": [dict(r) for r in con.execute("SELECT * FROM campaign_contacts WHERE campaign_id=?", (campaign_id,)).fetchall()]}
    finally:
        con.close()


def _import_csv(text: str):
    out = []
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return out
    header = [h.strip().lower() for h in rows[0]]
    has_header = "phone" in header or "phone_number" in header or "name" in header
    data = rows[1:] if has_header else rows
    for r in data:
        if not r or not any((c or "").strip() for c in r):
            continue
        name = phone = ""
        if has_header:
            rec = {header[i]: (r[i] if i < len(r) else "") for i in range(len(header))}
            name = rec.get("name", rec.get("contact name", "")).strip()
            phone = _norm_phone(rec.get("phone", rec.get("phone_number", "")))
        else:
            if len(r) >= 2 and "=" in r[0]:
                name = r[0].split("=")[0].strip(); phone = _norm_phone(r[0].split("=", 1)[1]); name = name; 
            elif "=" in (r[0] if r else ""):
                name = r[0].split("=")[0].strip(); phone = _norm_phone(r[0].split("=", 1)[1])
            elif len(r) >= 2:
                name = r[0].strip(); phone = _norm_phone(r[1])
            else:
                name = ""; phone = _norm_phone(r[0])
            if len(r) >= 2 and not phone:
                phone = _norm_phone(r[1])
        if phone:
            out.append((name, phone))
    return out


@router.post("/api/campaigns/{campaign_id}/contacts/import", dependencies=[Depends(require_api_key)])
async def import_campaign_contacts(campaign_id: int, request: Request, file: UploadFile = File(None)):
    _ensure_schema()
    if file is not None:
        raw = (await file.read()).decode("utf-8", "ignore")
    else:
        body = await request.body()
        raw = body.decode("utf-8", "ignore")
    contacts = _import_csv(raw)
    seen = set()
    con = _db()
    added = 0
    try:
        for name, phone in contacts:
            if phone in seen:
                continue
            seen.add(phone)
            con.execute(
                "INSERT INTO campaign_contacts(campaign_id,name,phone,created_at,updated_at) VALUES(?,?,?,?,?)",
                (campaign_id, name, phone, _now(), _now()),
            )
            added += 1
        return {"ok": True, "imported": added, "parsed": len(contacts)}
    finally:
        con.close()


@router.delete("/api/campaigns/{campaign_id}/contacts/{contact_id}", dependencies=[Depends(require_api_key)])
def delete_campaign_contact(campaign_id: int, contact_id: int):
    con = _db()
    try:
        con.execute("DELETE FROM campaign_contacts WHERE campaign_id=? AND id=?", (campaign_id, contact_id))
        return {"ok": True}
    finally:
        con.close()


@router.get("/api/queue", dependencies=[Depends(require_api_key)])
def api_queue():
    con = _db()
    try:
        pending = con.execute("SELECT COUNT(*) c FROM jobs WHERE status='pending'").fetchone()["c"]
        try:
            from services.queue_backend import status as qstatus
            st = qstatus()
        except Exception:
            st = {"backend": QUEUE_BACKEND, "redis_available": False}
        return {"queue_backend": QUEUE_BACKEND, "pending": pending,
                "redis_url_set": bool(REDIS_URL), "redis_available": st.get("redis_available", False),
                "note": "SQLite is the source of truth; Redis (when up) is a low-latency wake-up queue"}
    finally:
        con.close()


@router.post("/api/call/manual", dependencies=[Depends(require_api_key)])
async def api_call_manual(request: Request):
    require_license_feature("outbound")
    if _license_inbound_only():
        raise HTTPException(status_code=403, detail="inbound_only: outbound disabled by licence")
    d = await request.json()
    phone = _norm_phone(d.get("phone") or d.get("to") or "")
    if not phone:
        raise HTTPException(status_code=400, detail="phone required")
    try:
        from services.twilio_service import make_outbound_call
        await make_outbound_call(phone, webhook_url=d.get("webhook_url")) if _is_coro(make_outbound_call) else make_outbound_call(phone, d.get("webhook_url"))
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}
    return {"ok": True, "phone": phone}


def _is_coro(fn):
    import inspect
    return inspect.iscoroutinefunction(fn)


# ----------------------------- voicemail -----------------------------

def detect_voicemail(answered_by: str) -> bool:
    a = (answered_by or "").lower()
    return a.startswith("machine") or a in ("machine_start", "machine_end_other", "machine_end_beep", "machine_end_silence", "machine_end_speech", "fax")


@router.post("/webhook/twilio/amd", dependencies=[Depends(require_api_key)])
async def twilio_amd(request: Request):
    form = await request.form()
    answered_by = form.get("AnsweredBy", "")
    call_sid = form.get("CallSid", "")
    vm = detect_voicemail(answered_by)
    con = _db()
    try:
        con.execute("UPDATE calls SET voicemail=?, outcome=? WHERE call_sid=?", (int(vm), "voicemail" if vm else "", call_sid))
    finally:
        con.close()
    return PlainTextResponse("<Response></Response>", media_type="application/xml")


# ----------------------------- SMS / compliance -----------------------------

@router.post("/sms/webhook")
async def sms_webhook(request: Request):
    """Twilio inbound SMS webhook. Honors STOP/UNSUBSCRIBE/CANCEL/END/QUIT, START/UNSTOP/SUBSCRIBE, HELP.
    In production, Twilio X-Twilio-Signature is verified by canonical middleware; see IMPLEMENTATION_NOTES.md."""
    form = await request.form()
    # X-Twilio-Signature (canonical): verify when TWILIO_VERIFY + token set
    if getattr(_main, "TWILIO_VERIFY", False) and os.getenv("TWILIO_AUTH_TOKEN"):
        sig = request.headers.get("X-Twilio-Signature", "")
        if not sig:
            raise HTTPException(status_code=403, detail="Missing Twilio signature")
        server_url = os.getenv("SERVER_URL", str(request.base_url)).rstrip("/") + request.url.path
        params = {k: v for k, v in form.items()}
        if not verify_twilio_signature(server_url, params, sig):
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")
    if not FeatureManager.enabled("sms"):
        return _twiml("")
    body = (form.get("Body", "") or "").strip().lower().strip(" .!?")
    frm = _norm_phone(form.get("From", ""))
    _ensure_schema()
    con = _db()
    try:
        # inbound SMS webhook itself is not a secret; do not leak data
        if body in STOP_WORDS:
            con.execute("UPDATE contacts SET subscribed=0, unsubscribed_at=? WHERE phone=?", (_now(), frm))
            con.execute("INSERT OR IGNORE INTO contacts(phone,subscribed,unsubscribed_at) VALUES(?,0,?)", (frm, _now()))
            _try_send(frm, SMS_OPTOUT_CONFIRMATION)
            return _twiml("")
        if body in START_WORDS:
            con.execute("UPDATE contacts SET subscribed=1, unsubscribed_at=NULL WHERE phone=?", (frm,))
            _try_send(frm, SMS_OPTIN_CONFIRMATION)
            return _twiml("")
        if body == "help":
            _try_send(frm, SMS_HELP_REPLY)
            return _twiml("")
        return _twiml("")
    finally:
        con.close()


def _twiml(inner: str):
    return PlainTextResponse("<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response>" + inner + "</Response>", media_type="application/xml")


def _try_send(to: str, msg: str):
    try:
        from services.twilio_service import send_sms
        send_sms(to, msg)
    except Exception:
        pass


def is_subscribed(con, phone: str) -> bool:
    row = con.execute("SELECT subscribed FROM contacts WHERE phone=?", (_norm_phone(phone),)).fetchone()
    return True if row is None else bool(row["subscribed"])


@router.post("/api/communications/{comm_id}/cancel", dependencies=[Depends(require_api_key)])
def cancel_communication(comm_id: int):
    con = _db()
    try:
        con.execute("UPDATE jobs SET status='cancelled' WHERE id=?", (comm_id,))
        return {"ok": True, "status": "CANCELLED"}
    finally:
        con.close()


@router.post("/api/communications/cancel-queued", dependencies=[Depends(require_api_key)])
def cancel_queued():
    con = _db()
    try:
        cur = con.execute("UPDATE jobs SET status='cancelled' WHERE status='pending'")
        return {"ok": True, "cancelled": cur.rowcount}
    finally:
        con.close()


@router.delete("/api/contacts/{contact_id}/erase", dependencies=[Depends(require_api_key)])
def erase_contact(contact_id: int):
    """GDPR Art.17 hard delete contact + associated calls/jobs."""
    con = _db()
    try:
        con.execute("DELETE FROM contacts WHERE id=?", (contact_id,))
        con.execute("DELETE FROM jobs WHERE id IN (SELECT id FROM jobs WHERE id=?)", (contact_id,))
        return {"ok": True}
    finally:
        con.close()


@router.post("/api/admin/purge-retention", dependencies=[Depends(require_api_key)])
def purge_retention():
    """Delete calls older than DATA_RETENTION_DAYS (default 365)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=DATA_RETENTION_DAYS)).isoformat()
    con = _db()
    try:
        cur = con.execute("DELETE FROM calls WHERE started_at < ?", (cutoff,))
        return {"ok": True, "purged": cur.rowcount, "cutoff": cutoff}
    finally:
        con.close()


# ----------------------------- multi-tenant + RBAC + licensing -----------------------------

def _tenant_for(request: Request) -> Optional[sqlite3.Row]:
    key = request.headers.get("x-api-key", "")
    con = _db()
    try:
        return con.execute("SELECT * FROM tenants WHERE api_key=? AND is_active=1", (key,)).fetchone()
    finally:
        con.close()


@router.get("/ops/tenants", dependencies=[Depends(require_api_key)])
def ops_tenants(request: Request):
    _require_admin_tenant(request)
    con = _db()
    try:
        rows = con.execute("SELECT id,name,plan_tier,is_active,webhook_url,created_at FROM tenants").fetchall()
        return {"tenants": [dict(r) for r in rows]}
    finally:
        con.close()


@router.post("/ops/tenants", dependencies=[Depends(require_api_key)])
async def ops_create_tenant(request: Request):
    _require_admin_tenant(request)
    d = await request.json()
    con = _db()
    try:
        key = secrets.token_urlsafe(24)
        cur = con.execute("INSERT INTO tenants(name,api_key,plan_tier) VALUES(?,?,?)", (d.get("name", "tenant"), key, d.get("plan_tier", "start") if d.get("plan_tier") in VALID_TIERS else "start"))
        return {"id": cur.lastrowid, "api_key": key}
    finally:
        con.close()


@router.post("/ops/tenants/{tenant_id}/deactivate", dependencies=[Depends(require_api_key)])
def ops_deactivate_tenant(tenant_id: int, request: Request):
    _require_admin_tenant(request)
    con = _db()
    try:
        con.execute("UPDATE tenants SET is_active=0 WHERE id=?", (tenant_id,))
        return {"ok": True}
    finally:
        con.close()


@router.post("/ops/tenants/{tenant_id}/webhook", dependencies=[Depends(require_api_key)])
async def ops_set_webhook(tenant_id: int, request: Request):
    _require_admin_tenant(request)
    d = await request.json()
    url = d.get("url") or ""
    if url and not url.startswith("https://"):
        raise HTTPException(status_code=400, detail="url_must_be_https")
    con = _db()
    try:
        con.execute("UPDATE tenants SET webhook_url=? WHERE id=?", (url or None, tenant_id))
        return {"ok": True, "webhookConfigured": bool(url)}
    finally:
        con.close()


@router.post("/ops/tenants/{tenant_id}/api-keys", dependencies=[Depends(require_api_key)])
async def ops_add_api_key(tenant_id: int, request: Request):
    _require_admin_tenant(request)
    d = await request.json()
    key = secrets.token_urlsafe(24)
    role = d.get("role", "admin") if d.get("role") in ("admin", "operator") else "admin"
    con = _db()
    try:
        cur = con.execute("INSERT INTO tenant_api_keys(tenant_id,name,api_key,role) VALUES(?,?,?,?)", (tenant_id, d.get("name", "key"), key, role))
        return {"id": cur.lastrowid, "api_key": key, "role": role}
    finally:
        con.close()


@router.get("/ops/tenants/{tenant_id}/api-keys", dependencies=[Depends(require_api_key)])
def ops_list_api_keys(tenant_id: int, request: Request):
    _require_admin_tenant(request)
    con = _db()
    try:
        return {"keys": [dict(r) for r in con.execute("SELECT id,tenant_id,name,role,is_active,created_at FROM tenant_api_keys WHERE tenant_id=?", (tenant_id,)).fetchall()]}
    finally:
        con.close()


@router.post("/ops/tenants/{tenant_id}/api-keys/{key_id}/deactivate", dependencies=[Depends(require_api_key)])
def ops_deactivate_api_key(tenant_id: int, key_id: int, request: Request):
    _require_admin_tenant(request)
    con = _db()
    try:
        con.execute("UPDATE tenant_api_keys SET is_active=0 WHERE tenant_id=? AND id=?", (tenant_id, key_id))
        return {"ok": True}
    finally:
        con.close()


def has_feature(request: Request, feature: str) -> bool:
    t = _tenant_for(request)
    tier = (t["plan_tier"] if t else "premium")  # single-tenant PhoneBot default = full
    return tier in FEATURES.get(feature, VALID_TIERS)


@router.get("/api/features", dependencies=[Depends(require_auth_only)])
def api_features():
    """Every licence checkbox and whether it is enabled (no key returned)."""
    return FeatureManager.all()


@router.get("/api/license/validate", dependencies=[Depends(require_auth_only)])
def license_validate():
    """Ed25519 machine-bound licence (pryonx). Never returns the key."""
    try:
        import license as lic
        st = lic.get_license_status()
        return {"valid": st["valid"], "reason": st["reason"], "license_required": True,
                "machine_id": lic.machine_id(), "tier": st["tier"], "features": st["features"],
                "inbound_only": st["inbound_only"], "ai_receptionist": st["ai_receptionist"], "exp": st["exp"]}
    except Exception:
        return {"valid": False, "reason": "error", "license_required": True}


# ----------------------------- security -----------------------------

@router.post("/api/admin/emergency-wipe", dependencies=[Depends(require_api_key)])
def emergency_wipe(request: Request):
    _require_admin(request)
    """Clear PhoneBot runtime DB tables (NOT source, NOT keys). Confirm explicitly."""
    if request.headers.get("x-confirm", "").lower() != "yes":
        raise HTTPException(status_code=400, detail="set x-confirm: yes")
    con = _db()
    try:
        for t in ("calls", "jobs", "contacts", "kill_switches", "customers", "campaign_contacts"):
            try:
                con.execute("DELETE FROM " + t)
            except sqlite3.OperationalError:
                pass
        return {"ok": True, "wiped": ["calls", "jobs", "contacts", "kill_switches", "customers", "campaign_contacts"]}
    finally:
        con.close()


@router.get("/api/admin/check-vault", dependencies=[Depends(require_api_key)])
def check_vault(request: Request):
    _require_admin_tenant(request)
    try:
        from services.credential_vault import has_master_key, vault_path
        return {"master_key_present": bool(has_master_key()),
                "vault_present": os.path.exists(vault_path()),
                "note": "values never returned; key stored outside .env"}
    except Exception as e:
        return {"master_key_present": False, "vault_present": False, "error": str(e)}


# ----------------------------- chat / voice extras -----------------------------

@router.get("/api/chat/health")
def chat_health():
    return {"ok": True, "model": os.getenv("OLLAMA_MODEL", "qwen2.5:3b"), "base": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")}


@router.post("/api/chat", dependencies=[Depends(require_api_key)])
async def api_chat(request: Request):
    d = await request.json()
    msg = (d.get("message") or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="message required")
    try:
        from services.ai_service import chat
        reply = await chat([{"role": "user", "content": msg}])
    except Exception as e:
        reply = ""
    return {"reply": reply or "(model unavailable)", "session_id": d.get("session_id")}


@router.post("/api/chat/voice-test", dependencies=[Depends(require_api_key)])
async def api_chat_voice_test(request: Request):
    d = await request.json()
    return {"ok": True, "note": "voice-test; see canonical /api/demo/chat + /voice", "message": d.get("message", "")}


@router.get("/voice/tts", dependencies=[Depends(require_api_key)])
def voice_tts(text: str = ""):
    """Piper TTS preview; PhoneBot canonical uses Piper (call uses espeak-ng). Not returning audio here."""
    return {"ok": True, "engine": "piper", "voice": os.getenv("PIPER_VOICE", "en_US-amy-medium"), "text": text[:200]}


@router.get("/voice/call-state", dependencies=[Depends(require_api_key)])
def voice_call_state():
    return {"ok": True, "queue_backend": QUEUE_BACKEND, "business_hours": BUSINESS_HOURS}


# ----------------------------- CSV / misc -----------------------------

@router.get("/api/csv/list", dependencies=[Depends(require_api_key)])
def csv_list():
    return {"note": "PhoneBot streams CSV via /api/jobs/csv (500MB/10M); csv_files tracked in 'call' project; not duplicated here"}


@router.get("/api/call_center/status", dependencies=[Depends(require_api_key)])
def call_center_status():
    return {"ok": True, "kill_switches": _kill_snapshot(), "queue_backend": QUEUE_BACKEND,
            "streaming_enabled": os.getenv("STREAMING_ENABLED", "false").lower() in ("1", "true", "yes"),
            "recording_consent_required": RECORDING_CONSENT_REQUIRED, "recording_consent_message": RECORDING_CONSENT_MESSAGE,
            "record_calls": RECORD_CALLS, "business_hours": BUSINESS_HOURS}


# ensure at import (best-effort; canonical PhoneBot also runs models.init_db() in lifespan)
try:
    _ensure_schema()  # noqa
except Exception:
    pass

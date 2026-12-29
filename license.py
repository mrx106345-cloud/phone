#!/usr/bin/env python3
"""PhoneBot Ed25519 machine-bound license module (pryonx).

ONE license key per MACHINE ID. The signed payload's `machine` MUST equal the
local `machine_id()`. If the machine id changes, verification returns
"wrong-machine" and protected APIs return 403. No `PHONEBOT_DEV_LICENSE`, no
`ENVIRONMENT!=production` bypass in production, no shared HMAC secret shipped.

Format: PHONE-XXXX-XXXX-... = base32(4-byte sig_len BE || Ed25519 sig || canonical-json payload)
Payload (canonical json, sorted keys, UTF-8, signed):
  kid,id,serial,nonce, format="phonebot-license-v1", prod="phonebot", iss="pryonx",
  aud="pryonx/phonebot", ver=1, machine=<machine_id>, sub=<customer>,
  iat,nbf,exp (ISO8601 UTC), duration, tier, features=[...], inbound_only,
  ai_receptionist, revoke, mode
Machine id: sha256(Windows MachineGuid | CPU | first fixed disk serial | ...) -> hex.
`license_pub.pem` PUBLIC embedded in app; `license_priv.pem` PRIVATE only in
pryonx keygen, NEVER shipped/packaged. `keygen` not part of the product.

Feature gating `has_feature()`. `GRACE_DAYS=0`. `verify()` -> {ok,reason,payload,features}.
"""
import os
import sys
import json
import time
import uuid
import base64
import hashlib
import logging
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths

logger = logging.getLogger("phonebot.license")

PROD = "phonebot"
ISSUER = "pryonx"
AUDIENCE = "pryonx/phonebot"
FORMAT = "phonebot-license-v1"
GRACE_DAYS = int(os.getenv("PHONEBOT_LICENSE_GRACE_DAYS", "0"))  # production default 0
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"  # RFC4648 base32

# Every feature has a dedicated checkbox in the pryonx licence generator. Default OFF.
FEATURES = (
    "inbound_only", "ai_receptionist", "outbound", "sms", "campaigns", "voicemail",
    "streaming", "recording", "escalation", "kill_switch", "faq", "offline_ai",
    "hindi", "webhooks", "multi_tenant", "disposition_reports", "customers",
    "csv_bulk", "dashboard", "admin", "setup", "api", "cloud_ai_optional",
)
# core API is always on; `inbound_only`/`ai_receptionist` are restrictive checkboxes, not feature grants.


def _b32(data: bytes) -> str:
    return base64.b32encode(data).decode("ascii").rstrip("=")


def _b32dec(s: str) -> bytes:
    pad = (-len(s)) % 8
    return base64.b32decode(s + "=" * pad)


def machine_id() -> str:
    """Stable unique per-machine id (read-only; no raw MachineGuid/serial returned)."""
    parts = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
            parts.append(str(winreg.QueryValueEx(k, "MachineGuid")[0]))
    except Exception:
        parts.append(str(uuid.getnode()))
    try:
        import subprocess, platform
        if platform.system() == "Windows":
            for cmd in (["wmic", "cpu", "get", "ProcessorId"],
                        ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).ProcessorId"]):
                try:
                    out = subprocess.check_output(cmd, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    val = "".join(out.split())
                    if val and "ProcessorId" not in val:
                        parts.append(val); break
                except Exception:
                    pass
        parts.append(platform.processor() or "")
    except Exception:
        pass
    try:
        import string, ctypes
        import ctypes.wintypes as wt
        for d in string.ascii_uppercase:
            p = d + ":\\"
            if os.path.exists(p):
                serial = wt.DWORD()
                _k32 = ctypes.windll.kernel32
                try:
                    _k32.GetVolumeInformationW.argtypes = [wt.LPCWSTR, wt.LPWSTR, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(wt.DWORD), ctypes.POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD]
                    _k32.GetVolumeInformationW.restype = wt.BOOL
                except Exception:
                    pass
                # FIXED 8-arg call: NULL for name buffers, NOT sizeof(serial), NOT 9 args.
                _k32.GetVolumeInformationW(p, None, 0, ctypes.byref(serial), None, None, None, 0)
                if serial.value:
                    parts.append(f"{serial.value:08X}")
                break
    except Exception:
        pass
    try:
        parts.append(os.environ.get("COMPUTERNAME", ""))
    except Exception:
        pass
    raw = "|".join(p for p in parts if p) or "generic"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def machine_hash() -> str:
    """Backwards-compatible name; returns full machine_id hex."""
    return machine_id()


def _public_key_path():
    return os.path.join(paths.resource_root(), "vendor", "license_pub.pem")


def _private_key_path():
    # keygen-only; never present in shipped product
    return os.path.join(paths.install_root(), "keygen", "license_priv.pem")


def _load_public_key():
    from cryptography.hazmat.primitives import serialization
    p = _public_key_path()
    if not os.path.exists(p):
        return None
    with open(p, "rb") as f:
        return serialization.load_pem_public_key(f.read())


def _sign(payload: bytes) -> bytes:
    """Sign with Ed25519 private key (pryonx keygen ONLY; not in product)."""
    from cryptography.hazmat.primitives import serialization
    p = os.getenv("PHONEBOT_KEYGEN_PRIV") or _private_key_path()
    if not os.path.exists(p):
        alt = os.path.join(os.getcwd(), "keygen", "license_priv.pem")
        if os.path.exists(alt):
            p = alt
        else:
            raise RuntimeError("No license private key (keygen/license_priv.pem)")
    with open(p, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not isinstance(key, Ed25519PrivateKey):
        raise RuntimeError("License key must be Ed25519")
    return key.sign(payload)


def _verify(payload: bytes, sig: bytes) -> bool:
    pub = _load_public_key()
    if pub is None:
        return False
    try:
        pub.verify(sig, payload)
        return True
    except Exception:
        return False


def _canon(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")


def _parse_key(license_key: str):
    if not license_key:
        return None, None
    raw = license_key.strip()
    if raw.upper().startswith("PHONE-"):
        raw = raw[6:]
    body = "".join(raw.split("-")).replace(" ", "")
    try:
        blob = _b32dec(body.upper())
    except Exception:
        return None, None
    if len(blob) < 6:
        return None, None
    sig_len = int.from_bytes(blob[:4], "big")
    if sig_len <= 0 or sig_len > 256 or len(blob) < 4 + sig_len + 1:
        return None, None
    sig = blob[4:4 + sig_len]
    try:
        payload = json.loads(blob[4 + sig_len:].decode("utf-8"))
    except Exception:
        return None, None
    if not isinstance(payload, dict):
        return None, None
    return payload, sig


def format_key(payload: dict, sig: bytes) -> str:
    blob = len(sig).to_bytes(4, "big") + sig + _canon(payload)
    body = _b32(blob)
    groups = [body[i:i + 4] for i in range(0, len(body), 4)]
    return "PHONE-" + "-".join(groups)


def _parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def has_feature(name: str, payload: dict = None, license_key: str = None) -> bool:
    """Dedicated checkbox per feature. Unknown feature => False. Not just UI."""
    if payload is None:
        res = verify(license_key)
        if not res.get("ok"):
            return False
        payload = res.get("payload") or {}
    feats = payload.get("features", []) or []
    if isinstance(feats, str):
        feats = [f.strip() for f in feats.split(",") if f.strip()]
    return name in feats or name in payload.get("features_map", {}).keys()


def feature_required(name: str, license_key: str = None) -> bool:
    return has_feature(name, license_key=license_key)


def verify(license_key: str = None) -> dict:
    """Full verify. Returns {ok, reason, payload, features}. Never raises."""
    try:
        license_key = license_key or os.getenv("LICENSE_KEY", "")
        production = os.getenv("ENVIRONMENT", "development").lower() == "production"
        # NO PHONEBOT_DEV_LICENSE. NO `ENVIRONMENT!=production` bypass in production.
        if not license_key:
            return {"ok": False, "reason": "missing", "payload": None, "features": []}
        payload, sig = _parse_key(license_key)
        if payload is None:
            return {"ok": False, "reason": "malformed", "payload": None, "features": []}
        if not _verify(_canon(payload), sig):
            return {"ok": False, "reason": "bad-signature", "payload": payload, "features": []}
        if payload.get("format") not in (FORMAT, None):
            return {"ok": False, "reason": "bad-format", "payload": payload, "features": []}
        if payload.get("prod") not in (PROD, None):
            return {"ok": False, "reason": "wrong-product", "payload": payload, "features": []}
        if payload.get("iss") not in (ISSUER, None):
            return {"ok": False, "reason": "wrong-issuer", "payload": payload, "features": []}
        if payload.get("aud") not in (AUDIENCE, None):
            return {"ok": False, "reason": "wrong-audience", "payload": payload, "features": []}
        if payload.get("revoke"):
            return {"ok": False, "reason": "revoked", "payload": payload, "features": []}
        # ONE key per machine id; machine id change => wrong-machine
        machine = payload.get("machine", "")
        if not machine or machine != machine_id():
            return {"ok": False, "reason": "wrong-machine", "payload": payload, "features": []}
        now = datetime.now(timezone.utc)
        nbf = _parse_ts(payload.get("nbf") or payload.get("not_before"))
        if nbf and now < nbf:
            return {"ok": False, "reason": "not-yet-valid", "payload": payload, "features": []}
        exp = _parse_ts(payload.get("exp"))
        if exp is None and payload.get("duration"):
            base = _parse_ts(payload.get("iat") or payload.get("issued_at")) or now
            exp = base
        if exp is None:
            return {"ok": False, "reason": "no-expiry", "payload": payload, "features": []}
        grace = timedelta(days=GRACE_DAYS)
        if now > exp + grace:
            return {"ok": False, "reason": "expired", "payload": payload, "features": []}
        in_grace = now > exp
        feats = payload.get("features", []) or []
        if isinstance(feats, str):
            feats = [f.strip() for f in feats.split(",") if f.strip()]
        return {"ok": True, "reason": "grace" if in_grace else "valid", "payload": payload, "features": feats}
    except Exception as e:
        return {"ok": False, "reason": "error", "payload": None, "features": []}


def get_license_status() -> dict:
    r = verify()
    p = r.get("payload") or {}
    return {"valid": r["ok"], "reason": r["reason"], "tier": p.get("tier", "unknown"),
            "features": r.get("features", []), "inbound_only": bool(p.get("inbound_only")),
            "ai_receptionist": bool(p.get("ai_receptionist")), "machine": p.get("machine"),
            "exp": p.get("exp"), "license_required": True}


def make_license(machine: str = None, days: int = 365, months: int = 0, years: int = 0,
                 tier: str = "standard", key_id: str = None, customer: str = "",
                 features=None, inbound_only: bool = False, ai_receptionist: bool = False,
                 not_before=None, kid: str = "pryonx1", serial: str = None, revoke: bool = False) -> str:
    """Create a machine-bound key (pryonx keygen ONLY; needs keygen/license_priv.pem)."""
    machine = machine or machine_id()
    iat = datetime.now(timezone.utc)
    nbf = _parse_ts(not_before) or iat
    # Duration is exclusive: years > months > days (avoids 30d default stacking).
    if years:
        exp = nbf + timedelta(days=365 * years)
    elif months:
        exp = nbf + timedelta(days=30 * months)
    else:
        exp = nbf + timedelta(days=days)
    if isinstance(features, str):
        features = [f.strip() for f in features.split(",") if f.strip()]
    features = list(features or [])
    payload = {
        "kid": kid, "id": key_id or uuid.uuid4().hex[:12], "serial": serial or uuid.uuid4().hex[:12],
        "nonce": uuid.uuid4().hex, "format": FORMAT, "prod": PROD, "iss": ISSUER, "aud": AUDIENCE, "ver": 1,
        "machine": machine, "sub": customer, "iat": iat.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nbf": nbf.strftime("%Y-%m-%dT%H:%M:%SZ"), "exp": exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration": {"days": days, "months": months, "years": years}, "tier": tier,
        "features": features, "inbound_only": bool(inbound_only), "ai_receptionist": bool(ai_receptionist),
        "revoke": bool(revoke), "mode": "offline",
    }
    sig = _sign(_canon(payload))
    return format_key(payload, sig)


def ensure_license_or_exit():
    res = verify()
    if res["ok"]:
        if res["reason"] == "grace":
            logger.warning("LICENSE IN GRACE PERIOD - renew soon")
        return res
    logger.error(f"LICENSE INVALID: {res['reason']}")
    if paths.is_frozen() or os.getenv("ENVIRONMENT", "").lower() == "production":
        raise SystemExit(f"License invalid ({res['reason']}). Provide a valid machine-bound license key from pryonx.")
    return res


def inbound_only(license_key: str = None) -> bool:
    res = verify(license_key)
    return bool(res.get("ok") and (res.get("payload") or {}).get("inbound_only"))


def ai_receptionist(license_key: str = None) -> bool:
    res = verify(license_key)
    return bool(res.get("ok") and (res.get("payload") or {}).get("ai_receptionist"))

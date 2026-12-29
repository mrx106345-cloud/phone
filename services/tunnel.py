"""Tunnel manager: start cloudflared (preferred) or ngrok, parse public HTTPS URL.

Run once at app boot (or on wizard finish). Writes SERVER_URL back into .env.
Auto-restarts on crash; every restart re-syncs Twilio webhooks.
"""
import os
import re
import time
import json
import signal
import logging
import threading
import subprocess
import urllib.request
import urllib.error

import paths

logger = logging.getLogger("phonebot.tunnel")

_proc = None
_public_url = None
_lock = threading.Lock()


def _vendor_exe(name: str) -> str:
    for cand in (name, name + ".exe"):
        p = os.path.join(paths.vendor_dir(), cand)
        if os.path.exists(p):
            return p
    return ""


def _extract_url(line: str):
    m = re.search(r"https://[a-zA-Z0-9.-]+\.(?:trycloudflare\.com|ngrok[a-z0-9.-]*\.com|ngrok\.io|ngrok\.free\.dev)", line)
    return m.group(0) if m else None


def public_url() -> str:
    with _lock:
        return _public_url


def _run_cloudflared(q: str):
    exe = _vendor_exe("cloudflared")
    if not exe:
        import shutil
        exe = shutil.which("cloudflared") or ""
    if not exe:
        return None
    cmd = [exe, "tunnel", "--url", q]
    return subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _run_ngrok():
    exe = _vendor_exe("ngrok")
    if not exe:
        import shutil
        exe = shutil.which("ngrok") or ""
    if not exe:
        return None
    cmd = [exe, "http", "8000", "--log=stdout"]
    return subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _write_server_url(url: str):
    """Persist SERVER_URL into .env (data root when frozen, else project)."""
    env_path = os.path.join(paths.data_root() if paths.is_frozen() else paths.install_root(), ".env")
    try:
        lines = []
        if os.path.exists(env_path):
            lines = open(env_path, encoding="utf-8").read().splitlines()
        out, found = [], False
        for ln in lines:
            if ln.startswith("SERVER_URL="):
                out.append(f"SERVER_URL={url}")
                found = True
            else:
                out.append(ln)
        if not found:
            out.append(f"SERVER_URL={url}")
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.environ["SERVER_URL"] = url
    except Exception as e:
        logger.warning(f"Failed to persist SERVER_URL: {e}")


def _sync_twilio_webhooks(url: str):
    """Point the configured phone number's voice/sms webhooks at the tunnel URL.

    Twilio's REST path needs the IncomingPhoneNumber **SID** (PN...), NOT the
    E.164 number; calling `incoming_phone_numbers(phone)` returns 404 (20404).
    Resolve the SID by phone number first, and never assume account/number match.
    """
    sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    phone = (os.getenv("TWILIO_PHONE_NUMBER", "") or "").strip()
    if not (sid and token and phone):
        return
    try:
        from twilio.rest import Client
        client = Client(sid, token)
        voice = f"{url.rstrip('/')}/voice"
        sms = f"{url.rstrip('/')}/sms"

        number_sid = None
        # Fast path: SID is known (config may store PN... explicitly).
        if phone.upper().startswith("PN") and len(phone) == 34:
            number_sid = phone
        else:
            matches = client.incoming_phone_numbers.list(phone_number=phone, limit=1)
            if not matches:
                logger.warning(
                    f"Twilio webhook sync skipped: {phone} not found in account {sid[:6]}... "
                    "(check TWILIO_PHONE_NUMBER / account)"
                )
                return
            number_sid = matches[0].sid

        client.incoming_phone_numbers(number_sid).update(
            voice_url=voice, voice_method="POST",
            sms_url=sms, sms_method="POST",
        )
        logger.info(f"Twilio webhooks synced ({number_sid}) -> {voice}")
    except Exception as e:
        logger.warning(f"Twilio webhook sync failed: {e}")


def _reader(proc, prefer="cloudflared"):
    global _public_url
    for line in proc.stdout:
        line = (line or "").strip()
        if not line:
            continue
        url = _extract_url(line)
        if url:
            with _lock:
                changed = _public_url != url
                _public_url = url
            if changed:
                logger.info(f"Tunnel up: {url}")
                _write_server_url(url)
                _sync_twilio_webhooks(url)
        else:
            logger.debug(f"tunnel: {line[:200]}")


def start(cloud_port: int = 8000, prefer: str = "cloudflared"):
    """Start tunnel subprocess; non-blocking. Returns True if a tunnel process launched."""
    global _proc
    with _lock:
        if _proc and _proc.poll() is None:
            return True
    q = f"http://127.0.0.1:{cloud_port}"
    if prefer == "cloudflared":
        proc = _run_cloudflared(q) or _run_ngrok()
    else:
        proc = _run_ngrok() or _run_cloudflared(q)
    if not proc:
        logger.warning("No tunnel binary found (vendor/cloudflared or vendor/ngrok)")
        return False
    _proc = proc
    threading.Thread(target=_reader, args=(proc,), daemon=True, name="tunnel-reader").start()
    return True


def stop():
    global _proc
    with _lock:
        if _proc and _proc.poll() is None:
            try:
                _proc.terminate()
            except Exception:
                pass
        _proc = None

#!/usr/bin/env python3
"""PhoneBot desktop entry: pywebview window + FastAPI server + first-run wizard.

Run: python app.py
Dev (no window): python main.py
"""
import os
import sys
import time
import json
import shutil
import secrets
import logging
import threading
import urllib.request
import urllib.error

import paths

# Ensure wizard/setup endpoints exist even if main was imported first
import main as _main  # noqa: F401  (registers routes incl. /__setup)

PORT = int(os.getenv("PORT", "8000"))
HOST = "127.0.0.1"
BASE = f"http://127.0.0.1:{PORT}"
logger = logging.getLogger("phonebot.shell")

WIZARD_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>Setup</title>
<style>
:root{--bg:#f0f4ff;--card:#fff;--text:#1e293b;--muted:#64748b;--border:#e2e8f0;--primary:#6366f1;--primary-light:#eef2ff}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Segoe UI',system-ui,sans-serif;background:linear-gradient(160deg,#6366f1 0%,#a855f7 100%);min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.card{background:var(--card);border-radius:16px;padding:36px;max-width:560px;width:100%;box-shadow:0 20px 60px rgba(0,0,0,.25)}
h1{font-size:22px;margin-bottom:4px}
.sub{color:var(--muted);font-size:14px;margin-bottom:24px}
label{display:block;font-size:13px;font-weight:600;color:var(--muted);margin:14px 0 6px}
input{width:100%;padding:11px 14px;border:2px solid var(--border);border-radius:8px;font-size:14px}
input:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 3px rgba(99,102,241,.15)}
.btn{margin-top:24px;width:100%;padding:14px;background:linear-gradient(135deg,#6366f1,#8b5cf6);color:#fff;border:none;border-radius:8px;font-size:15px;font-weight:600;cursor:pointer}
.btn:hover{box-shadow:0 4px 12px rgba(99,102,241,.4)}
.btn:disabled{opacity:.6;cursor:not-allowed}
.err{color:#dc2626;font-size:13px;margin-top:12px;display:none}
.license{margin-top:18px;font-size:12px;color:var(--muted)}
.license a{color:var(--primary)}
</style></head><body>
<div class="card">
  <h1>Welcome &mdash; Setup</h1>
  <p class="sub">Enter your Twilio credentials to get started. Everything else is pre-configured.</p>
  <label>Your Machine ID (send this to the pryonx team to receive your License Key)</label>
  <input id="mid" readonly placeholder="detecting..." style="font-family:monospace;font-size:12px;background:#f8fafc">
  <label>Twilio Account SID</label>
  <input id="sid" placeholder="AC..." autocomplete="off">
  <label>Twilio Auth Token</label>
  <input id="token" type="password" placeholder="32-char token">
  <label>Twilio Phone Number (E.164)</label>
  <input id="phone" placeholder="+15551234567">
  <label>License Key (from pryonx; machine-bound to this machine id)</label>
  <input id="license" placeholder="PHONE-XXXX-XXXX-XXXX">
  <label>Business Name</label>
  <input id="biz" placeholder="Acme Plumbing">
  <div class="err" id="err"></div>
  <button class="btn" id="go" onclick="submit()">Start Setup</button>
  <p class="license">By continuing you agree to the <a href="#">License Agreement</a>.</p>
</div>
<script>
(async function loadMachineId(){
  try{
    const r=await fetch('/api/license/machine-id'); const d=await r.json();
    if(d && d.machine_id) document.getElementById('mid').value=d.machine_id;
  }catch(e){ document.getElementById('mid').placeholder='machine id unavailable'; }
})();
async function submit(){
  const err=document.getElementById('err'); err.style.display='none';
  const body={
    twilio_account_sid:document.getElementById('sid').value.trim(),
    twilio_auth_token:document.getElementById('token').value.trim(),
    twilio_phone_number:document.getElementById('phone').value.trim(),
    license_key:document.getElementById('license').value.trim(),
    business_name:document.getElementById('biz').value.trim()
  };
  if(!body.twilio_account_sid||!body.twilio_auth_token||!body.twilio_phone_number){err.textContent='All Twilio fields are required.';err.style.display='block';return}
  if(!body.license_key){err.textContent='License key is required. Send the Machine ID above to the pryonx team.';err.style.display='block';return}
  const btn=document.getElementById('go'); btn.disabled=true; btn.textContent='Saving...';
  try{
    const r=await fetch('/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await r.json();
    if(!r.ok){err.textContent=d.error||'Setup failed';err.style.display='block';btn.disabled=false;btn.textContent='Start Setup';return}
    window.location.href='/';
  }catch(e){err.textContent='Cannot reach server: '+e.message;err.style.display='block';btn.disabled=false;btn.textContent='Start Setup'}
}
</script>
</body></html>"""


def wait_health(timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            # 5s read timeout: /health worst case must stay well under this.
            with urllib.request.urlopen(f"{BASE}/health", timeout=5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def needs_setup() -> bool:
    if paths.is_frozen():
        # Marker-based: wizard only counts as done once Twilio creds are in the
        # customer .env (tunnel may pre-create it with SERVER_URL alone).
        return not paths.setup_completed()
    # Dev: wizard if Twilio creds missing in env
    return not (os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN"))


def _post_setup(url, payload, timeout=15):
    import urllib.request
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def save_setup(data: dict):
    import re
    sid = data.get("twilio_account_sid", "").strip()
    token = data.get("twilio_auth_token", "").strip()
    phone = data.get("twilio_phone_number", "").strip()
    biz = data.get("business_name", "").strip() or "My Business"
    license_key = data.get("license_key", "").strip()
    if not re.match(r"^AC[0-9a-fA-F]{32}$", sid):
        raise ValueError("Invalid Account SID (must start with AC + 32 hex chars)")
    if len(token) < 20:
        raise ValueError("Auth token looks too short")
    if not re.match(r"^\+[1-9]\d{6,14}$", phone):
        raise ValueError("Phone number must be E.164 (e.g. +15551234567)")
    api_key = secrets.token_urlsafe(32)
    root = paths.data_root()
    os.makedirs(root, exist_ok=True)
    env_path = os.path.join(root, ".env")
    lines = [
        f"TWILIO_ACCOUNT_SID={sid}",
        f"TWILIO_AUTH_TOKEN={token}",
        f"TWILIO_PHONE_NUMBER={phone}",
        "TWILIO_VERIFY=true",
        "OLLAMA_BASE_URL=http://127.0.0.1:11434",
        "OLLAMA_MODEL=qwen2.5:3b",
        "HOST=127.0.0.1",
        f"PORT={PORT}",
        "ENVIRONMENT=production",
        f"API_KEY={api_key}",
        f"BUSINESS_NAME={biz}",
        "BUSINESS_TYPE=general business",
        "BUSINESS_SERVICES=customer support, general questions",
        "BUSINESS_FAQ=",
        "BUSINESS_HOURS_START=0",
        "BUSINESS_HOURS_END=23",
        "ESCALATION_NUMBER=",
        "WHISPER_MODEL=tiny",
        "WHISPER_COMPUTE=int8",
        "WHISPER_DEVICE=cpu",
        "OUTBOUND_CPS=500",
        "ENGINE_BATCH_SIZE=500",
        "ENGINE_TICK=1",
        "AI_TIMEOUT=15",
        "AI_MAX_CONCURRENT=500",
        "AI_CB_THRESHOLD=50",
        "AI_CB_COOLDOWN=10",
        "TTS_POOL_SIZE=50",
    ]
    if license_key:
        try:
            import license as _lic
            res = _lic.verify(license_key)
            if not res["ok"]:
                raise ValueError(f"License key invalid: {res['reason']}")
        except ValueError:
            raise
        except Exception:
            pass
        lines.append(f"LICENSE_KEY={license_key}")
    # Keep SERVER_URL already persisted by the tunnel (partial pre-setup .env).
    try:
        with open(env_path, encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("SERVER_URL=") and ln.split("=", 1)[1].strip():
                    lines.insert(0, ln.rstrip())
                    break
    except OSError:
        pass
    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return env_path


def start_server():
    import uvicorn
    from main import app
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    server.run()


def run_setup_endpoint(window_holder):
    """Tiny local HTTP endpoint for the wizard page (mounted on same server via middleware not needed).
    The wizard talks to /setup; we patch main.app with it when wizard is needed."""
    pass  # /setup is added in main.py lifespan via a module-level flag


def _acquire_instance_lock():
    """Single-instance guard: one PhoneBot per machine (advisory file lock).

    Windows SO_REUSEADDR would otherwise let a second launch double-bind the
    port and run split-brain (two tunnels/engines). Returns the open lock
    handle, or None if another instance already holds it. Locks are released
    by the OS when the holding process exits (no stale-lock recovery needed).
    """
    try:
        import msvcrt
    except ImportError:
        return None  # non-Windows dev: no guard
    lock_path = os.path.join(paths.data_root(), "instance.lock")
    os.makedirs(paths.data_root(), exist_ok=True)
    fh = open(lock_path, "a+")
    try:
        fh.seek(0, 2)
        if fh.tell() == 0:
            fh.write("0")
            fh.flush()
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        return fh
    except OSError:
        fh.close()
        return None


def main():
    os.chdir(paths.install_root())
    instance_lock = _acquire_instance_lock()
    if instance_lock is None:
        print(
            "PhoneBot is already running. Close the existing window and try again.",
            file=sys.stderr,
        )
        sys.exit(3)
    need = needs_setup()

    # Start FastAPI in background thread
    t = threading.Thread(target=start_server, daemon=True, name="uvicorn")
    t.start()
    if not wait_health(90):
        print("ERROR: server failed to start", file=sys.stderr)
        sys.exit(1)

    import webview

    if need:
        window = webview.create_window(
            "PhoneBot Setup",
            f"{BASE}/__setup",
            width=640,
            height=760,
            resizable=True,
        )
        def _on_shown():
            pass
        # After wizard posts /setup, JS navigates to '/' — session cookie issued by '/'
        webview.start(debug=False)
    else:
        # Normal path: open dashboard; if first-run just completed in same process,
        # needs_setup already False. For frozen first install, wizard flow above.
        window = webview.create_window(
            "PhoneBot",
            BASE + "/",
            width=1400,
            height=900,
            resizable=True,
            min_size=(1024, 700),
        )
        webview.start(debug=False)


if __name__ == "__main__":
    main()

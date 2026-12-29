#!/usr/bin/env python3
"""
Central path resolution for PhoneBot.

Three roots:
- resource_root(): read-only bundled resources (static HTML, models).
    dev: project dir; frozen: PyInstaller _MEIPASS (extracted bundle).
- data_root(): writable per-user data (SQLite DB, generated FAQ audio).
    dev: project dir (backward compatible); frozen: %LOCALAPPDATA%\\PhoneBot.
- install_root(): directory of the installed app (where vendor/ lives).
    frozen: folder containing the .exe; dev: project dir.

Resolution order for bundled binaries/models (vendor first when installed):
  env override -> install_root()/vendor/... -> resource_root()/... -> legacy cwd paths.
"""
import os
import sys

PRODUCT_DIR = "PhoneBot"  # per-user data folder under %LOCALAPPDATA%


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_root() -> str:
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.getcwd()


def resource_root() -> str:
    meipass = getattr(sys, "_MEIPASS", None)
    if is_frozen() and meipass:
        return meipass
    return install_root()


def data_root() -> str:
    if is_frozen():
        base = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
        root = os.path.join(base, PRODUCT_DIR)
    else:
        root = install_root()
    os.makedirs(root, exist_ok=True)
    return root


def _first_existing(candidates) -> str:
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return candidates[0] if candidates else ""


def static_dir() -> str:
    return os.path.join(resource_root(), "static")


def dashboard_html() -> str:
    return os.path.join(static_dir(), "index.html")


def audio_dir() -> str:
    if is_frozen():
        path = os.path.join(data_root(), "static", "audio")
    else:
        path = os.path.join(install_root(), "static", "audio")
    os.makedirs(path, exist_ok=True)
    return path


def customer_env_file() -> str:
    """Per-user customer .env written by the first-run wizard (frozen: data root)."""
    if is_frozen():
        return os.path.join(data_root(), ".env")
    return os.path.join(install_root(), ".env")


def setup_completed() -> bool:
    """True only if the wizard finished: customer .env exists and carries the
    Twilio SID it writes. A bare .env (e.g. SERVER_URL persisted by the tunnel
    before setup) does NOT count — otherwise the wizard/license would be
    skipped on the next boot."""
    env = customer_env_file()
    try:
        with open(env, encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("TWILIO_ACCOUNT_SID=") and ln.split("=", 1)[1].strip():
                    return True
    except OSError:
        pass
    return False


def db_path() -> str:
    env = os.getenv("DATABASE_PATH") or os.getenv("DB_PATH")
    if env:
        return env
    return os.path.join(data_root(), "phone_agent.db")


def vendor_dir() -> str:
    return _first_existing([
        os.path.join(install_root(), "vendor"),
        os.path.join(resource_root(), "vendor"),
        os.path.join(install_root(), "vendor") if not is_frozen() else "",
        os.path.join(os.getcwd(), "vendor"),
    ])


def piper_dir() -> str:
    env = os.getenv("PIPER_MODEL_DIR")
    if env:
        return env
    return _first_existing([
        os.path.join(install_root(), "vendor", "piper"),
        os.path.join(resource_root(), "models", "piper"),
        os.path.join(install_root(), "models", "piper"),
        os.path.join(os.getcwd(), "models", "piper"),
    ])


def piper_exe() -> str:
    env = os.getenv("PIPER_EXE")
    if env:
        return env
    exe = os.path.join(vendor_dir(), "piper", "piper.exe")
    if os.path.exists(exe):
        return exe
    import shutil
    return shutil.which("piper") or "piper"


def ollama_dir() -> str:
    env = os.getenv("OLLAMA_INSTALL_DIR")
    if env:
        return env
    return _first_existing([
        os.path.join(install_root(), "vendor", "ollama"),
        os.path.join(resource_root(), "vendor", "ollama"),
        os.path.join(os.getcwd(), "vendor", "ollama"),
    ])


def ollama_exe() -> str:
    env = os.getenv("OLLAMA_EXE")
    if env:
        return env
    exe = os.path.join(ollama_dir(), "ollama.exe")
    if os.path.exists(exe):
        return exe
    import shutil
    return shutil.which("ollama") or "ollama"


def tunnel_exe() -> str:
    env = os.getenv("TUNNEL_EXE")
    if env:
        return env
    for name in ("cloudflared.exe", "cloudflared", "ngrok.exe", "ngrok"):
        p = os.path.join(vendor_dir(), name)
        if os.path.exists(p):
            return p
    import shutil
    return shutil.which("cloudflared") or shutil.which("ngrok") or ""


def whisper_cache_dir() -> str:
    env = os.getenv("WHISPER_CACHE_DIR")
    if env:
        return env
    return _first_existing([
        os.path.join(install_root(), "vendor", "whisper"),
        os.path.join(resource_root(), "vendor", "whisper"),
        os.path.join(resource_root(), "models", "whisper"),
        os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub",
                     "models--Systran--faster-whisper-base"),
    ])

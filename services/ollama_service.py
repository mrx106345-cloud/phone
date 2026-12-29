"""Auto-start the bundled Ollama server when nothing is listening.

Customer machines have no system ollama; the installer ships one in vendor/
together with the qwen2.5:3b model in vendor/ollama-models (OLLAMA_MODELS).
Dev machines usually already run ollama - we detect and reuse it.
"""
import os
import socket
import subprocess
import time
import logging
from urllib.parse import urlparse

logger = logging.getLogger("phonebot.ollama")
_proc = None


def _port() -> int:
    try:
        return urlparse(os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")).port or 11434
    except Exception:
        return 11434


def is_up(timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", _port()), timeout):
            return True
    except OSError:
        return False


def start(wait: float = 6.0) -> bool:
    """Spawn bundled `ollama serve` if the port is down; wait briefly for it.

    Returns True if something is serving on the ollama port afterwards.
    """
    global _proc
    if is_up():
        return True
    import paths
    exe = paths.ollama_exe()
    if not exe or not os.path.exists(exe):
        logger.warning("Ollama not running and no bundled ollama.exe found")
        return False
    env = os.environ.copy()
    models = os.path.join(paths.vendor_dir(), "ollama-models")
    if os.path.isdir(models):
        env["OLLAMA_MODELS"] = models
    try:
        _proc = subprocess.Popen(
            [exe, "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.info(f"Started bundled ollama serve (pid {_proc.pid})")
    except Exception as e:
        logger.warning(f"Failed to start bundled ollama: {e}")
        return False
    deadline = time.time() + wait
    while time.time() < deadline:
        if is_up():
            return True
        if _proc.poll() is not None:
            logger.warning(f"ollama serve exited early (code {_proc.returncode})")
            return False
        time.sleep(0.25)
    ok = is_up()
    if not ok:
        logger.warning("ollama serve did not open its port in time")
    return ok


def _stop():
    global _proc
    if _proc and _proc.poll() is None:
        try:
            _proc.terminate()
        except Exception:
            pass
    _proc = None


try:
    import atexit
    atexit.register(_stop)
except Exception:
    pass

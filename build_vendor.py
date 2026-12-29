#!/usr/bin/env python3
"""Vendor bundle builder: stage ollama/whisper/piper/tunnel assets into vendor/.

Run once on the build machine:  python build_vendor.py
Produces vendor/ layout used by paths.py and copied by the Inno Setup installer.
"""
import os
import re
import sys
import json
import shutil
import zipfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def ensure_dirs():
    for d in ("ollama", "ollama-models/blobs", "ollama-models/manifests", "whisper", "piper"):
        (VENDOR / d).mkdir(parents=True, exist_ok=True)


def stage_piper():
    """Copy installed piper.exe + Amy voice into vendor/piper."""
    import glob
    candidates = [
        Path.home() / r"AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\Scripts\piper.exe",
        Path.home() / r"AppData\Local\Python\pythoncore-3.14-64\Scripts\piper.exe",
    ]
    exe = next((c for c in candidates if c.exists()), None)
    if exe:
        shutil.copy2(exe, VENDOR / "piper" / "piper.exe")
        print(f"piper.exe <- {exe}")
    else:
        print("WARNING: piper.exe not found; will rely on PATH at runtime")
    voice_dir = ROOT / "models" / "piper"
    if voice_dir.exists():
        for f in voice_dir.iterdir():
            shutil.copy2(f, VENDOR / "piper" / f.name)
            print(f"voice {f.name}")


def stage_whisper():
    """Copy huggingface faster-whisper cache (tiny + base) into vendor/whisper."""
    hub = Path.home() / r".cache\huggingface\hub"
    for name in ("models--Systran--faster-whisper-tiny", "models--Systran--faster-whisper-base"):
        src = hub / name
        if src.exists():
            dst = VENDOR / "whisper" / name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            size = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file())
            print(f"whisper {name} = {human(size)}")
        else:
            print(f"WARNING: {name} not in HF cache (download with WHISPER_MODEL set)")


def stage_ollama_models():
    """Copy qwen2.5:3b manifest + blobs into vendor/ollama-models (seed for OLLAMA_MODELS)."""
    home = Path.home() / ".ollama" / "models"
    man = home / "manifests" / "registry.ollama.ai" / "library" / "qwen2.5" / "3b"
    if not man.exists():
        print(f"ERROR: {man} missing - run `ollama pull qwen2.5:3b` first")
        return False
    dst_man = VENDOR / "ollama-models" / "manifests" / "registry.ollama.ai" / "library" / "qwen2.5" / "3b"
    dst_man.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(man, dst_man)
    text = man.read_text(encoding="utf-8")
    # manifest JSON layers have "digest": "sha256:..."
    digests = set(re.findall(r"sha256:[0-9a-f]{64}", text))
    total = 0
    for d in digests:
        blob = home / "blobs" / d.replace(":", "-")
        if blob.exists():
            dst = VENDOR / "ollama-models" / "blobs" / blob.name
            if not dst.exists() or dst.stat().st_size != blob.stat().st_size:
                shutil.copy2(blob, dst)
            total += dst.stat().st_size
    print(f"qwen2.5:3b = {human(total)} ({len(digests)} layers)")
    return True


def stage_ollama_zip(url="https://ollama.com/download/ollama-windows-amd64.zip"):
    """Download/extract official Ollama Windows zip into vendor/ollama."""
    zpath = VENDOR / "ollama-windows-amd64.zip"
    if not zpath.exists():
        print(f"Downloading {url} ...")
        urllib.request.urlretrieve(url, zpath)
        print(f"zip = {human(zpath.stat().st_size)}")
    target = VENDOR / "ollama"
    if (target / "ollama.exe").exists():
        print("ollama.exe already staged")
        return True
    print("Extracting ollama zip (this takes a minute)...")
    with zipfile.ZipFile(zpath) as z:
        z.extractall(target)
    exe = target / "ollama.exe"
    if not exe.exists():
        # zip may nest under a folder
        for p in target.rglob("ollama.exe"):
            exe = p
            break
    print(f"ollama.exe = {exe} ({human(exe.stat().st_size) if exe.exists() else 'MISSING'})")
    if exe.exists() and zpath.exists():
        try:
            zpath.unlink()
            print("ollama zip removed (extracted OK)")
        except OSError:
            pass
    return exe.exists()


def stage_ngrok():
    """Optional: copy local ngrok if present on PATH."""
    import shutil as sh
    ng = sh.which("ngrok")
    if ng:
        shutil.copy2(ng, VENDOR / "ngrok.exe")
        print(f"ngrok <- {ng}")
    else:
        print("ngrok not found (cloudflared is the default; ngrok optional)")


def main():
    ensure_dirs()
    print("=== Vendor bundle builder ===")
    stage_piper()
    stage_whisper()
    stage_ollama_models()
    if "--skip-ollama-zip" not in sys.argv:
        try:
            stage_ollama_zip()
        except Exception as e:
            print(f"WARNING: ollama zip download failed: {e}")
    stage_ngrok()
    # summary
    print("\n=== vendor/ summary ===")
    for sub in sorted(VENDOR.iterdir()):
        if sub.is_dir():
            size = sum(f.stat().st_size for f in sub.rglob("*") if f.is_file())
            print(f"  {sub.name}: {human(size)}")
        else:
            print(f"  {sub.name}: {human(sub.stat().st_size)}")


if __name__ == "__main__":
    main()

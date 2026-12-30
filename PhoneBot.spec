# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for PhoneBot desktop app."""
import sys
from PyInstaller.utils.hooks import collect_all

datas = [
    ("static", "static"),
    ("models", "models"),
    ("vendor/license_pub.pem", "vendor"),  # PUBLIC key only; keygen/license_priv.pem NEVER packaged
]
binaries = []
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "engine",
    "models",
    "paths",
    "auth",
    "app",
    "license",
    "services.ai_service",
    "services.twilio_service",
    "services.tts_service",
    "services.tts_pool",
    "services.stt_service",
    "services.faq_cache",
    "services.ssml_processor",
    "services.tunnel",
    "services.media_stream",
    "services.queue_backend",
    "services.credential_vault",
]

for pkg in ("fastapi", "uvicorn", "twilio", "dotenv", "slowapi", "webview", "httpx", "pydantic", "cryptography"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "matplotlib.tests",
        "PIL.ImageQt",
        "pandas",
        "scipy",
        "tensorflow",
        "torch",
        "sklearn",
        "IPython",
        "jedi",
        "pydoc",
        "keygen",  # SELLER ONLY - never bundle the licence generator
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PhoneBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed app
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PhoneBot",
)

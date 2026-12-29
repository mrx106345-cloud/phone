#!/usr/bin/env python3
"""Session-based auth for dashboard pages (Phase 4).

Dashboard GET / sets an HttpOnly cookie session if a valid API key is presented once
(or in dev, auto-sets). All /api/* except /health + webhooks require either:
  - X-API-Key header (API clients), or
  - phonebot_session cookie (dashboard / pywebview window).
"""
import os
import time
import hmac
import secrets
import logging

logger = logging.getLogger("phonebot.auth")

_SESSIONS = {}  # token -> expiry_ts
TTL = 12 * 3600  # 12h
COOKIE = "phonebot_session"


def new_session() -> str:
    token = secrets.token_urlsafe(32)
    _SESSIONS[token] = time.time() + TTL
    # prune
    now = time.time()
    for k in [k for k, v in _SESSIONS.items() if v < now]:
        del _SESSIONS[k]
    return token


def valid_session(token: str) -> bool:
    if not token:
        return False
    exp = _SESSIONS.get(token)
    if not exp:
        return False
    if time.time() > exp:
        _SESSIONS.pop(token, None)
        return False
    return True


def revoke(token: str):
    _SESSIONS.pop(token, None)


def session_cookie(token: str) -> dict:
    return {"key": COOKIE, "value": token, "httponly": True, "samesite": "lax", "path": "/"}

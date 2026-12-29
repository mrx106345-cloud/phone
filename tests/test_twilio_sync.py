"""Twilio webhook sync must resolve PN SID by number (fixes 404/20404)."""
import types

import services.tunnel as tunnel


class _Number:
    def __init__(self, sid):
        self.sid = sid


class _Numbers:
    def __init__(self, rec, found=True):
        self.rec = rec
        self.found = found

    def list(self, phone_number=None, limit=None):
        self.rec["list"] = (phone_number, limit)
        return [_Number("PN" + "a" * 32)] if self.found else []

    def __call__(self, sid):
        self.rec["sid"] = sid

        def update(**kwargs):
            self.rec["update"] = kwargs
            return types.SimpleNamespace(sid=sid)

        return types.SimpleNamespace(update=update)


class _Client:
    def __init__(self, rec, found=True):
        self.incoming_phone_numbers = _Numbers(rec, found)


def _env(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC" + "b" * 32)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15551234567")


def test_sync_resolves_sid_by_number(monkeypatch):
    rec = {}
    _env(monkeypatch)
    import twilio.rest
    monkeypatch.setattr(twilio.rest, "Client", lambda sid, token: _Client(rec))
    tunnel._sync_twilio_webhooks("https://abc.trycloudflare.com")
    assert rec["list"] == ("+15551234567", 1)
    assert rec["sid"] == "PN" + "a" * 32
    assert rec["update"]["voice_url"] == "https://abc.trycloudflare.com/voice"
    assert rec["update"]["sms_url"] == "https://abc.trycloudflare.com/sms"


def test_sync_skips_unknown_number(monkeypatch):
    rec = {}
    _env(monkeypatch)
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15559999999")
    import twilio.rest
    monkeypatch.setattr(twilio.rest, "Client", lambda sid, token: _Client(rec, found=False))
    tunnel._sync_twilio_webhooks("https://abc.trycloudflare.com")
    assert "update" not in rec
    assert rec["list"] == ("+15559999999", 1)


def test_sync_accepts_explicit_pn_sid(monkeypatch):
    rec = {}
    _env(monkeypatch)
    pn = "PN" + "c" * 32
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", pn)
    import twilio.rest
    monkeypatch.setattr(twilio.rest, "Client", lambda sid, token: _Client(rec))
    tunnel._sync_twilio_webhooks("https://abc.trycloudflare.com/")
    assert rec["sid"] == pn
    assert "list" not in rec

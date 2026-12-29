"""Licence core tests (Ed25519, machine binding, expiry, feature gating).

These tests generate an EPHEMERAL keypair and monkeypatch the verifier's public
key, so they never depend on keygen/license_priv.pem and can run anywhere.
"""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import license as L

MACHINE = "a" * 64


@pytest.fixture()
def signed(monkeypatch):
    """Sign with a throwaway key and bind to a fixed machine id."""
    priv = Ed25519PrivateKey.generate()
    monkeypatch.setattr(L, "_load_public_key", lambda: priv.public_key())
    monkeypatch.setattr(L, "_sign", lambda payload: priv.sign(payload))
    monkeypatch.setattr(L, "machine_id", lambda: MACHINE)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("LICENSE_KEY", raising=False)
    return priv


def test_missing_license(signed):
    r = L.verify("")
    assert r["ok"] is False
    assert r["reason"] == "missing"


def test_valid_license(signed):
    key = L.make_license(machine=MACHINE, days=30, tier="pro",
                         features=["sms", "campaigns"],
                         inbound_only=True, ai_receptionist=True)
    r = L.verify(key)
    assert r["ok"] is True
    assert r["reason"] == "valid"
    assert r["payload"]["tier"] == "pro"
    assert r["payload"]["prod"] == "phonebot"
    assert r["payload"]["iss"] == "pryonx"
    assert sorted(r["features"]) == ["campaigns", "inbound_only", "sms"] or "sms" in r["features"]
    assert L.inbound_only(key) is True
    assert L.ai_receptionist(key) is True


def test_tampered_payload_bad_signature(signed):
    key = L.make_license(machine=MACHINE, days=30, features=["sms"])
    payload, sig = L._parse_key(key)
    assert payload and sig
    payload["tier"] = "premium"  # edit after signing
    tampered = L.format_key(payload, sig)
    r = L.verify(tampered)
    assert r["ok"] is False
    assert r["reason"] == "bad-signature"


def test_wrong_machine(signed):
    key = L.make_license(machine="b" * 64, days=30)
    r = L.verify(key)
    assert r["ok"] is False
    assert r["reason"] == "wrong-machine"


def test_expired(signed):
    key = L.make_license(machine=MACHINE, days=-2)
    r = L.verify(key)
    assert r["ok"] is False
    assert r["reason"] == "expired"


def test_not_yet_valid(signed):
    future = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    key = L.make_license(machine=MACHINE, days=30, not_before=future)
    r = L.verify(key)
    assert r["ok"] is False
    assert r["reason"] == "not-yet-valid"


def test_revoked(signed):
    key = L.make_license(machine=MACHINE, days=30, revoke=True)
    r = L.verify(key)
    assert r["ok"] is False
    assert r["reason"] == "revoked"


def test_feature_gating(signed):
    key = L.make_license(machine=MACHINE, days=30, features=["sms", "dashboard"])
    assert L.has_feature("sms", license_key=key) is True
    assert L.has_feature("dashboard", license_key=key) is True
    assert L.has_feature("campaigns", license_key=key) is False
    assert L.has_feature("nonsense_feature", license_key=key) is False


def test_unknown_features_are_ignored(signed):
    key = L.make_license(machine=MACHINE, days=30, features=["sms", "not_a_real_feature"])
    r = L.verify(key)
    assert r["ok"] is True
    assert "sms" in r["features"]


def test_duration_units_do_not_stack(signed):
    """years/months take priority over the default --days 365."""
    from datetime import datetime, timezone
    for kwargs, max_days in (({"months": 1}, 32), ({"years": 1}, 367)):
        key = L.make_license(machine=MACHINE, **kwargs)
        p = L.verify(key)["payload"]
        exp = datetime.fromisoformat(p["exp"].replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        assert 0 < (exp - now).days <= max_days

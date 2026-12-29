"""Credential vault: encrypted roundtrip, persistence, wrong-key failure."""
import importlib

import paths


def _vault(monkeypatch, tmp_path):
    monkeypatch.delenv("CREDENTIAL_MASTER_KEY", raising=False)
    monkeypatch.setattr(paths, "data_root", lambda: str(tmp_path))
    import services.credential_vault as cv
    return importlib.reload(cv)


def test_roundtrip_and_persistence(monkeypatch, tmp_path):
    cv = _vault(monkeypatch, tmp_path)
    v = cv.CredentialVault()
    v.set_secret("twilio_token", "super-secret-value")
    assert v.get_secret("twilio_token") == "super-secret-value"
    assert v.names() == ["twilio_token"]
    # Stored file must not contain plaintext.
    raw = (tmp_path / "credentials.enc.json").read_text(encoding="utf-8")
    assert "super-secret-value" not in raw
    assert cv.has_master_key() is True
    # A fresh instance with the same key reads it.
    assert cv.CredentialVault().get_secret("twilio_token") == "super-secret-value"


def test_wrong_key_cannot_decrypt(monkeypatch, tmp_path):
    cv = _vault(monkeypatch, tmp_path)
    cv.CredentialVault().set_secret("k", "v")
    from cryptography.fernet import Fernet
    other = cv.CredentialVault(key=Fernet.generate_key())
    assert other.get_secret("k") is None


def test_missing_secret(monkeypatch, tmp_path):
    cv = _vault(monkeypatch, tmp_path)
    assert cv.CredentialVault().get_secret("nope") is None

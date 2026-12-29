import os

import paths


def _env_file(tmp_path):
    return os.path.join(str(tmp_path), "PhoneBot", ".env")


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def test_setup_completed_missing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    assert paths.customer_env_file() == _env_file(tmp_path)
    assert paths.setup_completed() is False


def test_setup_completed_tunnel_only_env(tmp_path, monkeypatch):
    """SERVER_URL-only .env (tunnel pre-created before wizard) must NOT count
    as completed setup, else wizard/license enforcement is skipped on reboot."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    _write(_env_file(tmp_path), "SERVER_URL=https://example.trycloudflare.com\n")
    assert paths.setup_completed() is False
    _write(
        _env_file(tmp_path),
        "SERVER_URL=https://example.trycloudflare.com\n"
        "TWILIO_ACCOUNT_SID=ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
    )
    assert paths.setup_completed() is True


def test_first_run_marker_logic(tmp_path, monkeypatch):
    import main
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    assert main.is_first_run() is True
    _write(_env_file(tmp_path), "SERVER_URL=https://example.trycloudflare.com\n")
    assert main.is_first_run() is True
    _write(_env_file(tmp_path), "TWILIO_ACCOUNT_SID=ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    assert main.is_first_run() is False


def test_needs_setup_frozen_marker_logic(tmp_path, monkeypatch):
    import app as shell
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    assert shell.needs_setup() is True
    _write(_env_file(tmp_path), "SERVER_URL=https://example.trycloudflare.com\n")
    assert shell.needs_setup() is True
    _write(_env_file(tmp_path), "TWILIO_ACCOUNT_SID=ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    assert shell.needs_setup() is False


def test_save_setup_preserves_server_url(tmp_path, monkeypatch):
    import app as shell
    envf = os.path.join(str(tmp_path), ".env")
    monkeypatch.setattr(paths, "data_root", lambda: str(tmp_path))
    monkeypatch.setattr(paths, "customer_env_file", lambda: envf)
    _write(envf, "SERVER_URL=https://keep.me\n")
    out = shell.save_setup(
        {
            "twilio_account_sid": "AC" + "a" * 32,
            "twilio_auth_token": "t" * 40,
            "twilio_phone_number": "+15551234567",
            "business_name": "Test Co",
            "license_key": "",
        }
    )
    with open(out, encoding="utf-8") as f:
        content = f.read()
    assert "SERVER_URL=https://keep.me" in content
    assert "TWILIO_ACCOUNT_SID=AC" + "a" * 32 in content
    assert "API_KEY=" in content
    assert paths.setup_completed() is True

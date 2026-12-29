import os
import io
import csv
import hashlib
import hmac
import base64
import tempfile
import json

# Ensure test env
os.environ["API_KEY"] = "test-key-123"
os.environ["TWILIO_AUTH_TOKEN"] = "test-token"
os.environ["ENVIRONMENT"] = "development"
os.environ["DATABASE_PATH"] = ":memory:"

from fastapi.testclient import TestClient
import models


def test_phone_validation():
    from main import validate_phone
    assert validate_phone("+15551234567") is True
    assert validate_phone("+1 555 123 4567") is True
    assert validate_phone("123") is False
    assert validate_phone("") is False
    assert validate_phone("+155512345678901234567") is False


def test_twilio_signature():
    from main import verify_twilio_signature
    token = "test-token"
    url = "https://example.com/voice"
    params = {"CallSid": "CA123", "From": "+1555"}
    data = url + "".join(f"{k}{v}" for k, v in sorted(params.items()))
    mac = hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()
    sig = base64.b64encode(mac).decode()
    assert verify_twilio_signature(url, params, sig) is True
    assert verify_twilio_signature(url, params, "invalid") is False


def test_kill_switch_persistence():
    # Use temp file db
    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
        db_path = f.name
    os.environ["DATABASE_PATH"] = db_path
    # Force reload models DB_PATH
    import importlib
    import models as m
    m.DB_PATH = db_path
    m.init_db()
    m.set_kill_switch("main", True)
    assert m.get_kill_switch("main") is True
    assert m.get_kill_switch("inbound") is False
    m.set_kill_switch("inbound", True)
    switches = m.get_kill_switches()
    assert switches["main"] is True
    assert switches["inbound"] is True
    os.unlink(db_path)
    os.unlink(db_path + "-wal") if os.path.exists(db_path + "-wal") else None
    os.unlink(db_path + "-shm") if os.path.exists(db_path + "-shm") else None


def test_csv_guards(tmp_path=None):
    # Test MAX_CSV_SIZE guard exists - now scaled for 10M streaming
    from main import MAX_CSV_SIZE, MAX_CSV_ROWS, MAX_JOBS_BULK
    assert MAX_CSV_SIZE == 500 * 1024 * 1024
    assert MAX_CSV_ROWS == 10000000
    assert MAX_JOBS_BULK == 10000000


def test_health_endpoint():
    # Use isolated DB
    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
        db_path = f.name
    os.environ["DATABASE_PATH"] = db_path
    import models as m
    m.DB_PATH = db_path
    m.init_db()
    # Need to reimport main with new DB
    import importlib
    import main as main_module
    importlib.reload(main_module)
    m.DB_PATH = db_path
    m.init_db()
    with TestClient(main_module.app) as client:
        r = client.get("/health")
        assert r.status_code in (200, 503)
        data = r.json()
        assert "status" in data
        assert "database" in data
    os.unlink(db_path) if os.path.exists(db_path) else None
    for suffix in ("-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.unlink(p)


def test_api_auth_required():
    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
        db_path = f.name
    os.environ["DATABASE_PATH"] = db_path
    os.environ["API_KEY"] = "secret123"
    import importlib
    import main as main_module
    import models as m
    m.DB_PATH = db_path
    m.init_db()
    importlib.reload(main_module)
    m.DB_PATH = db_path
    m.init_db()
    # Licence gate is orthogonal to API auth: stub a valid licence for this test.
    import license as license_module
    _orig_verify = license_module.verify
    license_module.verify = lambda *a, **k: {
        "ok": True, "reason": "valid",
        "payload": {"features": [], "tier": "test"}, "features": [],
    }
    try:
        with TestClient(main_module.app) as client:
            r = client.get("/api/dashboard")
            assert r.status_code == 401
            r = client.get("/api/dashboard", headers={"X-API-Key": "secret123"})
            assert r.status_code == 200
    finally:
        license_module.verify = _orig_verify
    os.unlink(db_path) if os.path.exists(db_path) else None
    # cleanup wal/shm
    for suffix in ("-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.unlink(p)

"""FeatureManager + minimal RBAC (admin vs operator)."""
import hmac

import pytest
from fastapi import HTTPException

import phonebot_extensions as ext


def test_feature_manager_all_and_enabled(monkeypatch):
    import license as lic
    monkeypatch.setattr(lic, "has_feature", lambda name: name == "sms")
    monkeypatch.setattr(
        lic, "get_license_status",
        lambda: {"valid": True, "tier": "pro", "features": ["sms"], "inbound_only": False,
                 "ai_receptionist": True, "exp": None},
    )
    assert ext.FeatureManager.enabled("sms") is True
    assert ext.FeatureManager.enabled("outbound") is False
    allm = ext.FeatureManager.all()
    assert allm["valid"] is True and allm["features"]["sms"] is True
    assert allm["features"]["outbound"] is False


def test_current_role(monkeypatch):
    class Req:
        def __init__(self, key=""):
            self.headers = {"x-admin-key": key}

    monkeypatch.setattr(ext, "ADMIN_API_KEY", "secret-admin")
    assert ext.current_role(Req("secret-admin")) == ext.Role.ADMIN
    assert ext.current_role(Req("nope")) == ext.Role.OPERATOR
    assert ext.current_role(Req()) == ext.Role.OPERATOR


def test_require_role_admin(monkeypatch):
    class Req:
        headers = {"x-admin-key": "secret-admin"}

    monkeypatch.setattr(ext, "ADMIN_API_KEY", "secret-admin")
    called = {}
    monkeypatch.setattr(ext, "require_license_feature", lambda name: called.setdefault(name, True))
    # operator role always satisfied
    ext.require_role(Req(), ext.Role.OPERATOR)
    # admin role with matching key + license
    ext.require_role(Req(), ext.Role.ADMIN)
    assert called.get("admin") is True

    class Bad:
        headers = {"x-admin-key": "wrong"}

    with pytest.raises(HTTPException):
        ext.require_role(Bad(), ext.Role.ADMIN)

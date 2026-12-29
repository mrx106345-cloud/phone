import app
import paths


def _lock(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_root", lambda: str(tmp_path))
    return app._acquire_instance_lock()


def test_second_instance_blocked_until_release(tmp_path, monkeypatch):
    first = _lock(tmp_path, monkeypatch)
    assert first is not None
    second = _lock(tmp_path, monkeypatch)
    assert second is None
    first.close()
    third = _lock(tmp_path, monkeypatch)
    assert third is not None
    third.close()

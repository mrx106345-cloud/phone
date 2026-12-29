import services.ollama_service as oss


def test_port_parses_from_ollama_base_url(monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    assert oss._port() == 11434
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11500")
    assert oss._port() == 11500


def test_start_returns_false_without_bundled_exe(monkeypatch):
    monkeypatch.setattr(oss, "is_up", lambda timeout=0.4: False)
    monkeypatch.setattr("paths.ollama_exe", lambda: r"C:\nonexistent\ollama.exe")
    assert oss.start(wait=0.1) is False


def test_start_reuses_running_server(monkeypatch):
    monkeypatch.setattr(oss, "is_up", lambda timeout=0.4: True)
    assert oss.start(wait=0.1) is True

"""Queue backend: Redis fast path + SQLite fallback (no real Redis needed)."""
import importlib
import sys
import types


def _reload_backend(monkeypatch, backend="redis"):
    monkeypatch.setenv("QUEUE_BACKEND", backend)
    import services.queue_backend as qb
    return importlib.reload(qb)


def test_unreachable_redis_falls_back(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    qb = _reload_backend(monkeypatch)
    assert qb.enabled() is False
    assert qb.push(1) is False
    assert qb.pop_batch(10) == []
    assert qb.status()["redis_available"] is False


def test_polling_backend_never_connects(monkeypatch):
    qb = _reload_backend(monkeypatch, backend="polling")
    assert qb.push(1) is False
    assert qb.pop_batch(10) == []


def test_redis_push_pop(monkeypatch):
    store = []

    class FakeRedis:
        def ping(self):
            return True

        def rpush(self, key, value):
            store.append((key, value))
            return len(store)

        def lpop(self, key, count=1):
            out = []
            for _ in range(count):
                if not store:
                    break
                _, v = store.pop(0)
                out.append(str(v))
            return out

    fake_mod = types.ModuleType("redis")
    fake_mod.from_url = lambda *a, **k: FakeRedis()
    monkeypatch.setitem(sys.modules, "redis", fake_mod)
    qb = _reload_backend(monkeypatch)
    assert qb.enabled() is True
    assert qb.push(42) is True
    assert qb.push(43) is True
    assert qb.pop_batch(10) == [42, 43]
    assert qb.pop_batch(10) == []

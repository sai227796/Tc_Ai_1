import hashlib
import secrets
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud


def test_session_security(monkeypatch):
    app = FastAPI()
    app.middleware("http")(cloud.protect)
    password = secrets.token_hex(12)
    key = hashlib.sha256(password.encode()).hexdigest()
    monkeypatch.setenv("DEMO_PASSWORD_SHA256", key)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/failure")
    def failure():
        raise RuntimeError(password)

    with TestClient(app, base_url="https://testserver") as client:
        for offset in (-1, 0, 1):
            monkeypatch.setattr(cloud, "time", type("Clock", (), {"time": lambda: 1798677114 - cloud.lifetime + offset}))
            client.cookies.clear()
            login = client.post("/api/session")
            assert login.status_code == 200
            assert "no-store" in login.headers["cache-control"]
            response = client.get("/api/health")
            assert response.status_code == (200 if offset else 401)
            assert "no-store" in response.headers["cache-control"]
            if not offset:
                assert "Max-Age=0" in response.headers["set-cookie"]
        assert client.get("/api/health", headers={"origin":"https://example.org"}).status_code == 403
        error = client.get("/failure")
        assert error.status_code == 500 and password not in error.text
        client.cookies.clear()
        client.cookies.set(cloud.cookie, "a." + "1"*5000 + ".x")
        assert client.get("/api/health").status_code == 401


def test_public_sessions(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD_SHA256", secrets.token_hex(32))
    app = FastAPI()
    app.middleware("http")(cloud.protect)

    @app.get("/api/health")
    def health():
        return {"owner": cloud.scope.get()}

    with TestClient(app, base_url="https://testserver") as a, TestClient(app, base_url="https://testserver") as b:
        assert a.get("/api/health").status_code == 401
        assert a.post("/api/session", headers={"sec-fetch-site":"cross-site"}).status_code == 403
        assert a.post("/api/session").status_code == b.post("/api/session").status_code == 200
        owner = a.get("/api/health").json()["owner"]
        assert owner and b.get("/api/health").json()["owner"] != owner
        assert "set-cookie" not in a.post("/api/session").headers
        assert a.get("/api/health").json()["owner"] == owner


def test_atomic_usage(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import create_engine
    from backend import models, quota
    engine = create_engine("sqlite:///" + str(tmp_path / "usage.db"))
    monkeypatch.setattr(models, "engine", engine)
    quota.setup.cache_clear()
    quota.setup()
    quota.setup.cache_clear()
    def request(i):
        return quota.charge(engine, ("browser", "net"), "request", 1, 1)
    with ThreadPoolExecutor(5) as pool:
        assert sum(pool.map(request, range(23))) == 18
    assert quota.charge(engine, ("other", "net"), "request", 1, 1)
    assert quota.charge(engine, ("browser", "net"), "request", 1, 3600)
    for i in range(4):
        assert quota.charge(engine, (str(i), "ip"+str(i)), "ai", 45, 3600)
    assert not quota.charge(engine, ("fresh", "new"), "ai", 1, 3600)
    assert quota.charge(engine, ("fresh", "new"), "ai", 1, 86400)
    assert quota.charge(engine, ("a", "net"), "sandbox", 48, 1)
    assert quota.charge(engine, ("b", "net"), "sandbox", 48, 1)
    assert not quota.charge(engine, ("c", "net"), "sandbox", 1, 1)

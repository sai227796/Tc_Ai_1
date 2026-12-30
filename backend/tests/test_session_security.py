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
            login = client.post("/api/login", content=password)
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

import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import agents, cloud, models, quota


@pytest.fixture
def usage(tmp_path, monkeypatch):
    import os
    engine = create_engine(os.getenv("QUEUE_TEST_DB") or "sqlite:///" + str(tmp_path/"usage.db"))
    monkeypatch.setattr(models, "engine", engine)
    quota.setup.cache_clear()
    quota.setup()
    with engine.begin() as db:
        db.execute(text("DELETE FROM public_usage"))
    yield engine
    quota.setup.cache_clear()
    engine.dispose()


def test_180_reset_and_non_mutating_preflight(usage):
    for i in range(4):
        assert quota.charge(usage, ("b"+str(i),"n"+str(i)), "ai",45,10)
    with pytest.raises(quota.Limit,match="site daily") as exc:
        quota.check_ai(usage, ("other","network"),100)
    assert exc.value.reset==86400
    quota.check_ai(usage, ("other","network"),86400)
    assert quota.charge(usage, ("other","network"),"ai",1,86400)
    with usage.connect() as db:
        assert db.execute(text("SELECT SUM(used) FROM public_usage WHERE bucket LIKE 'ai:global:%'")).scalar()==181


def test_smaller_windows(usage,monkeypatch):
    assert quota.charge(usage, ("b","n"),"ai",45,10)
    with pytest.raises(quota.Limit,match="browser hourly"):
        quota.check_ai(usage, ("b","n"),100)
    assert quota.charge(usage, ("c","n"),"ai",45,10)
    with pytest.raises(quota.Limit,match="network hourly"):
        quota.check_ai(usage, ("d","n"),100)
    quota.check_ai(usage, ("b","n"),3600)
    monkeypatch.setitem(quota.monthly,"ai",90)
    with pytest.raises(quota.Limit,match="rolling") as exc:
        quota.check_ai(usage, ("b","n"),3600)
    assert exc.value.reset==32*86400
    quota.check_ai(usage, ("b","n"),32*86400)


def test_status_and_storage_failure(usage,monkeypatch):
    import secrets,time
    monkeypatch.setenv("DEMO_PASSWORD_SHA256",secrets.token_hex(32))
    monkeypatch.setenv("GEMINI_API_KEY","test-only")
    now=int(time.time())
    for i in range(4):
        assert quota.charge(usage, (str(i),"net"+str(i)), "ai",45,now)
    app=FastAPI()
    app.middleware("http")(cloud.protect)
    with TestClient(app,base_url="https://testserver") as client:
        assert client.post("/api/session").is_success
        response=client.post("/api/chat")
        assert response.status_code==429 and "180/180" in response.json()["detail"]
        assert 0<int(response.headers["retry-after"])<=86400
        monkeypatch.setattr(quota,"charge",lambda *a: 1/0)
        assert client.post("/api/chat").status_code==503


def test_provider_clock():
    for month,hour in [(1,8),(7,7)]:
        now=datetime(2026,month,1,12,tzinfo=timezone.utc)
        reset=agents.provider_block({"details":[{"violations":[{"quotaId":"RequestsPerDay"}]}]},int(now.timestamp()))
        assert datetime.fromtimestamp(reset,timezone.utc)==datetime(2026,month,2,hour,tzinfo=timezone.utc)
    assert agents.provider_block({"details":[{"retryDelay":"122s"}]},10)==133
    assert agents.provider_block({},10) is None


def test_provider_429_not_retried(usage,monkeypatch):
    import time
    monkeypatch.setenv("TRUST_CLOUD","1")
    calls=[]
    async def denied(*args):
        calls.append(1)
        raise agents.errors.APIError(429,{"error":{"message":"busy","details":[{"retryDelay":"30s"}]}})
    monkeypatch.setattr(agents.Gemini,"_generate",denied)
    async def run():
        ai=object.__new__(agents.Gemini)
        ai.emit=None
        with pytest.raises(agents.Failure,match="UTC"):
            await ai.ask("test",{})
    asyncio.run(run())
    assert len(calls)==1
    with pytest.raises(quota.Limit,match="provider"):
        quota.check_ai(usage,("a","b"),int(time.time()))
    quota.check_ai(usage,("a","b"),int(time.time())+40)

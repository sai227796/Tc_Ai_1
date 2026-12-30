import asyncio
import httpx
import pytest
from backend import agents
from backend.models import Review
from backend.verification import evaluate


def test_parallel_cache_and_context(monkeypatch):
    async def check():
        calls = []
        async def mock(self, role, data, schema, model):
            calls.append(data)
            await asyncio.sleep(.05)
            return data["prompt"]
        monkeypatch.setattr(agents.Gemini, "_generate", mock)
        ai = object.__new__(agents.Gemini)
        ai.emit = None
        async def send(history):
            return await ai.ask("role", {"prompt":"sort", "history":history})
        assert await asyncio.gather(*(send([]) for _ in range(8))) == ["sort"]*8
        assert len(calls) == 1
        await send(["new"])
        assert len(calls) == 2
        agents.gate().pending = 12
        with pytest.raises(agents.Failure, match="queue full"):
            await send([])
    asyncio.run(check())


@pytest.mark.parametrize("issue", ["quota","timeout","network","fallback","busy"])
def test_resilience(monkeypatch, issue):
    async def check():
        calls, delays = [], []
        async def pause(delay):
            delays.append(delay)
        async def mock(self, role, data, schema, model):
            calls.append(model)
            if issue == "timeout":
                raise TimeoutError()
            if issue == "network":
                raise httpx.ConnectError("offline")
            if issue == "quota":
                raise agents.errors.APIError(429, {"error":{"message":"stop","details":[{"violations":[{"quotaId":"RequestsPerDay"}]}]}})
            if issue == "busy" and len(calls)<3:
                raise agents.errors.APIError(503, {"error":{"message":"busy"}})
            if issue == "fallback" and model != "alternate":
                raise agents.errors.APIError(404, {"error":{"message":"missing"}})
            return "ok"
        monkeypatch.setenv("GEMINI_FALLBACK_MODEL","alternate" if issue=="fallback" else "")
        monkeypatch.setattr(asyncio,"sleep",pause)
        monkeypatch.setattr(agents.Gemini,"_generate",mock)
        ai = object.__new__(agents.Gemini)
        ai.emit = None
        if issue == "quota":
            for _ in range(2):
                with pytest.raises(agents.Failure,match="quota exhausted"):
                    await ai.ask("role",{})
            assert len(calls)==1
        elif issue in ("timeout","network"):
            with pytest.raises(agents.Failure):
                await ai.ask("role",{})
            assert delays == [1,2]
        else:
            assert await ai.ask("role",{})=="ok"
            if issue == "fallback":
                assert calls[-1]=="alternate"
            else:
                assert delays==[1,2]
    asyncio.run(check())


def test_missing_evidence():
    run = dict(requested=2, syntax=True, rows=[dict(input="1", kind="basic", actual="1",expected="1",passed=True)])
    result = evaluate(run,Review(ok=True,feedback=""),1)
    assert result["status"] == "Partially verified"

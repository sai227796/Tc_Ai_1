"""Exercise the installed Google SDK with local SSE fixtures and no API traffic."""

import asyncio
import json

import httpx
import pytest

from backend.agents import Failure, Gemini, genai, retry_delay
from backend.models import Review


def test_quota_windows():
    details = [{"retryDelay": "7.2s"}]
    assert retry_delay({"error": {"details": details}}) == 9
    details.append({"violations": [{"quotaId": "RequestsPerDayPerProject"}]})
    assert retry_delay({"error": {"details": details}}) is None
    assert retry_delay({"details": [{"retryDelay": "600s"}]}) is None


@pytest.mark.parametrize("status", [200, 403, 429, "recover", "truncated"])
def test_gemini_stream(monkeypatch, status):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    real_client = genai.Client
    requests = []

    def respond(request):
        requests.append(request)
        if status == "recover" and len(requests) == 1:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": 429,
                        "message": "busy",
                        "details": [{"retryDelay": "0s"}],
                    }
                },
            )
        if status not in (200, "recover", "truncated"):
            return httpx.Response(
                status, json={"error": {"code": status, "message": "fixture"}}
            )
        events = []
        for text in ['{"ok":true,', '"feedback":"clear"}']:
            payload = {
                "candidates": [
                    {"content": {"role": "model", "parts": [{"text": text}]}}
                ],
                "usageMetadata": {"totalTokenCount": 19},
            }
            events.append("data: " + json.dumps(payload) + "\n\n")
        if status == "truncated" and len(requests) == 1:
            events.pop()
        return httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, text="".join(events)
        )

    def client(api_key, http_options):
        http_options.httpx_async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond)
        )
        return real_client(api_key=api_key, http_options=http_options)

    monkeypatch.setattr(genai, "Client", client)

    async def run():
        agent = Gemini(None)
        try:
            if status in (200, "recover", "truncated"):
                review = await agent.tutor({"code": "print(1)"})
                assert review == Review(ok=True, feedback="clear")
                assert agent.tokens == (38 if status == "truncated" else 19)
            else:
                with pytest.raises(
                    Failure, match="rate limit" if status == 429 else "access denied"
                ):
                    await agent.tutor({"code": "print(1)"})
        finally:
            await agent.client.aclose()

    asyncio.run(run())
    if status in ("recover", "truncated"):
        assert len(requests) == 2
    assert requests and "streamGenerateContent" in requests[0].url.path
    assert requests[0].headers["x-goog-api-key"] == "test-only"
    assert "test-only" not in requests[0].url.query.decode()

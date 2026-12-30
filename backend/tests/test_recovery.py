import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2
import pytest

from backend import agents
from backend.workflow import original_candidate


@pytest.mark.parametrize("partial", [False, True])
def test_sdk_timeout(monkeypatch, caplog, partial):
    async def run():
        monkeypatch.setenv("GEMINI_API_KEY", "test-only")
        monkeypatch.setattr(asyncio, "sleep", AsyncMock())
        emit = AsyncMock()
        ai = agents.Gemini(emit)
        async def broken():
            if partial:
                yield SimpleNamespace(text="prefix", usage_metadata=SimpleNamespace(total_token_count=8))
            raise httpx2.ReadTimeout("PRIVATE_TEST_MARKER")

        async def success():
            yield SimpleNamespace(text="complete", usage_metadata=SimpleNamespace(total_token_count=12))

        mock = AsyncMock(side_effect=[broken(), success()])
        ai.client.models.generate_content_stream = mock
        try:
            if partial:
                with pytest.raises(agents.Failure, match="interrupted"):
                    await ai.ask("role", {})
                assert mock.await_count == 1 and ai.tokens == 8
                emit.assert_awaited_once_with("text", "prefix")
            else:
                assert await ai.ask("role", {}) == "complete"
                assert mock.await_count == 2 and ai.tokens == 12
            assert "ReadTimeout" in caplog.text and "PRIVATE_TEST_MARKER" not in caplog.text
        finally:
            await ai.client.aclose()
    asyncio.run(run())


def test_explicit_test_first():
    plan = SimpleNamespace(intent="debug",language="Python")
    fence = chr(96)*3
    code = fence+"python\nprint(1)\n"+fence
    assert original_candidate("Test my code first. Fix it.\n"+code,plan).code == "print(1)"
    for prompt in ("Explain "+code, "Do not run my code first. "+code,
                   "Test first. "+code+code, "Run first. "+code.replace("python","js")):
        assert original_candidate(prompt,plan) is None

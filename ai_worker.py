"""Private Vercel Queue subscriber. PostgreSQL owns admission and completion."""
import asyncio
import logging
import os

from vercel.queue import RetryAfter, subscribe

logging.disable(logging.CRITICAL)
os.environ["TRUST_CLOUD"] = "1"
os.environ["TIME_BUDGET"] = "205"


@subscribe(topic="trustcode-ai-jobs", max_concurrency=3, retry_after=10, max_attempts=100)
async def run_job(message: dict[str, str]) -> None:
    from backend import jobs
    claimed = await asyncio.to_thread(jobs.claim)
    if isinstance(claimed, int):
        raise RetryAfter(claimed)
    if claimed and await jobs.perform(claimed):
        raise RetryAfter(20)

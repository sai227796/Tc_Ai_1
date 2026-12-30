"""Private, explicitly triggered Vercel Queue worker."""
import asyncio
import hmac
import logging
import os
from functools import lru_cache

from fastapi import FastAPI, Request, Response
from vercel.queue import RetryAfter, SanitizedName, accept_and_handle, subscribe

logging.disable(logging.CRITICAL)
os.environ["TRUST_CLOUD"] = "1"
os.environ["TIME_BUDGET"] = "205"
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


async def run_job(message: dict[str, str]) -> None:
    from backend import jobs
    claimed = await asyncio.to_thread(jobs.claim)
    if isinstance(claimed, int):
        raise RetryAfter(claimed)
    if claimed and await jobs.perform(claimed):
        raise RetryAfter(20)


@lru_cache(maxsize=4)
def register(group):
    return subscribe(run_job, topic="trustcode-ai-jobs", consumer_group=SanitizedName(group))


@app.post("/{path:path}")
async def callback(request: Request, path: str):
    from backend import cloud
    group = request.headers.get("ce-vqsconsumergroup")
    secret = os.getenv("DEMO_PASSWORD_SHA256")
    if not secret or not group or request.headers.get("ce-vqsqueuename") != "trustcode-ai-jobs":
        return Response(status_code=403)
    try:
        body = await request.json()
        if not hmac.compare_digest(body["proof"], cloud.sign("worker:"+body["wake"], secret)):
            return Response(status_code=403)
    except Exception:
        return Response(status_code=400)
    register(group)
    await accept_and_handle(await request.body(), request.headers, lease_duration=300)
    return Response(status_code=204)

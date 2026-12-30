import asyncio
import collections
import json
import os
import time
import uuid
from . import cloud
CLOUD = os.getenv('TRUST_CLOUD') == '1'

import httpx
from fastapi import FastAPI, HTTPException, Request
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agents import Failure, Gemini
from .models import (
    Conversation,
    Program,
    Question,
    Session,
    Title,
    datetime,
    engine,
    languages,
    supported,
    timezone,
)
from .verification import execute, runner
from .workflow import workflow

app = FastAPI(title="TrustCode AI")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["*.vercel.app"] if CLOUD else ["localhost", "127.0.0.1", "api", "testserver"]
)
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=4)
recent = collections.deque()


@app.middleware("http")
async def guard(req: Request, call_next):
    if CLOUD:
        if req.method != "GET" and req.url.path != "/api/session":
            now = time.monotonic()
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= 30:
                return JSONResponse({"detail":"Please retry in a minute."},429,headers={"Cache-Control":"private, no-store"})
            recent.append(now)
        return await cloud.protect(req, call_next)
    if req.method != "GET" and req.url.path != "/api/session":
        origin = req.headers.get("origin")
        if origin and origin not in {
            f"http://{h}:{p}" for h in ("localhost", "127.0.0.1") for p in (5173, 8000)
        }:
            return JSONResponse({"detail": "Invalid origin"}, 403)
        if int(req.headers.get("content-length", "0")) > 600000:
            return JSONResponse({"detail": "Request too large"}, 413)
        now = time.monotonic()
        while recent and recent[0] < now - 60:
            recent.popleft()
        if len(recent) >= 30:
            return JSONResponse(
                {"detail": "Please wait a minute before retrying."}, 429
            )
        recent.append(now)
    return await call_next(req)


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return JSONResponse(
        {"detail": "Database unavailable. Check connection and migrations."}, 503
    )


@app.get("/api/health")
async def health():
    if CLOUD:
        return dict(gemini=bool(os.getenv("GEMINI_API_KEY")),cloud=True,docker=False,
                    execution="on-demand",semantic=False,
                    database="postgresql" if os.getenv("DATABASE_URL") else "unavailable")
    ready = False
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=5) as c:
            ready = (await c.get(runner + "/health")).json()["ready"] and bool(
                os.getenv("RUNNER_TOKEN")
            )
    except Exception:
        pass
    with Session() as db:
        db.query(Conversation.id).first()
    return dict(
        gemini=bool(os.getenv("GEMINI_API_KEY")),
        model=os.getenv("GEMINI_MODEL"),
        docker=ready,
        database=engine.name,
        semantic=os.getenv("SEMANTICS") == "1",
    )


@app.get("/api/languages")
def langs():
    return dict(languages=languages, supported=supported)


@app.get("/api/history")
def history():
    with Session() as db:
        return db.query(Conversation).filter(Conversation.id.startswith(cloud.scope.get())).order_by(Conversation.updated.desc()).all()


@app.get("/api/analytics")
def analytics():
    with Session() as db:
        messages = db.query(Conversation.messages).filter(Conversation.id.startswith(cloud.scope.get())).order_by(Conversation.updated.desc()).all()
    return [
        dict(
            date=m["date"],
            language=m["language"],
            difficulty=m["difficulty"],
            tokens=m["tokens"],
            api_calls=m.get("api_calls"),
            prompt=m["prompt"][:100],
            rounds=[
                {k: r[k] for k in ("passed", "total", "score", "status")}
                | {"times": [x["ms"] for x in r.get("rows", [])]}
                for r in m["rounds"]
            ],
        )
        for (turns,) in messages
        for m in turns
    ]


def get(db, id):
    if CLOUD and (not cloud.scope.get() or not id.startswith(cloud.scope.get())):
        raise HTTPException(404,"Conversation not found")
    chat = db.get(Conversation, id)
    if not chat:
        raise HTTPException(404, "Conversation no longer exists")
    return chat


@app.patch("/api/history/{id}")
def rename(id: str, t: Title):
    with Session() as db:
        get(db, id).title = t.title
        db.commit()
    return True


@app.delete("/api/history/{id}")
def delete(id: str):
    with Session() as db:
        db.delete(get(db, id))
        db.commit()
    return True


@app.post("/api/execute")
@app.post("/api/verify")
@app.post("/api/custom-tests")
async def run(p: Program, request: Request):
    if not CLOUD or request.headers.get("accept") != "text/event-stream":
        return await execute(p)
    from .execution_queue import progress
    queue = asyncio.Queue()

    async def emit(event, data):
        await queue.put({"event": event, "data": data})

    async def work():
        progress.set(emit)
        try:
            await emit("done", await execute(p))
        except Exception:
            await emit("error", "Sandbox unavailable.")

    async def events():
        task = asyncio.create_task(work())
        try:
            while True:
                obj = await queue.get()
                yield "data: " + json.dumps(obj) + "\n\n"
                if obj["event"] != "stage":
                    break
        finally:
            task.cancel()

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/review")
async def review(p: Program):
    async def ignore(*args):
        pass

    try:
        ai = Gemini(ignore)
        try:
            return await ai.tutor(p.model_dump())
        finally:
            await ai.client.aclose()
    except Failure as e:
        raise HTTPException(503, str(e))


def conversation_context(messages, budget=110000):
    """Keep recent turns, exercise lists and the last solution within a text budget."""
    turns = {}
    indices = list(reversed(range(len(messages))))
    important = [i for i in indices if messages[i].get("intent") == "practice"]
    last_code = [i for i in indices if messages[i].get("rounds")][:1]
    for i in dict.fromkeys(indices[:3] + important[:4] + last_code + indices):
        m = messages[i]
        last = m["rounds"][-1] if m.get("rounds") else {}
        item = dict(
            turn=i + 1,
            question=m["prompt"],
            answer=m["answer"] or last.get("code", ""),
            explanation=last.get("explanation", ""),
            status=last.get("status", ""),
            intent=m["intent"],
            language=m["language"],
            level=m.get("level", ""),
            task=m.get("task", ""),
            contract=m.get("contract", ""),
        )
        size = len(json.dumps(item, ensure_ascii=False))
        if size > budget:
            if not turns:
                item["question"] = item["question"][:12000]
                item["answer"] = item["answer"][:60000]
                item["explanation"] = item["explanation"][:3000]
                item["task"] = item["task"][:3000]
                item["contract"] = item["contract"][:3000]
                size = len(json.dumps(item, ensure_ascii=False))
            else:
                continue
        turns[i] = item
        budget -= size
        if budget <= 0:
            break
    return [turns[i] for i in sorted(turns)]


@app.post("/api/refine")
@app.post("/api/chat")
async def chat(q: Question, request: Request):
    if not q.prompt.strip():
        raise HTTPException(422, "Enter a programming question.")
    with Session() as db:
        messages = get(db, q.id).messages if q.id else []
    if CLOUD:
        from . import jobs
        key = await jobs.submit(q)
        if request.headers.get("prefer") == "respond-async":
            return JSONResponse({"job":key}, 202)
        return StreamingResponse(jobs.events(key), media_type="text/event-stream")
    context = conversation_context(messages)
    queue = asyncio.Queue()

    async def emit(event, data):
        await queue.put(dict(event=event, data=data))

    async def work():
        try:
            async with asyncio.timeout(int(os.getenv("TIME_BUDGET", "240")) + 80):
                result = await workflow(q, context, emit)
            stamp = datetime.now(timezone.utc).isoformat()
            with Session() as db:
                item = get(db, q.id) if q.id else Conversation(id=cloud.scope.get()+uuid.uuid4().hex,title=q.prompt[:55])
                item.messages = (item.messages or []) + [
                    dict(prompt=q.prompt, date=stamp, **result)
                ]
                item.updated = stamp
                db.add(item)
                db.commit()
                await emit("done", item.id)
        except Failure as e:
            await emit("error", str(e))
        except TimeoutError:
            await emit("error", "Workflow timed out. Try a smaller task.")
        except SQLAlchemyError:
            await emit("error", "Could not save conversation. Check database.")
        except Exception:
            await emit(
                "error", "Workflow failed. Check model configuration and request size."
            )

    async def events():
        task = asyncio.create_task(work())
        try:
            while True:
                obj = await queue.get()
                yield "data: " + json.dumps(obj) + "\n\n"
                if obj["event"] in ("done", "error"):
                    break
        finally:
            task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if CLOUD:
    @app.get("/api/jobs/{key}")
    @app.delete("/api/jobs/{key}")
    async def job_status(key: str, request: Request):
        from . import jobs
        status = await asyncio.to_thread(jobs.read, key, request.method == "DELETE")
        if status["state"] == "waiting" and status["stages"][-1].endswith(("Position 1","Position 2","Position 3")):
            await jobs.kick(cloud.scope.get(), key)
        return status

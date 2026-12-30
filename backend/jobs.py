"""Durable, owner-scoped AI jobs. The transport carries only opaque wake-up IDs."""
import asyncio
import os
import random
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache

from fastapi import HTTPException
from sqlalchemy import Column, Integer, JSON, String, text

from . import cloud, models, quota
from .agents import Failure
from .models import Base, Conversation, Question, Session

current = ContextVar("ai_job", default=None)
TOPIC = "trustcode-ai-jobs"
TTL = 1800


class Job(Base):
    __tablename__ = "ai_jobs"
    seq = Column(Integer, primary_key=True)
    key = Column(String(32), unique=True, nullable=False)
    owner = Column(String(40), nullable=False, index=True)
    data = Column(JSON, nullable=False)
    state = Column(String, nullable=False, index=True)
    lease = Column(String, default="")
    deadline = Column(Integer, nullable=False)
    ready = Column(Integer, default=0)
    attempts = Column(Integer, default=0)
    stages = Column(JSON, default=list)
    partial = Column(String, default="")
    result = Column(String, default="")


class Control(Base):
    __tablename__ = "ai_dispatch"
    id = Column(Integer, primary_key=True)
    capacity = Column(Integer, default=2)
    wins = Column(Integer, default=0)
    pause = Column(Integer, default=0)
    next_call = Column(Integer, default=0)


def lock(db):
    if db.bind.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(74291207)"))
    else:
        db.execute(text("BEGIN IMMEDIATE"))


@lru_cache
def setup():
    with Session.begin() as db:
        lock(db)
        Base.metadata.create_all(db.connection(), tables=[Job.__table__, Control.__table__])
        if db.get(Control, 1) is None:
            db.add(Control(id=1))


def end(job, state, result):
    job.state, job.result, job.data = state, result, {}
    job.lease = ""
    if state != "done":
        job.partial = ""
    job.deadline = int(time.time()) + 900


def sweep(db, now):
    db.query(Job).filter(Job.deadline <= now, Job.state.in_(["done", "error"])).delete()
    for job in db.query(Job).filter(Job.deadline <= now, Job.state.in_(["waiting","running"])):
        end(job, "error", "Job expired. Please resubmit.")
    db.flush()


def enqueue(question):
    setup()
    now = int(time.time())
    with Session.begin() as db:
        lock(db)
        sweep(db, now)
        live = db.query(Job).filter(Job.state.in_(["waiting","running"]))
        if live.filter(Job.owner == cloud.scope.get()).first():
            raise HTTPException(409, "A question is already in progress in this browser.")
        if live.count() >= 14:
            raise HTTPException(429, "AI queue full. Please try again later.")
        key = uuid.uuid4().hex
        db.add(Job(key=key, owner=cloud.scope.get(), deadline=now+TTL, state="waiting",
                   data={"q":question.model_dump(), "keys":quota.identity.get()}))
        return key


def read(key, cancel=False):
    setup()
    with Session.begin() as db:
        if cancel:
            lock(db)
        job = db.query(Job).filter_by(key=key, owner=cloud.scope.get()).first()
        if not job:
            raise HTTPException(404, "Job not found.")
        if cancel and job.state in ("waiting", "running"):
            end(job, "error", "Generation stopped.")
        if job.deadline <= time.time():
            return dict(state="error", result="Job expired. Please resubmit.", stages=[], partial="")
        stages = list(job.stages)
        if job.state == "waiting":
            pos = db.query(Job).filter(Job.state=="waiting", Job.seq<=job.seq,
                                      Job.deadline>int(time.time())).count()
            stages.append(f"Waiting for AI - Position {pos}")
        return dict(state=job.state, stages=stages, partial=job.partial, result=job.result)


def claim():
    setup()
    now = int(time.time())
    with Session.begin() as db:
        lock(db)
        sweep(db, now)
        ctrl = db.get(Control, 1)
        job = db.query(Job).filter_by(state="waiting").order_by(Job.seq).first()
        if not job:
            return None
        delay = max(job.ready, ctrl.pause) - now
        if delay > 0:
            return delay
        if db.query(Job).filter_by(state="running").count() >= ctrl.capacity:
            return random.randint(6, 11)
        job.state = "running"
        job.attempts += 1
        job.lease = uuid.uuid4().hex
        job.deadline = now+305
        return job.key, job.lease, job.owner, job.data


class Stopped(Exception):
    pass


def owned(db, ref):
    job = db.query(Job).filter_by(key=ref[0], lease=ref[1], state="running").with_for_update().first()
    if not job:
        raise Stopped
    return job


def pace(ref):
    with Session.begin() as db:
        lock(db)
        owned(db, ref)
        ctrl = db.get(Control, 1)
        now = int(time.time())
        wait = max(ctrl.next_call, ctrl.pause) - now
        if wait <= 0:
            ctrl.next_call = now + max(1, (60 + rpm() - 1)//rpm())
        return wait


def rpm():
    return max(1, int(os.getenv("AI_RPM", "10")))


async def before_call():
    ref = current.get()
    if ref:
        while True:
            delay = await asyncio.to_thread(pace, ref)
            if delay <= 0:
                return
            await asyncio.sleep(delay + random.uniform(.05,.45))


def backoff(seconds):
    with Session.begin() as db:
        lock(db)
        ctrl = db.get(Control, 1)
        ctrl.capacity, ctrl.wins = 1, 0
        ctrl.pause = max(ctrl.pause, int(time.time()) + seconds)


def update(ref, stages, partial):
    with Session.begin() as db:
        job = owned(db, ref)
        job.stages, job.partial = stages, partial


def save(ref, q, result, partial):
    with Session.begin() as db:
        lock(db)
        job = owned(db, ref)
        if q.id:
            item = db.query(Conversation).filter_by(id=q.id).with_for_update().first()
            if not item or not item.id.startswith(job.owner):
                raise Failure("Conversation no longer available.")
        else:
            item = Conversation(id=job.owner+uuid.uuid4().hex, title=q.prompt[:55])
            db.add(item)
        stamp = datetime.now(timezone.utc).isoformat()
        item.messages = (item.messages or []) + [dict(prompt=q.prompt, date=stamp, **result)]
        item.updated = stamp
        job.partial = partial
        end(job, "done", item.id)
        ctrl = db.get(Control, 1)
        if ctrl.pause <= time.time():
            ctrl.wins += 1
            if ctrl.wins >= 3:
                ctrl.capacity = min(3, ctrl.capacity+1)
                ctrl.wins = 0


def fail(ref, message, transient=False):
    with Session.begin() as db:
        lock(db)
        job = owned(db, ref)
        if transient and job.attempts < 2:
            job.state, job.lease, job.partial = "waiting", "", ""
            job.stages = ["Temporary AI delay. Retrying once"]
            job.ready = int(time.time())+random.randint(12,25)
            job.deadline = job.ready + TTL
            return True
        end(job, "error", message)
        return False


async def perform(claimed):
    from .execution_queue import progress
    from .main import get, conversation_context
    from .workflow import workflow
    key, lease, owner, data = claimed
    ref = (key, lease)
    stages, partial, last = [], "", 0

    async def emit(event, value):
        nonlocal partial, last
        if event == "stage":
            stages.append(value)
        elif event == "text":
            partial += value
            if time.monotonic()-last < .7:
                return
        await asyncio.to_thread(update, ref, stages[:], partial)
        last = time.monotonic()

    tokens = [(v, v.set(value)) for v,value in (
        (current,ref), (cloud.scope,owner), (quota.identity,tuple(data["keys"])), (progress,emit))]
    try:
        q = Question(**data["q"])
        with Session() as db:
            context = conversation_context(get(db,q.id).messages if q.id else [])
        async with asyncio.timeout(255):
            result = await workflow(q, context, emit)
        await asyncio.to_thread(save, ref, q, result, partial)
    except Stopped:
        return False
    except (Failure, TimeoutError) as exc:
        message = str(exc) or "Generation timed out. Try a smaller task."
        temporary = any(x in message.lower() for x in ("timed out","disconnected","rate limit","service error"))
        if temporary:
            await asyncio.to_thread(backoff, 12)
        return await asyncio.to_thread(fail, ref, message, temporary)
    except Exception:
        return await asyncio.to_thread(fail, ref, "Job interrupted. Please try again.")
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
    return False


async def submit(q):
    from vercel.queue import send
    key = await asyncio.to_thread(enqueue, q)
    for attempt in range(3):
        try:
            await send(TOPIC, {"wake":key, "proof":cloud.sign("worker:"+key, os.environ["DEMO_PASSWORD_SHA256"])}, idempotency_key=key, retention=2100)
            return key
        except Exception:
            if attempt < 2:
                await asyncio.sleep(random.uniform(.4,1.2)*(2**attempt))
    await asyncio.to_thread(read, key, True)
    raise HTTPException(503, "AI worker unavailable. Please retry shortly.")


async def events(key):
    import json
    seen = []
    partial = ""
    while True:
        state = await asyncio.to_thread(read, key)
        for i, stage in enumerate(state["stages"]):
            if i >= len(seen) or seen[i] != stage:
                yield "data: "+json.dumps(dict(event="stage",data=stage))+"\n\n"
        seen = state["stages"]
        if len(state["partial"]) > len(partial):
            yield "data: "+json.dumps(dict(event="text",data=state["partial"][len(partial):]))+"\n\n"
            partial = state["partial"]
        if state["state"] in ("done","error"):
            yield "data: "+json.dumps(dict(event=state["state"],data=state["result"]))+"\n\n"
            return
        yield ": pending\n\n"
        await asyncio.sleep(2)

def next_wake(owner=None, key=None):
    """Elect one wake-up per open slot. Do not depend on repeated delivery of busy messages."""
    now = int(time.time())
    with Session.begin() as db:
        lock(db)
        sweep(db, now)
        ctrl = db.get(Control, 1)
        free = ctrl.capacity - db.query(Job).filter_by(state="running").count()
        if free <= 0:
            return
        pending = db.query(Job).filter_by(state="waiting").order_by(Job.seq).limit(free).all()
        for job in pending:
            if owner and (job.owner != owner or job.key != key):
                continue
            if job.lease and job.lease.startswith("wake:") and int(job.lease[5:]) > now:
                continue
            delay = max(0, ctrl.pause-now, job.ready-now)
            job.lease = "wake:"+str(now+delay+30)
            return job.key, delay


async def kick(owner=None, key=None):
    wake = await asyncio.to_thread(next_wake, owner, key)
    if wake:
        from vercel.queue import send
        ticket, delay = wake
        proof = cloud.sign("worker:"+ticket, os.environ["DEMO_PASSWORD_SHA256"])
        await send(TOPIC, {"wake":ticket, "proof":proof}, delay=delay or None,
                   retention=2100, idempotency_key=uuid.uuid4().hex)

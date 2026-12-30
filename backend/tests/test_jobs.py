import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import cloud, jobs, models, quota


@pytest.fixture
def queue(tmp_path, monkeypatch):
    engine = create_engine(os.getenv("QUEUE_TEST_DB") or "sqlite:///" + str(tmp_path/"jobs.db"))
    monkeypatch.setattr(jobs, "Session", sessionmaker(engine, expire_on_commit=False))
    jobs.setup.cache_clear()
    jobs.setup()
    models.Conversation.__table__.create(engine, checkfirst=True)
    with jobs.Session.begin() as db:
        db.query(jobs.Job).delete()
        db.query(jobs.Control).delete()
        db.add(jobs.Control(id=1))
    a = cloud.scope.set("owner-")
    b = quota.identity.set(("network","browser"))
    yield models.Question(prompt="Write an addition function.")
    cloud.scope.reset(a)
    quota.identity.reset(b)
    jobs.setup.cache_clear()
    engine.dispose()


def test_fifo_and_concurrency(queue):
    tickets = []
    for i in range(10):
        cloud.scope.set(f"owner{i}-")
        ticket = jobs.enqueue(queue)
        tickets.append(ticket)
        assert jobs.read(ticket)["stages"][-1].endswith(f"Position {i+1}")
    with ThreadPoolExecutor(10) as pool:
        claims = list(pool.map(lambda _:jobs.claim(), range(10)))
    assert sorted(c[0] for c in claims if isinstance(c,tuple)) == sorted(tickets[:2])
    assert jobs.read(tickets[-1])["stages"][-1].endswith("Position 8")
    with pytest.raises(HTTPException):
        jobs.read(tickets[0],True)
    with pytest.raises(HTTPException):
        jobs.enqueue(queue)


def test_cancellation_and_duplicate(queue):
    key = jobs.enqueue(queue)
    ref = jobs.claim()[:2]
    jobs.read(key,True)
    with pytest.raises(jobs.Stopped):
        jobs.save(ref,queue,{},"")
    assert jobs.claim() is None
    key = jobs.enqueue(queue)
    ref = jobs.claim()[:2]
    jobs.save(ref,queue,{},"text")
    assert jobs.read(key)["state"]=="done"
    with pytest.raises(jobs.Stopped):
        jobs.save(ref,queue,{},"")


def test_adaptive_and_retry(queue):
    jobs.backoff(12)
    key = jobs.enqueue(queue)
    assert isinstance(jobs.claim(),int)
    with jobs.Session.begin() as db:
        ctrl = db.get(jobs.Control,1)
        assert ctrl.capacity==1
        ctrl.pause = 0
    ref = jobs.claim()[:2]
    assert jobs.fail(ref,"busy",True)
    assert isinstance(jobs.claim(),int)
    with jobs.Session.begin() as db:
        db.query(jobs.Job).filter_by(key=key).first().ready=0
    assert not jobs.fail(jobs.claim()[:2],"busy",True)
    for _ in range(6):
        jobs.enqueue(queue)
        jobs.save(jobs.claim()[:2],queue,{},"")
    with jobs.Session() as db:
        assert db.get(jobs.Control,1).capacity==3


def test_detached_work(queue, monkeypatch):
    from backend import workflow
    async def work(q, history, emit):
        await emit("stage","Work")
        await emit("text","Hello")
        return {"answer":"Hello"}
    monkeypatch.setattr(workflow,"workflow",work)
    key = jobs.enqueue(queue)
    asyncio.run(jobs.perform(jobs.claim()))
    state = jobs.read(key)
    assert state["partial"]=="Hello" and state["state"]=="done"
    assert state["result"].startswith("owner-")

def test_worker_handoff_and_watchdog(queue):
    keys = []
    for i in range(5):
        cloud.scope.set(f"u{i}-")
        keys.append(jobs.enqueue(queue))
    first = jobs.claim()
    second = jobs.claim()
    assert jobs.next_wake() is None
    jobs.save(first[:2],queue,{},"")
    assert jobs.next_wake("u3-",keys[3]) is None
    assert jobs.next_wake() == (keys[2],0)
    assert jobs.next_wake() is None
    assert jobs.claim()[0] == keys[2]
    jobs.save(second[:2],queue,{},"")
    assert jobs.next_wake("u3-",keys[3]) == (keys[3],0)

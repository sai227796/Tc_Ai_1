import asyncio
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, text

from backend import quota, models, execution_queue as queue


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(os.getenv("QUEUE_TEST_DB") or "sqlite:///" + str(tmp_path / "queue.db"))
    monkeypatch.setattr(models, "engine", engine)
    quota.setup.cache_clear()
    quota.setup()
    yield engine
    quota.setup.cache_clear()
    engine.dispose()


def test_shared_slots_and_expiry(db):
    with ThreadPoolExecutor(8) as pool:
        positions = list(pool.map(lambda i: queue.update(db, str(i), "join", 1), range(8)))
    assert sorted(positions) == [0,0,1,2,3,4,5,6]
    first = str(positions.index(1))
    second = str(positions.index(2))
    queue.update(db, str(positions.index(0)), "release", 2)
    assert queue.update(db, second, "poll", 2) == 2
    assert queue.update(db, first, "poll", 2) == 0
    assert queue.update(db, second, "poll", 2) == 1
    with db.begin() as conn:
        conn.execute(text("UPDATE execution_queue SET deadline=0"))
    with pytest.raises(queue.QueueBusy):
        queue.update(db, second, "poll", 3)
    assert queue.update(db, "new", "join", 3) == 0
    queue.update(db, "new", "release", 4)


def test_rolling_window(db, monkeypatch):
    monkeypatch.setitem(quota.monthly, "sandbox", 5)
    keys = ("u","net")
    assert quota.charge(db, keys, "sandbox", 3, 10)
    assert not quota.charge(db, keys, "sandbox", 3, 31*86400)
    assert quota.charge(db, keys, "sandbox", 2, 31*86400)
    assert quota.charge(db, keys, "sandbox", 3, 32*86400)


def test_queue_status_and_release(db, monkeypatch):
    async def test():
        messages = []
        async def notify(event, message):
            messages.append(message)
            if "Position" in message:
                await asyncio.to_thread(queue.update, db, "one", "release")
        async def work():
            return {"callback": True}
        async def reserve(kind, amount):
            return True
        monkeypatch.setattr(quota, "reserve", reserve)
        queue.progress.set(notify)
        for ticket in ("one","two"):
            assert queue.update(db, ticket, "join") == 0
        assert await queue.schedule(3, work) == {"callback": True}
        assert messages == ["Waiting for sandbox - Position 1","Running sandbox tests"]
        queue.update(db, "two", "release")
        with db.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM execution_queue")).scalar()==0
    asyncio.run(test())


def test_real_dispatch_entry(monkeypatch):
    import sys
    from types import SimpleNamespace
    from backend import cloud
    monkeypatch.setitem(sys.modules, "vercel", SimpleNamespace(sandbox=None))
    # The sandbox SDK is absent here. Enter the error path without opening a VM.
    result = asyncio.run(cloud.run_cases(SimpleNamespace(language="Python"), [models.Case()], "", None))
    assert result["rows"] == [] and "unverified" in result["error"]

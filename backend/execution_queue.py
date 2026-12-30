"""Ephemeral FIFO leases across serverless instances. Never store program content."""
import asyncio
import time
import uuid
from contextvars import ContextVar

from sqlalchemy import text

from . import quota

progress = ContextVar("execution_progress", default=None)
ACTIVE = 2
PARALLEL_CASES = 3
WAIT_SECONDS = 75
WAITING = 12


class QueueBusy(Exception):
    pass


def update(engine, ticket, action, now=None):
    with engine.begin() as db:
        if engine.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(74291204)"))
            now = int(db.execute(text("SELECT EXTRACT(EPOCH FROM clock_timestamp())")).scalar())
        elif now is None:
            now = int(time.time())
        db.execute(text("DELETE FROM execution_queue WHERE deadline <= :now"), {"now":now})
        params = {"id":ticket, "until":now+20}
        if action == "release":
            db.execute(text("DELETE FROM execution_queue WHERE ticket=:id"), params)
            return
        if action == "join":
            if db.execute(text("SELECT COUNT(*) FROM execution_queue")).scalar() >= ACTIVE + WAITING:
                raise QueueBusy
            db.execute(text("""INSERT INTO execution_queue(ticket,active,deadline)
                VALUES (:id,0,:until)"""), params)
        rows = db.execute(text("SELECT ticket,active FROM execution_queue ORDER BY seq")).all()
        waiting = [key for key, active in rows if not active]
        if ticket not in waiting:
            raise QueueBusy
        position = waiting.index(ticket) + 1
        if position <= ACTIVE - (len(rows) - len(waiting)):
            # Outlive the function deadline plus the longest orphan VM lifetime.
            db.execute(text("UPDATE execution_queue SET active=1,deadline=:expiry WHERE ticket=:id"),
                       {"expiry":now+410,"id":ticket})
            return 0
        db.execute(text("UPDATE execution_queue SET deadline=:until WHERE ticket=:id"), params)
        return position


async def schedule(cases, run):
    from .models import engine
    ticket = uuid.uuid4().hex
    notify = progress.get()
    start = time.monotonic()
    previous = None
    active = False
    try:
        await asyncio.to_thread(quota.setup)
        while True:
            if time.monotonic()-start >= WAIT_SECONDS:
                raise QueueBusy
            position = await asyncio.to_thread(update, engine, ticket,
                                               "join" if previous is None else "poll")
            if not position:
                break
            if notify and position != previous:
                await notify("stage", f"Waiting for sandbox - Position {position}")
            previous = position
            await asyncio.sleep(2)
        if not await quota.reserve("sandbox", cases):
            return {"error":"Sandbox usage limit reached. No tests ran."}
        if notify:
            await notify("stage", "Running sandbox tests")
        active = True
        return await run()
    except asyncio.CancelledError:
        # An interrupted VM may still be shutting down. Keep its lease until expiry.
        if active:
            ticket = None
        raise
    except QueueBusy:
        return {"error":"Sandbox queue busy. Try again later. No tests ran."}
    except Exception:
        return {"error":"Sandbox unavailable. Results are unverified."}
    finally:
        if ticket:
            try:
                await asyncio.shield(asyncio.to_thread(update, engine, ticket, "release"))
            except Exception:
                pass  # Database deadlines reclaim abandoned tickets.

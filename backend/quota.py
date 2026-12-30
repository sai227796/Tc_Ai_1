"""Atomic fixed-window quotas shared by cloud instances. No raw IPs or cookies."""
import asyncio
import ipaddress
import time
from contextvars import ContextVar
from functools import lru_cache
from sqlalchemy import text

identity = ContextVar("quota_identity", default=None)
# Per browser/hour, network/hour, entire project/day (UTC).
limits = {"request": (18, 45, 160), "ai": (45, 90, 180), "sandbox": (48, 96, 180)}


# Count the current UTC day plus 31 previous days to cover billing-cycle offsets.
monthly = {"request": 4000, "ai": 4000, "sandbox": 4000}


@lru_cache
def setup():
    from .models import engine
    with engine.begin() as db:
        if engine.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(74291203)"))
        db.execute(text("""CREATE TABLE IF NOT EXISTS public_usage (
            bucket VARCHAR(100) PRIMARY KEY, used INTEGER NOT NULL, expires BIGINT NOT NULL)"""))

        sequence = "BIGSERIAL" if engine.name == "postgresql" else "INTEGER"
        db.execute(text(f"""CREATE TABLE IF NOT EXISTS execution_queue (
            seq {sequence} PRIMARY KEY, ticket VARCHAR(32) UNIQUE NOT NULL,
            active INTEGER NOT NULL, deadline BIGINT NOT NULL)"""))


class Exhausted(Exception):
    pass


def charge(engine, keys, kind, amount, now):
    windows = (3600, 3600, 86400)
    try:
        with engine.begin() as db:
            db.execute(text("DELETE FROM public_usage WHERE expires <= :now"), {"now": now})
            for subject, window, cap in reversed(list(zip((*keys, "global"), windows, limits[kind]))):
                end = (now // window + 1) * window
                params = dict(bucket=f"{kind}:{subject}:{end}", cost=amount, end=end + (31*86400 if subject=="global" else 0), cap=cap)
                if amount > cap or db.execute(text("""
                    INSERT INTO public_usage(bucket,used,expires) VALUES (:bucket,:cost,:end)
                    ON CONFLICT(bucket) DO UPDATE SET used=public_usage.used + excluded.used, expires=excluded.expires
                    WHERE public_usage.used + excluded.used <= :cap RETURNING used
                """), params).scalar() is None:
                    raise Exhausted
                if subject == "global":
                    # The daily upsert serializes concurrent reservations for this resource.
                    total = db.execute(text("""
                        SELECT SUM(used) FROM public_usage WHERE bucket LIKE :prefix
                    """), {"prefix":kind+":global:%"}).scalar()
                    if total > monthly[kind]:
                        raise Exhausted
        return True
    except Exhausted:
        return False


async def reserve(kind, amount):
    from .models import engine
    if not identity.get():
        return False
    try:
        await asyncio.to_thread(setup)
        return await asyncio.to_thread(charge, engine, identity.get(), kind, amount, int(time.time()))
    except Exception:
        return False


async def admit(req, key, browser):
    from .cloud import sign
    try:
        ip = ipaddress.ip_address(req.headers.get("x-vercel-forwarded-for", "").split(",")[0].strip())
        network = str(ipaddress.ip_network((ip, 64 if ip.version == 6 else 32), strict=False))
    except ValueError:
        network = "unknown"
    identity.set((sign("browser:"+browser, key), sign("network:"+network, key)))
    from .models import engine
    await asyncio.to_thread(setup)
    return await asyncio.to_thread(charge, engine, identity.get(), "request", 1, int(time.time()))


class Limit(Exception):
    def __init__(self, scope, reset=None, status=429):
        from datetime import datetime, timezone
        self.status, self.reset = status, reset
        message = scope
        if reset:
            stamp = datetime.fromtimestamp(reset, timezone.utc)
            message += f" Try again after {stamp:%d %b %Y, %H:%M:%S} UTC."
        super().__init__(message)


def check_ai(engine, keys, now):
    """Read-only admission check. Atomic charge below still guards every actual request."""
    if not keys or len(keys) != 2:
        raise Limit("Browser session unavailable. Reload this page.", status=503)
    hour = (now//3600+1)*3600
    day = (now//86400+1)*86400
    browser, network = (f"ai:{subject}:{hour}" for subject in keys)
    with engine.connect() as db:
        rows = db.execute(text("""
            SELECT bucket,used,expires FROM public_usage WHERE expires>:now AND
            (bucket IN (:browser,:network,'provider:ai') OR bucket LIKE 'ai:global:%')
            ORDER BY expires
        """), dict(now=now,browser=browser,network=network)).all()
    usage = {bucket:used for bucket,used,_ in rows}
    blocks = []
    for bucket, cap, label, reset in zip(
        (browser,network,f"ai:global:{day}"), limits["ai"],
        ("browser hourly","network hourly","site daily"), (hour,hour,day)
    ):
        if usage.get(bucket,0) >= cap:
            blocks.append((reset, f"TrustCode {label} AI allowance used ({cap}/{cap})."))
    total = sum(used for key,used,_ in rows if key.startswith("ai:global:"))
    for key,used,expires in rows:
        if key=="provider:ai":
            blocks.append((expires,"AI provider temporarily unavailable."))
        if key.startswith("ai:global:") and total>=monthly["ai"]:
            total -= used
            if total < monthly["ai"]:
                blocks.append((expires,"TrustCode rolling AI allowance used."))
    if blocks:
        reset, label = max(blocks)
        raise Limit(label, reset)


def cooldown(until):
    from .models import engine
    with engine.begin() as db:
        db.execute(text("""INSERT INTO public_usage(bucket,used,expires)
            VALUES ('provider:ai',1,:until) ON CONFLICT(bucket) DO UPDATE SET
            expires=excluded.expires WHERE public_usage.expires < excluded.expires"""),
            {"until":until})


async def ai_guard(spend=False):
    from .models import engine
    try:
        await asyncio.to_thread(setup)
        now = int(time.time())
        keys = identity.get()
        await asyncio.to_thread(check_ai, engine, keys, now)
        if spend and not await asyncio.to_thread(charge,engine,keys,"ai",1,now):
            await asyncio.to_thread(check_ai,engine,keys,int(time.time()))
            raise Limit("AI capacity changed. Please retry.",status=503)
    except Limit as exc:
        print("AI admission",exc.status,str(exc),flush=True)
        raise
    except Exception:
        print("AI counter unavailable",flush=True)
        raise Limit("Usage accounting unavailable. Try again shortly.", status=503) from None

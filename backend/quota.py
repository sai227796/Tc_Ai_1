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


@lru_cache
def setup():
    from .models import engine
    with engine.begin() as db:
        if engine.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(74291203)"))
        db.execute(text("""CREATE TABLE IF NOT EXISTS public_usage (
            bucket VARCHAR(100) PRIMARY KEY, used INTEGER NOT NULL, expires BIGINT NOT NULL)"""))


class Exhausted(Exception):
    pass


def charge(engine, keys, kind, amount, now):
    windows = (3600, 3600, 86400)
    try:
        with engine.begin() as db:
            db.execute(text("DELETE FROM public_usage WHERE expires <= :now"), {"now": now})
            for subject, window, cap in reversed(list(zip((*keys, "global"), windows, limits[kind]))):
                end = (now // window + 1) * window
                params = dict(bucket=f"{kind}:{subject}:{end}", cost=amount, end=end, cap=cap)
                if amount > cap or db.execute(text("""
                    INSERT INTO public_usage(bucket,used,expires) VALUES (:bucket,:cost,:end)
                    ON CONFLICT(bucket) DO UPDATE SET used=public_usage.used + excluded.used
                    WHERE public_usage.used + excluded.used <= :cap RETURNING used
                """), params).scalar() is None:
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
    return await reserve("request", 1)

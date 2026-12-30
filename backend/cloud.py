"""Private, per-browser demo sessions and disposable offline code execution."""
import asyncio
from contextvars import ContextVar
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import time
from functools import lru_cache
from fastapi.responses import JSONResponse

scope = ContextVar("scope", default="")
cookie = "__Host-trust"
lifetime = 12 * 3600

# Block the exposed test session by authenticated expiry, without storing its cookie.
REVOKED_EXPIRIES = frozenset({1798677114})

def sign(value, key):
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()

def signed_in(req, key):
    raw = req.cookies.get(cookie, "")
    if not re.fullmatch(r"[0-9a-f]{32}\.[0-9]{10}\.[0-9a-f]{64}", raw):
        return False
    token, _, mac = raw.rpartition(".")
    if not key or not token.isascii() or not mac.isascii() or not secrets.compare_digest(sign(token, key), mac):
        return False
    prefix, _, expiry = token.partition(".")
    if int(expiry) in REVOKED_EXPIRIES or int(expiry) <= time.time():
        return False
    scope.set(prefix + "-")
    return True

@lru_cache
def initialize():
    from .models import Base, engine
    Base.metadata.create_all(engine)

async def protect(req, next_handler):
    try:
        response = await authorize(req, next_handler)
    except Exception:
        response = JSONResponse({"detail":"Request failed."},500)
    response.headers["Cache-Control"] = "private, no-store"
    if response.status_code == 401 and cookie in req.cookies:
        response.delete_cookie(cookie, secure=True, httponly=True, samesite="strict")
    return response

async def authorize(req, next_handler):
    key = os.getenv("DEMO_PASSWORD_SHA256", "")
    origin = req.headers.get("origin")
    if origin and origin != "https://" + req.headers.get("host", ""):
        return JSONResponse({"detail":"Invalid origin"},403)
    if req.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return JSONResponse({"detail":"Invalid origin"},403)
    if not key:
        return JSONResponse({"detail":"Session service unavailable."},503)
    if req.url.path == "/api/session" and req.method == "POST":
        response = JSONResponse({"ok":True})
        if not signed_in(req,key):
            token = secrets.token_hex(16) + "." + str(int(time.time()) + lifetime)
            response.set_cookie(cookie, token+"."+sign(token,key), secure=True,
                                httponly=True, samesite="strict", max_age=lifetime)
        return response
    if not signed_in(req,key):
        return JSONResponse({"detail":"Session expired. Reload to start a new session."},401)
    if req.method not in ("GET","HEAD") and int(req.headers.get("content-length") or 0)>400000:
        return JSONResponse({"detail":"Request too large."},413)
    if req.method == "POST":
        from .quota import admit
        try:
            admitted = await admit(req, key, scope.get())
        except Exception:
            return JSONResponse({"detail":"Usage accounting unavailable. Try again shortly."},503)
        if not admitted:
            return JSONResponse({"detail":"Shared or browser usage limit reached. Try later."},
                                429,headers={"Retry-After":"60"})
    if req.url.path in ("/api/chat", "/api/refine", "/api/review") and not os.getenv("GEMINI_API_KEY"):
        return JSONResponse({"detail":"AI is awaiting server configuration. The code playground is available."},503)
    if req.method=="POST" and req.url.path.rstrip("/") in ("/api/chat","/api/refine","/api/review"):
        from .quota import ai_guard, Limit
        try:
            await ai_guard()
        except Limit as exc:
            headers = {"Retry-After":str(max(1,exc.reset-int(time.time())))} if exc.reset else {}
            return JSONResponse({"detail":str(exc)},exc.status,headers=headers)
    if req.url.path.startswith(("/api/chat","/api/refine","/api/history","/api/analytics")):
        if not os.getenv("DATABASE_URL"):
            return JSONResponse({"detail":"Cloud database is not connected yet. The code playground is available."},503)
        try:
            await asyncio.to_thread(initialize)
        except Exception:
            return JSONResponse({"detail":"Database setup failed. Check connection."},503)
    return await next_handler(req)

async def execute(program):
    from .models import Case, supported
    snapshot = os.environ.get("COMPILER_SNAPSHOT")
    if program.language not in supported:
        return {"error":"Independent execution unavailable. No tests ran."}
    harness = (Path(__file__).parent.parent / "sandbox" / "inside.py").read_text()
    cases = program.cases or [Case()]
    from .execution_queue import schedule

    async def run():
        return await run_cases(program, cases, harness, snapshot)
    return await schedule(len(cases), run)


async def run_cases(program, cases, harness, snapshot):
    from vercel import sandbox
    from .execution_queue import PARALLEL_CASES
    slots = asyncio.Semaphore(PARALLEL_CASES)
    async def run_case(case):
        try:
            packages = {"Python":"python3-pytest","C":"gcc libc6-dev","C++":"g++","Java":"openjdk-17-jdk-headless","JavaScript":""}
            setup = packages[program.language] if not snapshot else ""
            async with slots, asyncio.timeout(110):
                async with sandbox.create_sandbox(
                    source=sandbox.SnapshotSource(snapshot_id=snapshot) if snapshot else None,
                    execution_time_limit=100 if setup else 25, persistent=False,
                    network_policy=None if setup else sandbox.NetworkPolicy.deny_all(), region="iad1",
                ) as vm:
                    if setup:
                        # Only fixed OS packages run before egress is disabled.
                        await vm.run_command("/bin/sh", ["-c", "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends " + setup], sudo=True, check=True,kill_after=70)
                        await vm.update_network_policy(sandbox.NetworkPolicy.deny_all())
                    data = json.dumps(dict(language=program.language, code=program.code,
                        input=case.input, function=program.function)).encode()
                    result = await vm.run_command("/usr/bin/setpriv", [
                        "--reuid=nobody","--regid=nogroup","--clear-groups","--no-new-privs",
                        "/usr/bin/env","-i","HOME=/tmp","PATH=/usr/local/bin:/usr/bin:/bin",
                        "/usr/bin/python3","-I","-c", harness], cwd="/tmp",sudo=True,
                        capture_output=True,input=data,kill_after=18)
                    if result.returncode:
                        raise RuntimeError("Harness failure")
                    row=json.loads(result.stdout)
                    passed=False if row["error"] else None if case.expected is None else (
                        row["actual"].rstrip()==case.expected.rstrip())
                    return dict(**case.model_dump(),**row,passed=passed)
        except Exception as exc:
            print("Sandbox failure", flush=True)
            return None
    results = await asyncio.gather(*(run_case(c) for c in cases))
    if None in results:
        # Keep the ordered prefix so expected sources never shift.
        return dict(rows=results[:results.index(None)],syntax=False,
                    error="Cloud execution interrupted. Missing results are unverified.")
    rows = results
    return dict(rows=rows,syntax=all(r["syntax"] for r in rows),warnings=rows[0]["warnings"])

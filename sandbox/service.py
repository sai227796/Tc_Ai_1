import json
import os
import secrets
import subprocess
import threading
import uuid

from fastapi import FastAPI, Header, HTTPException

from backend.models import Case, Program, supported

app = FastAPI(docs_url=None, openapi_url=None)
slot = threading.Lock()


def ready():
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", "trustcode-runner"],
                capture_output=True,
                timeout=4,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


@app.get("/health")
def health():
    return {"ready": ready()}


def isolated(p, c):
    name = "trust-" + uuid.uuid4().hex
    cmd = [
        "docker",
        "run",
        "-i",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=512m",
        "--memory-swap=512m",
        "--cpus=1",
        "--pids-limit=64",
        "--user=65534:65534",
        "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=64m,mode=1777",
        "--ulimit",
        "nofile=128:128",
        "--log-driver=none",
        "trustcode-runner",
    ]
    data = json.dumps(
        dict(code=p.code, language=p.language, function=p.function, input=c.input)
    )
    try:
        proc = subprocess.run(
            cmd, input=data.encode(), capture_output=True, timeout=25, check=True
        )
        r = json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(
                ["docker", "rm", "-f", name], capture_output=True, timeout=12
            )
        except (subprocess.TimeoutExpired, OSError):
            # Docker also has --rm and the inner execution deadline.
            pass
        raise HTTPException(
            504, "Docker container did not finish before the sandbox deadline"
        ) from None
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        raise HTTPException(
            503, "Docker runner could not start or return results"
        ) from None
    passed = (
        False
        if r["error"]
        else None
        if c.expected is None
        else r["actual"].rstrip() == c.expected.rstrip()
    )
    return dict(**c.model_dump(), **r, passed=passed)


@app.post("/run")
def run(p: Program, x_runner: str = Header("")):
    token = os.getenv("RUNNER_TOKEN")
    if not token or not secrets.compare_digest(x_runner, token):
        raise HTTPException(403)
    if p.language not in supported or not ready():
        raise HTTPException(503)
    if not slot.acquire(False):
        raise HTTPException(429)
    try:
        rows = [isolated(p, c) for c in p.cases or [Case()]]
        return dict(
            rows=rows,
            syntax=all(r["syntax"] for r in rows),
            warnings=rows[0]["warnings"],
        )
    finally:
        slot.release()

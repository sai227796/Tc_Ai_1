import ast
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

job = json.load(sys.stdin)
lang = job["language"]
file, check, run = {
    "Python": ("main.py", "", "python3 -I main.py"),
    "Java": (
        "Main.java",
        "javac -J-Xmx128m -J-XX:ActiveProcessorCount=1 -Xlint:all Main.java",
        "java -Xmx128m -XX:ActiveProcessorCount=1 Main",
    ),
    "C": ("main.c", "gcc -Wall -Wextra main.c -lm -o app", "./app"),
    "C++": ("main.cpp", "g++ -Wall -Wextra -std=c++17 main.cpp -o app", "./app"),
    "JavaScript": ("main.js", "node --check main.js", "node main.js"),
}[lang]
code = job["code"]
if job["function"] and lang == "Python":
    code += (
        "\nimport json,sys\nprint(json.dumps("
        + job["function"]
        + "(*json.load(sys.stdin))))"
    )
pathlib.Path(file).write_text(code)
result = dict(actual="", error="", warnings="", syntax=False, ms=0)


def command(cmd, data, limit):
    p = subprocess.Popen(
        cmd.split(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )

    def feed():
        try:
            p.stdin.write(data.encode())
            p.stdin.close()
        except BrokenPipeError:
            pass

    threading.Thread(target=feed, daemon=True).start()
    timer = threading.Timer(limit, lambda: os.killpg(p.pid, 9))
    timer.start()
    try:
        buf = p.stdout.read(8193)
        if len(buf) > 8192:
            os.killpg(p.pid, 9)
            raise ValueError("Output limit exceeded")
        p.wait()
        output = buf.decode(errors="replace")
        if p.returncode == -9:
            raise ValueError("Timeout or resource limit")
        if p.returncode:
            raise ValueError(output or f"Exit {p.returncode}")
        return output
    finally:
        timer.cancel()


try:
    if lang == "Python":
        ast.parse(code)
        compile(code, file, "exec")
    if check:
        result["warnings"] = command(check, "", 6)
    result["syntax"] = True
    start = time.monotonic()
    try:
        if lang == "Python":
            import contextlib
            import io

            import pytest

            class PythonCase:
                def pytest_generate_tests(self, metafunc):
                    if "candidate" in metafunc.fixturenames:
                        metafunc.parametrize("candidate", [self.execute])

                def execute(self):
                    try:
                        result["actual"] = command(run, job["input"], 2)
                    except Exception as exc:
                        result["error"] = str(exc)
                        raise

            pathlib.Path("test_program.py").write_text(
                "def test_execution(candidate): candidate()"
            )
            os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pytest.main(
                    ["-q", "-p", "no:cacheprovider", "test_program.py"],
                    plugins=[PythonCase()],
                )
            if rc and not result["error"]:
                result["error"] = "Python test harness failed"
        else:
            result["actual"] = command(run, job["input"], 2)
    finally:
        result["ms"] = round((time.monotonic() - start) * 1000, 2)
except Exception as e:
    result["error"] = str(e)[:8192]
print(json.dumps(result))

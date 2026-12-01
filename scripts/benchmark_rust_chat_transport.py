"""Compare the Rust and FastAPI chat fixtures over localhost."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

import httpx
from websockets.sync.client import connect

from scripts.record_rust_chat_contract import FRAGMENTS, REPLY, SESSION, TOKEN, fixture_app

LOCAL_ADDRESS = re.compile(r"127\.0\.0\.1:(\d+)")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def python_worker(module, function):
    # Launch the interpreter directly on Windows so terminating the child
    # closes the log even when sys.executable is a virtualenv launcher.
    code = f"import sys; sys.path[:] = {sys.path!r}; from {module} import {function}; {function}()"
    return [sys._base_executable, "-B", "-c", code]


def serve_fastapi():
    import uvicorn

    with fixture_app() as app:
        uvicorn.run(
            app, host="127.0.0.1", port=0, lifespan="off",
            access_log=False, ws_per_message_deflate=False,
        )


@contextmanager
def server(command, *, upstream_port=None, overrides=None, log_on_failure=False,
           on_ready=None, startup_timeout=10, collect_log=None):
    with tempfile.TemporaryDirectory() as scratch:
        log = Path(scratch) / "listener.log"
        env = dict(os.environ, YUNA_TRANSPORT_PORT="0", YUNA_TRANSPORT_TOKEN=TOKEN)
        env.pop("YUNA_TRANSPORT_UPSTREAM_PORT", None)
        env.pop("YUNA_TRANSPORT_ANDROID_READS", None)
        env.pop("YUNA_TRANSPORT_ANDROID_NOTIFICATIONS", None)
        env.pop("YUNA_TRANSPORT_ANDROID_SYNC_WRITES", None)
        env.pop("YUNA_TRANSPORT_ANDROID_MEMORY_WRITES", None)
        env.pop("YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES", None)
        env.pop("YUNA_TRANSPORT_ANDROID_SCREEN", None)
        env.pop("YUNA_TRANSPORT_ANDROID_DEVICE", None)
        env.pop("YUNA_LOCAL_PROVIDER_PORT", None)
        env.pop("YUNA_LOCAL_PROVIDER_MODEL", None)
        env.pop("YUNA_LOCAL_PROVIDER_FALLBACK_PORT", None)
        env.pop("YUNA_LOCAL_PROVIDER_FALLBACK_MODEL", None)
        env.pop("YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE", None)
        env.pop("YUNA_LOCAL_PROVIDER_HISTORY", None)
        env.pop("YUNA_LOCAL_PROVIDER_PERSONA", None)
        env.pop("YUNA_LOCAL_PROVIDER_VISION", None)
        env.pop("YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW", None)
        env.pop("YUNA_LOCAL_PROVIDER_DIRECT_TOKEN_COUNT", None)
        env.pop("YUNA_LOCAL_PROVIDER_CACHE_PROMPT", None)
        env.pop("YUNA_LOCAL_PROVIDER_WARM_PREFIX", None)
        env.pop("YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB", None)
        env.pop("YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT", None)
        env.pop("YUNA_GROQ_MODEL", None)
        env.pop("YUNA_GROQ_SYSTEM_PROMPT_FILE", None)
        env.pop("GROQ_API_KEY", None)
        env.pop("YUNA_GEMINI_MODEL", None)
        env.pop("YUNA_GEMINI_SYSTEM_PROMPT_FILE", None)
        env.pop("YUNA_GEMINI_HISTORY", None)
        env.pop("YUNA_GEMINI_VISION", None)
        env.pop("YUNA_GEMINI_FALLBACK_LOCAL_PORT", None)
        env.pop("YUNA_GEMINI_FALLBACK_LOCAL_MODEL", None)
        env.pop("GEMINI_API_KEY", None)
        if upstream_port is not None:
            env["YUNA_TRANSPORT_UPSTREAM_PORT"] = str(upstream_port)
        env.update(overrides or {})
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        started = time.perf_counter()
        with log.open("wb") as output, subprocess.Popen(
            command, stdout=output, stderr=subprocess.STDOUT, env=env, creationflags=flags
        ) as process:
            try:
                deadline = time.monotonic() + startup_timeout
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("fixture listener exited during startup")
                    output_text = ANSI.sub("", log.read_text(encoding="utf-8", errors="replace"))
                    address = next((match for match in LOCAL_ADDRESS.finditer(output_text) if int(match[1])), None)
                    if address:
                        if on_ready is not None:
                            on_ready(process.pid, (time.perf_counter() - started) * 1000)
                        yield int(address[1])
                        break
                    time.sleep(0.01 if on_ready is not None else 0.05)
                else:
                    raise TimeoutError("fixture listener did not report its loopback port")
            except Exception:
                if log_on_failure:
                    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                    print("\n".join(lines[-18:]), file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                if collect_log is not None:
                    collect_log(ANSI.sub("", log.read_text(encoding="utf-8", errors="replace")))


def summary(samples):
    ordered = sorted(samples)
    return {
        "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3),
    }


def run(port, turns):
    rest_times, first_chunks, ws_times = [], [], []
    path = f"/api/chat/stream?session_id={SESSION}&token={TOKEN}"
    ws_request = json.dumps({"message": "  Chào Yuna  "}, ensure_ascii=False)
    fragments = [fragment for fragment in FRAGMENTS if fragment]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
        for index in range(turns + 10):
            start = time.perf_counter()
            response = client.post("/api/chat", json={"session_id": SESSION, "message": "Chào Yuna"})
            response.raise_for_status()
            body = response.json()
            if body["reply"] != REPLY or body["session_id"] != SESSION:
                raise ValueError("unexpected REST reply")
            if index >= 10:
                rest_times.append((time.perf_counter() - start) * 1000)

    for index in range(turns + 10):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as tcp:
            with connect(
                f"ws://127.0.0.1:{port}{path}", sock=tcp, compression=None,
                open_timeout=5, close_timeout=2,
            ) as ws:
                start = time.perf_counter()
                ws.send(ws_request)
                started = json.loads(ws.recv(timeout=5))
                if started["type"] != "started":
                    raise ValueError("unexpected opening frame")
                for sequence, fragment in enumerate(fragments):
                    chunk = json.loads(ws.recv(timeout=5))
                    if sequence == 0:
                        first = time.perf_counter()
                    if (chunk["type"], chunk["index"], chunk["chunk"]) != ("chunk", sequence, fragment):
                        raise ValueError("unexpected chunk")
                complete = json.loads(ws.recv(timeout=5))
                finished = time.perf_counter()
                if (complete["type"], complete["text"]) != ("complete", REPLY):
                    raise ValueError("unexpected terminal frame")
        if index >= 10:
            first_chunks.append((first - start) * 1000)
            ws_times.append((finished - start) * 1000)
    return {"rest": summary(rest_times), "ws_first_chunk": summary(first_chunks), "ws_complete": summary(ws_times)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("--turns", type=int, default=80)
    parser.add_argument("--with-bridge", action="store_true")
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns must be positive")
    commands = {
        "fastapi": python_worker("scripts.benchmark_rust_chat_transport", "serve_fastapi"),
        "rust": [str(args.rust_binary.resolve(strict=True))],
    }
    data = {"turns_per_route": args.turns, "transport": "loopback"}
    with server(commands["fastapi"]) as upstream:
        data["fastapi"] = run(upstream, args.turns)
        if args.with_bridge:
            with server(commands["rust"], upstream_port=upstream) as port:
                data["rust_bridge"] = run(port, args.turns)
    with server(commands["rust"]) as port:
        data["rust"] = run(port, args.turns)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()

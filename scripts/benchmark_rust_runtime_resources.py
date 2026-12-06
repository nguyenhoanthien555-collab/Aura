"""Measure local fixture process cost and concurrent REST admission."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time

import httpx
import psutil

from scripts.benchmark_rust_chat_transport import python_worker, server, summary
from scripts.record_rust_chat_contract import FixtureRuntime, MESSAGE, REPLY, TOKEN, fixture_app

MIB = 1024 * 1024


def serve_fastapi():
    import uvicorn

    with fixture_app(FixtureRuntime(single_session=False)) as app:
        uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def cpu_seconds(process):
    info = process.cpu_times()
    return info.user + info.system


def load(port, process, workers, attempts_per_worker):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    limit = httpx.Limits(max_connections=workers, max_keepalive_connections=workers)
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", headers=headers, limits=limit,
        trust_env=False, timeout=5.0,
    ) as client:
        gate = threading.Barrier(workers)

        def run(worker):
            gate.wait(timeout=5)
            results = []
            for attempt in range(attempts_per_worker):
                start = time.perf_counter()
                response = client.post(
                    "/api/chat",
                    json={"message": MESSAGE, "session_id": f"bench-{worker}-{attempt}"},
                )
                elapsed = (time.perf_counter() - start) * 1000
                if response.status_code == 200:
                    assert response.json()["reply"] == REPLY
                elif response.status_code != 429:
                    response.raise_for_status()
                    raise AssertionError(f"unexpected response status {response.status_code}")
                results.append((response.status_code, elapsed))
            return results

        done = threading.Event()
        rss_peak = [process.memory_info().rss]

        def sample_rss():
            while not done.wait(0.02):
                rss_peak[0] = max(rss_peak[0], process.memory_info().rss)

        sampler = threading.Thread(target=sample_rss, daemon=True)
        sampler.start()
        cpu_before = cpu_seconds(process)
        started = time.perf_counter()
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = [item for batch in pool.map(run, range(workers)) for item in batch]
        finally:
            done.set()
            sampler.join()
        elapsed = time.perf_counter() - started
        successful = [latency for status, latency in results if status == 200]
        return {
            "requests": dict(Counter(status for status, _ in results)),
            "success_latency": summary(successful) if successful else None,
            "server_cpu_ms": round((cpu_seconds(process) - cpu_before) * 1000, 2),
            "peak_working_set_mib": round(max(rss_peak[0], process.memory_info().rss) / MIB, 2),
            "wall_ms": round(elapsed * 1000, 2),
        }


def measure(command, attempts_per_worker):
    ready = {}

    def record(pid, startup_ms):
        ready.update(pid=pid, startup_ms=round(startup_ms, 2))

    with server(command, on_ready=record) as port:
        process = psutil.Process(ready["pid"])
        time.sleep(0.15)
        before = cpu_seconds(process)
        time.sleep(0.6)
        idle_cpu = (cpu_seconds(process) - before) * 1000
        return {
            "startup_ms": ready["startup_ms"],
            "idle_working_set_mib": round(process.memory_info().rss / MIB, 2),
            "idle_cpu_ms_over_600ms": round(idle_cpu, 2),
            "concurrency": {count: load(port, process, count, attempts_per_worker) for count in (1, 8, 16)},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("--attempts-per-worker", type=int, default=25)
    args = parser.parse_args()
    if args.attempts_per_worker < 1:
        parser.error("--attempts-per-worker must be positive")
    print(json.dumps({
        "fastapi": measure(python_worker("scripts.benchmark_rust_runtime_resources", "serve_fastapi"), args.attempts_per_worker),
        "rust": measure([str(args.rust_binary.resolve(strict=True))], args.attempts_per_worker),
    }, sort_keys=True))


if __name__ == "__main__":
    main()

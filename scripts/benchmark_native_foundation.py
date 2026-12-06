"""Measure the app's existing Python entry points with or without native wheels."""

import argparse
import importlib.util
import json
import math
import platform
import statistics
import sys
from datetime import datetime
from functools import partial
from time import perf_counter_ns

from brain import streaming
from core import observations, temporal
from core.sync import invocation_ledger, models


def backend():
    hooks = (
        streaming.SentenceAggregator is not streaming.PurePythonSentenceAggregator,
        temporal._rust_temporal is not None,
        importlib.util.find_spec("sync_rs") is not None and hasattr(models, "_rust_compute_payload_hash"),
    )
    if all(hooks):
        return "native"
    if not any(hooks):
        return "fallback"
    raise RuntimeError("all three native wheels must be installed together for this benchmark")


def measure(operation, rounds, calls):
    for _ in range(calls):
        operation()
    times = []
    for _ in range(rounds):
        start = perf_counter_ns()
        for _ in range(calls):
            operation()
        times.append((perf_counter_ns() - start) / calls)
    return {
        "median_ns_per_call": round(statistics.median(times), 1),
        "p95_batch_ns_per_call": round(sorted(times)[math.ceil(rounds * 0.95) - 1], 1),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("native", "fallback"), required=True)
    parser.add_argument("--rounds", type=int, default=25)
    parser.add_argument("--calls", type=int, default=2000)
    args = parser.parse_args()
    if args.rounds < 1 or args.calls < 1:
        parser.error("rounds and calls must be positive")
    mode = backend()
    if mode != args.mode:
        parser.error(f"expected {args.mode}, found {mode}")

    fragments = ("Chào anh!", " Phiên bản 2.5", " đã sẵn sàng.", " Mình thử nhé? ", "Hẹn gặp lại 👋")
    payload = {
        "source": "desktop",
        "metadata": {"name": "tiếng Việt", "version": 2, "accepted": True},
        "items": [{"id": i, "labels": ["nháp", "đã lưu"]} for i in range(8)],
    }
    float_payload = {**payload, "metrics": {"confidence": 0.875, "score": 1e-7}}
    cases = {
        "streaming.sentences_of": lambda: list(streaming.sentences_of(fragments)),
        "temporal.canonical_timezone_name": partial(temporal.canonical_timezone_name, " utc "),
        "temporal.part_of_day": partial(temporal.part_of_day, datetime(2026, 11, 30, 12, 30)),
        "temporal.parse_timestamp_iso": partial(temporal.parse_timestamp, "2026-11-30T12:30:59"),
        "sync.compute_payload_hash": partial(models.compute_payload_hash, payload),
        "sync.compute_payload_hash_float": partial(models.compute_payload_hash, float_payload),
        "sync.canonical_request_hash": partial(invocation_ledger.canonical_request_hash, "preview", payload),
        "observations.hash_payload": partial(observations.hash_payload, payload),
    }
    results = {name: measure(operation, args.rounds, args.calls) for name, operation in cases.items()}
    print(json.dumps({
        "mode": mode,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "rounds": args.rounds,
        "calls_per_round": args.calls,
        "operations": results,
    }, indent=2))


if __name__ == "__main__":
    main()

"""Compare first native chat turns with and without startup prefill."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx

from scripts.benchmark_local_chat_provider import (
    ALIAS, PROMPT, choose_port, llama_command, stream, wait_for_model,
)
from scripts.benchmark_rust_chat_transport import server, summary


SLOT_FILE = "static-prefix.bin"


def slot_action(port, action):
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=15) as client:
        response = client.post(f"/slots/0?action={action}", json={"filename": SLOT_FILE})
        response.raise_for_status()
        return response.json()


def provider_settings(args, port, warm):
    return {
        "YUNA_LOCAL_PROVIDER_PORT": str(port),
        "YUNA_LOCAL_PROVIDER_MODEL": ALIAS,
        "YUNA_LOCAL_PROVIDER_CACHE_PROMPT": "1",
        "YUNA_LOCAL_PROVIDER_WARM_PREFIX": "1" if warm else "0",
        "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE": str(args.system_prompt.resolve(strict=True)),
    }


def create_static_slot(args, directory):
    port = choose_port()
    llama = llama_command(args.llama_binary, args.gguf, port, cache_prompt=True)
    llama.extend(["--slot-save-path", str(directory)])
    with server(llama, log_on_failure=True, startup_timeout=25) as bound:
        assert bound == port
        wait_for_model(port)
        # The only model turn is the native startup prefill. No chat request
        # can run before this fixture creates the saved prefix.
        with server(
            [str(args.rust_binary.resolve(strict=True))],
            overrides=provider_settings(args, port, True), log_on_failure=True, startup_timeout=25,
        ):
            result = slot_action(port, "save")
    assert result["n_saved"] > 0
    return {"tokens": result["n_saved"], "bytes": (directory / SLOT_FILE).stat().st_size}


def measure(args, *, warm, slot_directory=None):
    timings = {"startup": [], "ws_first_chunk": [], "ws_complete": [], "startup_plus_first_chunk": []}
    if slot_directory:
        timings["slot_restore"] = []
    replies = []
    for _ in range(args.samples):
        port = choose_port()
        llama = llama_command(args.llama_binary, args.gguf, port, cache_prompt=True)
        native_env = provider_settings(args, port, warm)
        if slot_directory:
            llama.extend(["--slot-save-path", str(slot_directory)])

        def ready(_pid, elapsed_ms):
            timings["startup"].append(elapsed_ms)

        with server(llama, log_on_failure=True, startup_timeout=25) as bound_port:
            assert bound_port == port
            wait_for_model(port)
            restore_elapsed = 0.0
            if slot_directory:
                started = perf_counter()
                restored = slot_action(port, "restore")
                restore_elapsed = (perf_counter() - started) * 1000
                assert restored["n_restored"] > 0
                timings["slot_restore"].append(restore_elapsed)
            with server(
                [str(args.rust_binary.resolve(strict=True))],
                overrides=native_env, on_ready=ready, log_on_failure=True, startup_timeout=25,
            ) as chat_port:
                latency, reply = stream(chat_port, PROMPT, expected_provider="local-openai")
                replies.append(hashlib.sha256(reply.encode("utf-8")).hexdigest())
                for metric, value in latency.items():
                    timings[metric].append(value)
                timings["startup_plus_first_chunk"].append(
                    timings["startup"][-1] + restore_elapsed + latency["ws_first_chunk"],
                )
    return {metric: summary(values) for metric, values in timings.items()}, replies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("system_prompt", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--slot-restore", action="store_true",
                        help="Also benchmark restoring a saved synthetic startup prefix")
    args = parser.parse_args()
    if args.samples < 3:
        parser.error("--samples must be at least 3")
    without, cold_replies = measure(args, warm=False)
    with_prefill, warm_replies = measure(args, warm=True)
    result = {
        "samples_per_mode": args.samples,
        "system_prompt_sha256": hashlib.sha256(args.system_prompt.read_bytes()).hexdigest(),
        "reply_digests_match": cold_replies == warm_replies,
        "startup_prefill_off": without,
        "startup_prefill_on": with_prefill,
        "first_chunk_median_speedup": round(
            without["ws_first_chunk"]["median_ms"] / with_prefill["ws_first_chunk"]["median_ms"], 2,
        ),
    }
    if args.slot_restore:
        with TemporaryDirectory(prefix="yuna-static-prefix-") as scratch:
            directory = Path(scratch)
            result["slot_file"] = create_static_slot(args, directory)
            restored, restored_replies = measure(args, warm=False, slot_directory=directory)
        result["slot_restore"] = restored
        result["slot_restore_reply_digests_match"] = cold_replies == restored_replies
        result["slot_restore_first_chunk_speedup"] = round(
            without["ws_first_chunk"]["median_ms"] / restored["ws_first_chunk"]["median_ms"], 2,
        )
    print(json.dumps(result, indent=2))
    if not result["reply_digests_match"] or not result.get("slot_restore_reply_digests_match", True):
        parser.exit(1, "startup prefill changed a reply digest on this benchmark\n")


if __name__ == "__main__":
    main()

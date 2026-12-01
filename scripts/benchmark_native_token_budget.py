"""Compare llama.cpp token counts and native streaming with one or two preflight calls."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

import httpx

from scripts.benchmark_local_chat_provider import (
    ALIAS, CONTEXT_WINDOW, VARIED_PROMPTS, choose_port, llama_command, stream, wait_for_model,
)
from scripts.benchmark_rust_chat_transport import server, summary


def assert_counts_match(port, system):
    timings = {"legacy": [], "direct": []}
    counts = []
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
        for index in range(24):
            messages = [{"role": "system", "content": system}]
            if index % 2:
                messages.extend([
                    {"role": "user", "content": "Cậu hiểu tiếng Việt chứ?"},
                    {"role": "assistant", "content": "Tớ hiểu."},
                ])
            messages.append({"role": "user", "content": VARIED_PROMPTS[index % len(VARIED_PROMPTS)]})
            chat = {"model": ALIAS, "messages": messages, "stream": True, "temperature": 0, "max_tokens": 128}
            results = {}
            for mode in (("legacy", "direct") if index % 2 else ("direct", "legacy")):
                started = perf_counter()
                if mode == "direct":
                    response = client.post("/v1/chat/completions/input_tokens", json=chat)
                    response.raise_for_status()
                    count = response.json()["input_tokens"]
                else:
                    template = client.post("/apply-template", json={"messages": messages})
                    template.raise_for_status()
                    tokens = client.post("/tokenize", json={
                        "content": template.json()["prompt"], "add_special": True, "parse_special": True,
                    })
                    tokens.raise_for_status()
                    count = len(tokens.json()["tokens"])
                timings[mode].append((perf_counter() - started) * 1000)
                results[mode] = count
            assert results["legacy"] == results["direct"], results
            counts.append(results["direct"])
    return {"samples": len(counts), "min_tokens": min(counts), "max_tokens": max(counts),
            "latency": {mode: summary(values) for mode, values in timings.items()}}


def compare_stream(port_by_mode, turns):
    samples = {mode: {"first_chunk": [], "complete": []} for mode in port_by_mode}
    for index in range(turns + 2):
        prompt = VARIED_PROMPTS[index % len(VARIED_PROMPTS)]
        modes = ("legacy", "direct") if index % 2 else ("direct", "legacy")
        replies = {}
        for mode in modes:
            latency, reply = stream(port_by_mode[mode], prompt, expected_provider="local-openai")
            replies[mode] = hashlib.sha256(reply.encode("utf-8")).digest()
            if index >= 2:
                samples[mode]["first_chunk"].append(latency["ws_first_chunk"])
                samples[mode]["complete"].append(latency["ws_complete"])
        assert replies["legacy"] == replies["direct"], "paired reply digests differ"
    return {mode: {metric: summary(values) for metric, values in metrics.items()}
            for mode, metrics in samples.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("system_prompt", type=Path)
    parser.add_argument("--turns", type=int, default=24)
    args = parser.parse_args()
    if args.turns < 2:
        parser.error("--turns must be at least 2")
    port = choose_port()
    model = llama_command(args.llama_binary, args.gguf, port, cache_prompt=True)
    prompt_path = args.system_prompt.resolve(strict=True)
    binary = [str(args.rust_binary.resolve(strict=True))]
    settings = {
        "YUNA_LOCAL_PROVIDER_PORT": str(port),
        "YUNA_LOCAL_PROVIDER_MODEL": ALIAS,
        "YUNA_LOCAL_PROVIDER_CACHE_PROMPT": "1",
        "YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW": str(CONTEXT_WINDOW),
        "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE": str(prompt_path),
    }
    with server(model, log_on_failure=True, startup_timeout=25) as bound:
        assert bound == port
        wait_for_model(port)
        counts = assert_counts_match(port, prompt_path.read_bytes().decode("utf-8"))
        with (
            server(binary, overrides=settings, log_on_failure=True) as legacy,
            server(binary, overrides={**settings, "YUNA_LOCAL_PROVIDER_DIRECT_TOKEN_COUNT": "1"},
                   log_on_failure=True) as direct,
        ):
            latency = compare_stream({"legacy": legacy, "direct": direct}, args.turns)
    print(json.dumps({"turns_per_mode": args.turns, "exact_token_counts_match": True,
                      "reply_digests_match": True, "preflight": counts, "streaming": latency}, indent=2))


if __name__ == "__main__":
    main()

"""Measure local prefill and user-visible time with the same native chat requests."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from scripts.benchmark_local_chat_provider import ALIAS, VARIED_PROMPTS, choose_port, llama_command, stream, wait_for_model
from scripts.benchmark_rust_chat_transport import server, summary


MODEL_FIELDS = ("cached_tokens", "evaluated_prompt_tokens", "prefill_ms", "generated_tokens", "generation_ms")


def model_events(log):
    fields = "|".join(MODEL_FIELDS)
    return [
        {name: float(value) for name, value in re.findall(fr"({fields})=([0-9.]+)", line)}
        for line in log.splitlines() if "local model timing" in line
    ]


def measure(binary, model_port, prompt_path, turns, prompts, *, cache):
    settings = {
        "YUNA_LOCAL_PROVIDER_PORT": str(model_port),
        "YUNA_LOCAL_PROVIDER_MODEL": ALIAS,
        "YUNA_LOCAL_PROVIDER_CACHE_PROMPT": "1" if cache else "0",
        "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE": str(prompt_path),
    }
    user_latency = {"ws_first_chunk": [], "ws_complete": []}
    hashes = []
    logs = []
    with server([binary], overrides=settings, log_on_failure=True, collect_log=logs.append) as port:
        # Prime the model and exercise the same handshake in both modes.
        stream(port, prompts[0], expected_provider="local-openai")
        for index in range(turns):
            latency, reply = stream(port, prompts[index % len(prompts)], expected_provider="local-openai")
            hashes.append(hashlib.sha256(reply.encode("utf-8")).digest())
            for key, value in latency.items():
                user_latency[key].append(value)
    events = model_events(logs[0])
    if len(events) != turns + 1 or any(event.keys() != set(MODEL_FIELDS) for event in events):
        raise RuntimeError("Expected one complete local model timing record per reply")
    events = events[1:]
    timing = {key: summary(samples) for key, samples in user_latency.items()}
    timing.update({key: summary([event[key] for event in events]) for key in ("prefill_ms", "generation_ms")})
    counts = {key: [int(min(event[key] for event in events)), int(max(event[key] for event in events))]
              for key in ("cached_tokens", "evaluated_prompt_tokens", "generated_tokens")}
    return {"latency": timing, "token_count_range": counts}, hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("system_prompt", type=Path)
    parser.add_argument("--turns", type=int, default=24)
    parser.add_argument("--repeat-one", action="store_true", help="Repeat one identical prompt in both modes")
    args = parser.parse_args()
    prompts = VARIED_PROMPTS[:1] if args.repeat_one else VARIED_PROMPTS
    if args.turns < max(2, len(prompts)):
        parser.error("Use at least two turns and include every benchmark prompt")
    model_port = choose_port()
    model = llama_command(args.llama_binary, args.gguf, model_port, cache_prompt=True)
    binary = args.rust_binary.resolve(strict=True)
    prompt = args.system_prompt.resolve(strict=True)
    with server(model, log_on_failure=True, startup_timeout=25) as bound:
        assert bound == model_port
        wait_for_model(model_port)
        off, off_replies = measure(binary, model_port, prompt, args.turns, prompts, cache=False)
        on, on_replies = measure(binary, model_port, prompt, args.turns, prompts, cache=True)
    ratios = {metric: {statistic: round(off["latency"][metric][statistic] / value, 2)
                       for statistic, value in data.items() if value > 0}
              for metric, data in on["latency"].items()}
    print(json.dumps({
        "turns_per_mode": args.turns, "distinct_prompts": len(prompts), "reply_digests_match": off_replies == on_replies,
        "system_prompt_sha256": hashlib.sha256(prompt.read_bytes()).hexdigest(),
        "cache_off": off, "cache_on": on, "ratios": ratios,
    }, indent=2))
    if off_replies != on_replies:
        parser.exit(1, "Model reply digests differed between cache modes\n")


if __name__ == "__main__":
    main()

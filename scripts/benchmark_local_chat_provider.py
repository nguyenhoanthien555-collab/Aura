"""Measure an existing local model through the Python Brain and Rust chat routes."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import time
from collections import defaultdict
from contextlib import ExitStack
from threading import Lock
from types import SimpleNamespace

import httpx
from websockets.sync.client import connect

from brain.conversation import ConversationManager
from brain.prompt_builder import PromptBuilder
from brain.providers.custom import CustomProvider
from events.bus import EventBus
from scripts.benchmark_rust_chat_transport import python_worker, server, summary
from scripts.record_rust_chat_contract import SESSION, TOKEN, fixture_app
from scripts.verify_rust_chat_bridge import Memory

PROMPT = "Return a short greeting in Vietnamese, one sentence only."
IDENTITY_PROMPT = "Cậu tên gì? Trả lời một câu ngắn bằng tiếng Việt."
VARIED_PROMPTS = (
    PROMPT,
    IDENTITY_PROMPT,
    "Hai cộng ba bằng mấy? Trả lời bằng tiếng Việt.",
    "Nêu một cách chào buổi sáng bằng tiếng Việt.",
    "Giải thích ngắn gọn vì sao cần tưới cây.",
    "Hãy chúc một người bạn học tốt bằng một câu ngắn.",
)
ALIAS = "yuna-local-benchmark"
CONTEXT_WINDOW = 8192
MAX_TOKENS = 128


class AuditedProvider(CustomProvider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.payloads = {}
        self.lock = Lock()
        self.stream_digest = hashlib.sha256()

    def _open(self, payload):
        with self.lock:
            self.payloads["ws" if payload.get("stream") else "rest"] = payload["messages"]
            if payload.get("stream"):
                messages = json.dumps(payload["messages"], ensure_ascii=True, separators=(",", ":"))
                self.stream_digest.update(messages.encode("ascii") + b"\n")
        return super()._open(payload)


def prompt_budget(client, messages):
    rendered = client.post("/apply-template", json={"messages": messages})
    rendered.raise_for_status()
    formatted = rendered.json()["prompt"]
    tokenized = client.post("/tokenize", json={
        "content": formatted, "add_special": False, "parse_special": True,
    })
    tokenized.raise_for_status()
    count = len(tokenized.json()["tokens"])
    return {
        "message_count": len(messages),
        "system_chars": sum(len(msg["content"]) for msg in messages if msg["role"] == "system"),
        "prompt_tokens": count,
        "context_window": CONTEXT_WINDOW,
        "reserved_output_tokens": MAX_TOKENS,
        "headroom_tokens": CONTEXT_WINDOW - MAX_TOKENS - count,
    }


def serve_brain():
    import uvicorn

    port = int(os.environ["YUNA_BENCHMARK_MODEL_PORT"])
    base_url = f"http://127.0.0.1:{port}"
    cache_mode = {"0": False, "1": True}.get(os.environ.get("YUNA_BENCHMARK_REQUEST_CACHE"))
    provider = AuditedProvider(
        model=ALIAS, timeout=30, max_tokens=MAX_TOKENS, temperature=0,
        base_url=f"{base_url}/v1",
        prompt_cache=cache_mode,
    )
    bus = EventBus()
    memory = Memory({"user": 0, "assistant": 0}, Lock())
    conversation = ConversationManager(
        memory=memory,
        builder=PromptBuilder(structured_chat=os.environ.get("YUNA_BENCHMARK_STRUCTURED_CHAT") == "1"),
        llm=provider, events=bus,
    )
    runtime = SimpleNamespace(
        bus=bus, engine=SimpleNamespace(conversation=conversation),
        chat=conversation.chat, chat_stream=conversation.chat_stream,
    )
    with fixture_app(runtime) as app:
        @app.get("/fixture-prompt-budget")
        def audit_prompt():
            with provider.lock:
                payloads = dict(provider.payloads)
            with httpx.Client(base_url=base_url, trust_env=False, timeout=10) as client:
                return {kind: prompt_budget(client, messages) for kind, messages in payloads.items()}

        @app.get("/fixture-prompt-digest")
        def audit_prompt_digest():
            with provider.lock:
                return {"digest": provider.stream_digest.hexdigest()}

        uvicorn.run(
            app, host="127.0.0.1", port=0, lifespan="off",
            access_log=False, ws_per_message_deflate=False,
        )


def choose_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_model(port):
    deadline = time.monotonic() + 45
    with httpx.Client(trust_env=False, timeout=2) as client:
        while time.monotonic() < deadline:
            try:
                response = client.get(f"http://127.0.0.1:{port}/v1/models")
                if response.is_success and any(
                    item["id"] == ALIAS for item in response.json()["data"]
                ):
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.1)
    raise TimeoutError("the local benchmark model did not load")


def rest(client, prompt, session=SESSION, *, expected_provider=None):
    start = time.perf_counter()
    response = client.post("/api/chat", json={"session_id": session, "message": prompt})
    response.raise_for_status()
    body = response.json()
    if expected_provider is not None and body["provider_id"] != expected_provider:
        raise AssertionError("unexpected REST provider")
    text = body["reply"]
    if not text.strip():
        raise ValueError("empty REST reply")
    return {"rest": (time.perf_counter() - start) * 1000}, text


def stream(port, prompt, session=SESSION, *, expected_provider=None):
    path = f"/api/chat/stream?session_id={session}&token={TOKEN}"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as tcp:
        tcp.settimeout(None)
        with connect(
            f"ws://127.0.0.1:{port}{path}", sock=tcp, compression=None,
            open_timeout=5, close_timeout=2,
        ) as ws:
            started = time.perf_counter()
            ws.send(json.dumps({"message": prompt}))
            first = None
            chunks = []
            while True:
                frame = json.loads(ws.recv(timeout=30))
                if frame["type"] == "complete":
                    if expected_provider is not None and frame["provider"] != expected_provider:
                        raise AssertionError("unexpected WebSocket provider")
                    if first is None or not frame["text"].strip():
                        raise ValueError("empty WebSocket reply")
                    final = time.perf_counter()
                    return {
                        "ws_first_chunk": (first - started) * 1000,
                        "ws_complete": (final - started) * 1000,
                    }, frame["text"]
                if frame["type"] == "chunk":
                    if frame["index"] != len(chunks):
                        raise ValueError("unexpected chunk index")
                    if first is None:
                        first = time.perf_counter()
                    chunks.append(frame["chunk"])
                elif frame["type"] != "started":
                    raise ValueError(f"unexpected frame kind: {frame['type']}")


def measure(routes, turns, prompts, expected_name):
    measurements = {name: defaultdict(list) for name in routes}
    replies = {name: {"rest": [], "ws": []} for name in routes}
    identity_matches = []
    with ExitStack() as stack:
        clients = {
            name: stack.enter_context(httpx.Client(
                base_url=f"http://127.0.0.1:{port}", trust_env=False,
                timeout=35, headers={"Authorization": f"Bearer {TOKEN}"},
            ))
            for name, port in routes.items()
        }
        # The short native prompt must not evict the Python Brain's prefix
        # between paired iterations when the model server caches prompts.
        for group in (("fastapi", "bridge"), ("native_text",)):
            for iteration in range(turns + 1):
                names = group[::-1] if iteration % 2 else group
                prompt = prompts[iteration % len(prompts)]
                for name in names:
                    for route, (times, reply) in (
                        ("rest", rest(clients[name], prompt)),
                        ("ws", stream(routes[name], prompt)),
                    ):
                        if iteration:
                            if name == "native_text" and prompt == IDENTITY_PROMPT and expected_name:
                                identity_matches.append(expected_name.casefold() in reply.casefold())
                            replies[name][route].append(hashlib.sha256(reply.encode()).hexdigest())
                            for key, value in times.items():
                                measurements[name][key].append(value)
    return {
        "turns_per_path": turns,
        "prompt_count": len(prompts),
        "model": ALIAS,
        "sampling": {"temperature": 0, "max_tokens": MAX_TOKENS},
        "direct_bridge_replies_match": replies["fastapi"] == replies["bridge"],
        "native_identity_checks": identity_matches,
        "reply_hashes": {
            name: {route: sorted(set(digests)) for route, digests in values.items()}
            for name, values in replies.items()
        },
        "measurements": {
            name: {key: summary(values) for key, values in metric.items()}
            for name, metric in measurements.items()
        },
    }


def compare_request_cache(binary, model_port, turns, prompts):
    metrics = {}
    hashes = {}
    inputs = {}
    worker = python_worker("scripts.benchmark_local_chat_provider", "serve_brain")
    for mode in ("off", "on"):
        settings = {
            "YUNA_BENCHMARK_MODEL_PORT": str(model_port),
            "YUNA_BENCHMARK_STRUCTURED_CHAT": "0",
            "YUNA_BENCHMARK_REQUEST_CACHE": "1" if mode == "on" else "0",
            "CUSTOM_API_KEY": "local",
        }
        values = defaultdict(list)
        hashes[mode] = []
        with server(worker, overrides=settings) as upstream, server([binary], upstream_port=upstream) as port:
            warmup, _ = stream(port, prompts[0])
            for index in range(turns):
                timing, reply = stream(port, prompts[index % len(prompts)])
                for key, value in timing.items():
                    values[key].append(value)
                hashes[mode].append(hashlib.sha256(reply.encode("utf-8")).hexdigest())
            with httpx.Client(base_url=f"http://127.0.0.1:{upstream}", trust_env=False, timeout=10) as client:
                audit = client.get("/fixture-prompt-budget")
                audit.raise_for_status()
                budget = audit.json()["ws"]
                audit = client.get("/fixture-prompt-digest")
                audit.raise_for_status()
                inputs[mode] = audit.json()["digest"]
        metrics[mode] = {
            "warmup_ms": {key: round(value, 3) for key, value in warmup.items()},
            "prompt_budget": budget,
            **{key: summary(samples) for key, samples in values.items()},
        }
    ratios = {
        key: {aggregation: round(metrics["off"][key][aggregation] / on_value, 2)
              for aggregation, on_value in metrics["on"][key].items()}
        for key in ("ws_first_chunk", "ws_complete")
    }
    return {
        "model": ALIAS, "turns_per_mode": turns, "prompt_count": len(prompts),
        "sampling": {"temperature": 0, "max_tokens": MAX_TOKENS},
        "input_message_digests_match": inputs["off"] == inputs["on"],
        "reply_digests_match": hashes["off"] == hashes["on"],
        "measurements": metrics, "speedup_off_over_on": ratios,
    }


def llama_command(binary, gguf, port, cache_prompt):
    return [
        str(binary.resolve(strict=True)), "-m", str(gguf.resolve(strict=True)),
        "--host", "127.0.0.1", "--port", str(port), "--alias", ALIAS,
        "--ctx-size", str(CONTEXT_WINDOW), "--parallel", "1", "--gpu-layers", "99",
        "--reasoning", "off", "--no-ui",
        "--cache-prompt" if cache_prompt else "--no-cache-prompt",
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("--turns", type=int, default=8)
    parser.add_argument("--cache-prompt", action="store_true")
    parser.add_argument(
        "--request-cache", choices=("on", "off"),
        help="Override llama.cpp prompt caching on Python Brain requests",
    )
    parser.add_argument(
        "--compare-request-cache", action="store_true",
        help="Compare the same prompts through Rust bridge and Python Brain, cache off versus on",
    )
    parser.add_argument("--native-system-prompt", type=Path)
    parser.add_argument("--varied-prompts", action="store_true")
    parser.add_argument("--expect-native-name")
    parser.add_argument("--structured-python-prompt", action="store_true")
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns must be positive")
    if args.compare_request_cache and any((
        args.request_cache, args.native_system_prompt, args.expect_native_name, args.structured_python_prompt,
    )):
        parser.error("--compare-request-cache measures the default Python Brain through the bridge")
    if args.expect_native_name and (args.native_system_prompt is None or not args.varied_prompts):
        parser.error("--expect-native-name requires --native-system-prompt and --varied-prompts")
    model_port = choose_port()
    llama = llama_command(args.llama_binary, args.gguf, model_port, args.cache_prompt or args.compare_request_cache)
    rust = [str(args.rust_binary.resolve(strict=True))]
    prompts = VARIED_PROMPTS if args.varied_prompts else (PROMPT,)
    if args.compare_request_cache:
        with server(llama, log_on_failure=True) as llama_port:
            if llama_port != model_port:
                raise RuntimeError("llama.cpp reported an unexpected port")
            wait_for_model(model_port)
            result = compare_request_cache(rust[0], model_port, args.turns, prompts)
        print(json.dumps(result, indent=2))
        if not result["input_message_digests_match"] or not result["reply_digests_match"]:
            parser.exit(1, "input messages or model replies differed on this benchmark\n")
        return
    fastapi = python_worker("scripts.benchmark_local_chat_provider", "serve_brain")
    port = str(model_port)
    native_settings = {"YUNA_LOCAL_PROVIDER_PORT": port, "YUNA_LOCAL_PROVIDER_MODEL": ALIAS}
    if args.native_system_prompt is not None:
        native_settings["YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE"] = str(
            args.native_system_prompt.resolve(strict=True)
        )
    with (
        server(llama, log_on_failure=True) as llama_port,
        server(fastapi, overrides={
            "YUNA_BENCHMARK_MODEL_PORT": port,
            "YUNA_BENCHMARK_STRUCTURED_CHAT": "1" if args.structured_python_prompt else "0",
            "CUSTOM_API_KEY": "local",
            "YUNA_BENCHMARK_REQUEST_CACHE": {None: "", "on": "1", "off": "0"}[args.request_cache],
        },
               log_on_failure=True) as python_port,
        server(rust, upstream_port=python_port) as bridge_port,
        server(rust, overrides=native_settings) as native_port,
    ):
        if llama_port != model_port:
            raise RuntimeError("llama.cpp reported an unexpected port")
        wait_for_model(model_port)
        result = measure(
            {"fastapi": python_port, "bridge": bridge_port, "native_text": native_port},
            args.turns, prompts, args.expect_native_name,
        )
        result["cache_prompt"] = args.cache_prompt
        result["request_cache"] = args.request_cache
        result["structured_python_prompt"] = args.structured_python_prompt
        result["native_system_prompt"] = args.native_system_prompt is not None
        if args.native_system_prompt is not None:
            result["native_system_prompt_sha256"] = hashlib.sha256(
                args.native_system_prompt.read_bytes()
            ).hexdigest()
        with httpx.Client(trust_env=False, timeout=15) as client:
            audit = client.get(f"http://127.0.0.1:{python_port}/fixture-prompt-budget")
            audit.raise_for_status()
            result["prompt_budget"] = audit.json()
            if set(result["prompt_budget"]) != {"rest", "ws"}:
                raise ValueError("expected prompt counts for both chat routes")
    print(json.dumps(result, indent=2))
    if not result["direct_bridge_replies_match"] or (
        args.expect_native_name and
        (not result["native_identity_checks"] or not all(result["native_identity_checks"]))
    ):
        parser.exit(1, "model output differed from the selected benchmark contract\n")


if __name__ == "__main__":
    main()

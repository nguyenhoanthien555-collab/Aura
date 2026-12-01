"""Verify native session history with an existing llama.cpp model."""

import argparse
import json
import socket
import sqlite3
import tempfile
from contextlib import ExitStack
from pathlib import Path

import httpx

from scripts.benchmark_local_chat_provider import ALIAS, choose_port, llama_command, rest, stream, wait_for_model
from scripts.benchmark_rust_chat_transport import server
from scripts.record_rust_chat_contract import TOKEN


def verify(port, provider, legacy_fixture=False, context_window=None):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    prompt = "Which fruit did I ask you to remember? If I did not ask, reply unknown."
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False, timeout=35) as client:
        rest(client, "Remember our fruit is mango. Reply with OK.", "rest-seeded", expected_provider=provider)
        _, via_ws = stream(port, prompt, "rest-seeded", expected_provider=provider)
        stream(port, "Remember our fruit is papaya. Reply with OK.", "ws-seeded", expected_provider=provider)
        _, via_rest = rest(client, prompt, "ws-seeded", expected_provider=provider)
        _, independent = rest(client, prompt, "independent", expected_provider=provider)
        if legacy_fixture:
            _, legacy = rest(client, prompt, "legacy-seeded", expected_provider=provider)
        if context_window is not None:
            overflow = client.post("/api/chat", json={"message": " orchard" * context_window})
            assert overflow.status_code == 422
            assert overflow.json()["detail"]["error"] == "context_length_exceeded"

    checks = {
        "rest_to_websocket": "mango" in via_ws.casefold() and "papaya" not in via_ws.casefold(),
        "websocket_to_rest": "papaya" in via_rest.casefold() and "mango" not in via_rest.casefold(),
        "independent_session": independent.strip().rstrip(".").casefold() == "unknown",
    }
    if legacy_fixture:
        checks["legacy_session"] = "peach" in legacy.casefold()
    if context_window is not None:
        checks["oversized_current_turn_rejected"] = True
    if not all(checks.values()):
        raise AssertionError(checks)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("--failover", action="store_true")
    parser.add_argument("--legacy-fixture", action="store_true")
    parser.add_argument("--context-window", type=int, choices=range(256, 1025), metavar="256..1024")
    args = parser.parse_args()
    port = choose_port()
    with ExitStack() as stack:
        model_port = stack.enter_context(
            server(llama_command(args.llama_binary, args.gguf, port, True))
        )
        settings = {
            "YUNA_LOCAL_PROVIDER_PORT": str(port),
            "YUNA_LOCAL_PROVIDER_MODEL": ALIAS,
            "YUNA_LOCAL_PROVIDER_HISTORY": "1",
        }
        provider = "local-openai"
        if args.context_window is not None:
            settings["YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW"] = str(args.context_window)
        if args.legacy_fixture:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="yuna-history-"))
            path = Path(directory) / "memory.db"
            database = sqlite3.connect(path)
            try:
                database.executescript(
                    "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, "
                    "role TEXT, content TEXT, timestamp TEXT); "
                    "INSERT INTO messages VALUES "
                    "(1, 'legacy-seeded', 'user', 'Remember our fruit is peach. Reply with OK.', '2026-11-30'), "
                    "(2, 'legacy-seeded', 'assistant', 'OK', '2026-11-30');"
                )
                if args.context_window is not None:
                    database.executemany(
                        "INSERT INTO messages VALUES (?, 'legacy-seeded', ?, ?, '2026-11-29')",
                        [
                            (-2, "user", " orchard" * args.context_window),
                            (-1, "assistant", "OK"),
                        ],
                    )
                    database.commit()
            finally:
                database.close()
            original = path.read_bytes()
            settings["YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB"] = str(path)
        if args.failover:
            # Reserve an unused TCP port without listening so the primary
            # fails locally while the fallback must serve every turn.
            unavailable = stack.enter_context(socket.socket())
            unavailable.bind(("127.0.0.1", 0))
            settings.update(
                YUNA_LOCAL_PROVIDER_PORT=str(unavailable.getsockname()[1]),
                YUNA_LOCAL_PROVIDER_FALLBACK_PORT=str(port),
                YUNA_LOCAL_PROVIDER_FALLBACK_MODEL=ALIAS,
            )
            provider = "local-openai-fallback"
        rust_port = stack.enter_context(
            server([str(args.rust_binary.resolve(strict=True))], overrides=settings)
        )
        if model_port != port:
            raise RuntimeError("llama.cpp reported an unexpected port")
        wait_for_model(port)
        checks = verify(rust_port, provider, args.legacy_fixture, args.context_window)
        if args.legacy_fixture:
            checks["legacy_file_bytes_preserved"] = path.read_bytes() == original
            assert checks["legacy_file_bytes_preserved"]
        checks["provider"] = provider
    print(json.dumps(checks, sort_keys=True))


if __name__ == "__main__":
    main()

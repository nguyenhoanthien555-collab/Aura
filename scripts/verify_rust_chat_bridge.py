"""Verify the Rust bridge against a real ConversationManager on loopback."""

import argparse
import json
from pathlib import Path
import socket
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from websockets.exceptions import ConnectionClosedOK, InvalidStatus
from websockets.sync.client import connect

from brain.conversation import ConversationManager
from brain.prompt_builder import PromptBuilder
from events.bus import EventBus
from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import FRAGMENTS, REPLY, SESSION, TOKEN, fixture_app
from server.errors import ProviderUnavailableError
from server.routes import health


class CountingProvider:
    provider_name = "fixture"

    def __init__(self, counters, lock):
        self.counters = counters
        self.lock = lock

    def generate(self, prompt):
        with self.lock:
            self.counters["generate"] += 1
        if "fixture unavailable" in prompt:
            raise ProviderUnavailableError("fixture internal diagnostic")
        return REPLY

    def stream(self, prompt):
        with self.lock:
            self.counters["stream"] += 1
        yield from FRAGMENTS


class Memory:
    def __init__(self, counters, lock):
        self.counters = counters
        self.lock = lock

    def get_recent(self, limit=20):
        return []

    def save(self, role, content):
        with self.lock:
            self.counters[role] += 1


def serve_brain():
    import uvicorn

    lock = Lock()
    counts = {"generate": 0, "stream": 0, "user": 0, "assistant": 0}
    bus = EventBus()
    conversation = ConversationManager(
        memory=Memory(counts, lock),
        builder=PromptBuilder(),
        llm=CountingProvider(counts, lock),
        events=bus,
    )
    runtime = SimpleNamespace(
        bus=bus,
        engine=SimpleNamespace(conversation=conversation),
        chat=conversation.chat,
        chat_stream=conversation.chat_stream,
        health_status=lambda: {"status": "healthy", "version": "fixture", "uptime_seconds": 0, "runtime": {}},
        readiness=lambda: {
            "ready": False, "llm_provider": "fixture",
            "problems": ["runtime has not finished starting"],
        },
    )
    with fixture_app(runtime) as app, patch.object(health, "get_runtime", return_value=runtime):
        app.include_router(health.router)
        @app.get("/fixture-counts")
        def snapshot():
            with lock:
                return dict(counts)

        uvicorn.run(
            app, host="127.0.0.1", port=0, lifespan="off",
            access_log=False, ws_per_message_deflate=False,
        )


def verify(port, upstream):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    payload = {
        "session_id": SESSION,
        "message": "Chào Yuna",
        "context": {"message_id": "bridge-rest-message"},
    }
    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, trust_env=False) as client:
        unauthenticated = client.get("/api/health")
        assert unauthenticated.status_code == 401
        assert unauthenticated.headers["WWW-Authenticate"] == "Bearer"
        health_response = client.get("/api/health", headers=headers)
        health_response.raise_for_status()
        assert health_response.json() == {
            "status": "healthy", "version": "fixture", "uptime_seconds": 0, "runtime": {},
        }
        readiness = client.get("/api/ready")
        assert readiness.status_code == 503
        assert readiness.json() == {
            "ready": False, "llm_provider": "fixture",
            "problems": ["runtime has not finished starting"],
        }

        rejected = client.post("/api/chat", json=payload)
        assert rejected.status_code == 401 and rejected.headers["WWW-Authenticate"] == "Bearer"
        invalid = client.post("/api/chat", json={"message": ""}, headers=headers)
        assert invalid.status_code == 422
        response = client.post("/api/chat", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        assert data["reply"] == REPLY and data["session_id"] == SESSION
        assert data["message_id"] == "bridge-rest-message"
        assert data["metadata"]["provider"] == "fixture"
        failure = client.post("/api/chat", json={**payload, "message": "fixture unavailable"}, headers=headers)
        assert failure.status_code == 503, failure.status_code
        assert failure.json()["detail"]["error"] == "provider_unavailable"
        assert "fixture internal diagnostic" not in failure.text
        assert client.get("/fixture-counts").status_code == 404

    url = f"ws://127.0.0.1:{port}/api/chat/stream?session_id={SESSION}"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as tcp:
            with connect(url, sock=tcp, compression=None, open_timeout=5):
                raise AssertionError("missing query token accepted")
    except InvalidStatus as rejection:
        assert rejection.response.status_code == 403

    with socket.create_connection(("127.0.0.1", port), timeout=5) as tcp:
        with connect(f"{url}&token={TOKEN}", sock=tcp, compression=None, open_timeout=5) as ws:
            ws.send(json.dumps({"message": "Chào Yuna"}))
            frames = [json.loads(ws.recv(timeout=5)) for _ in range(4)]
            assert [frame["type"] for frame in frames] == ["started", "chunk", "chunk", "complete"]
            assert len({frame["message_id"] for frame in frames}) == 1
            assert {frame["session_id"] for frame in frames} == {SESSION}
            assert [frame["index"] for frame in frames[1:3]] == [0, 1]
            assert "".join(frame["chunk"] for frame in frames[1:3]) == REPLY
            assert frames[-1]["text"] == REPLY
            try:
                ws.recv(timeout=5)
                raise AssertionError("unexpected frame after complete")
            except ConnectionClosedOK:
                pass

    count_url = f"http://127.0.0.1:{upstream}/fixture-counts"
    with httpx.Client(trust_env=False) as client:
        counts = client.get(count_url).json()
    assert counts == {"generate": 2, "stream": 1, "user": 2, "assistant": 2}, counts
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    brain = python_worker("scripts.verify_rust_chat_bridge", "serve_brain")
    bridge = [str(args.rust_binary.resolve(strict=True))]
    with server(brain) as upstream, server(bridge, upstream_port=upstream) as port:
        print(json.dumps(verify(port, upstream), sort_keys=True))


if __name__ == "__main__":
    main()

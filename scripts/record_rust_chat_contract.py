"""Capture the Android-facing text chat contract from the FastAPI routes."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from events.bus import EventBus
from events.types import StreamFinishedEvent
from server import auth
from server.routes import chat, ws_chat
from server.session import SessionManager

TOKEN = "fixture-token"
SESSION = "fixture-session"
MESSAGE = "Chào Yuna"
FRAGMENTS = ("Tớ nghe", "", " cậu đây 👋.")
REPLY = "".join(FRAGMENTS)


class FixtureRuntime:
    def __init__(self, *, single_session=True):
        self.single_session = single_session
        self.bus = EventBus()
        self.engine = SimpleNamespace(
            conversation=SimpleNamespace(llm=SimpleNamespace(provider_name="fixture", model_name="fixture-v1"))
        )

    def chat(self, message, **kwargs):
        assert message == MESSAGE
        assert not self.single_session or kwargs["session_id"] == SESSION
        return SimpleNamespace(text=REPLY)

    def chat_stream(self, message, *, session_id, **_):
        assert message == MESSAGE
        assert not self.single_session or session_id == SESSION
        yield from FRAGMENTS
        self.bus.publish(StreamFinishedEvent(text=REPLY, session_id=session_id, chunks=2))


@contextmanager
def fixture_app(runtime=None):
    app = FastAPI()
    app.include_router(chat.router)
    app.include_router(ws_chat.router)
    config = SimpleNamespace(auth_token=TOKEN, max_message_length=8000)
    if runtime is None:
        runtime = FixtureRuntime()
    sessions = SessionManager()
    with (
        patch.object(auth, "settings", config),
        patch.object(ws_chat, "settings", config),
        patch.object(chat, "get_runtime", return_value=runtime),
        patch.object(ws_chat, "get_runtime", return_value=runtime),
        patch.object(chat, "session_manager", sessions),
        patch.object(ws_chat, "session_manager", sessions),
        patch.object(ws_chat, "emit_trace"),
    ):
        yield app


def capture():
    rest_request = {
        "message": "Chào Yuna",
        "session_id": SESSION,
        "context": {"message_id": "fixture-rest-message"},
    }
    ws_request = {"message": "  Chào Yuna  ", "context": {}, "metadata": {}}
    path = f"/api/chat/stream?session_id={SESSION}&token={TOKEN}"
    headers = {"Authorization": f"Bearer {TOKEN}"}

    with fixture_app() as app, TestClient(app) as client:
        rest = client.post("/api/chat", json=rest_request, headers=headers)
        rest.raise_for_status()
        body = rest.json()
        rest_projection = {key: body[key] for key in ("session_id", "message_id", "reply")}
        rest_projection["metadata"] = {"provider": body["metadata"]["provider"]}

        with client.websocket_connect(path) as ws:
            ws.send_json(ws_request)
            received = []
            for _ in range(4):
                frame = ws.receive_json()
                assert frame["message_id"]
                assert frame["session_id"] == SESSION
                received.append(frame)
            assert [frame["type"] for frame in received] == ["started", "chunk", "chunk", "complete"]
            assert len({frame["message_id"] for frame in received}) == 1
            assert received[-1]["first_chunk_seconds"] <= received[-1]["elapsed_seconds"]
            ws_frames = [
                {key: frame[key] for key in ("type", "session_id", "chunk", "index", "text", "total_chunks")
                 if key in frame}
                for frame in received
            ]

        ws_errors = []
        for raw in ("{", '{"message":"   "}', json.dumps({"message": "x" * 8001})):
            with client.websocket_connect(path) as ws:
                ws.send_text(raw)
                error = ws.receive_json()
                assert error["message_id"]
                assert error["session_id"] == SESSION
                ws_errors.append(error["error"])

        invalid = client.post("/api/chat", json={"message": ""}, headers=headers)
        assert invalid.status_code == 422
        rejected = client.post("/api/chat", json=rest_request)
        assert rejected.status_code == 401
        assert rejected.headers["WWW-Authenticate"] == "Bearer"
        return {
            "rest": {"request": rest_request, "response": rest_projection, "empty_status": invalid.status_code},
            "ws": {"session_id": SESSION, "request": ws_request, "frames": ws_frames, "errors": ws_errors},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    value = capture()
    if args.check:
        if value != json.loads(args.output.read_text(encoding="utf-8")):
            parser.exit(1, "FastAPI chat contract differs from the committed fixture\n")
        return
    args.output.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

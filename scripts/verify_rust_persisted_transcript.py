"""Exercise native REST and WebSocket transcript persistence on disposable SQLite."""

import argparse
import asyncio
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from websockets.sync.client import connect

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import SESSION, TOKEN
from scripts.verify_rust_memory_migration import inspect


def serve_model():
    import uvicorn

    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def completion(request: dict):
        messages = request["messages"]
        question = messages[-1]["content"]
        if question == "inspect history":
            assert [(row["role"], row["content"]) for row in messages[-3:-1]] == [
                ("user", "first question"), ("assistant", "fixed reply"),
            ]
        reply = "reject storage" if question == "storage failure" else "fixed reply"

        async def stream():
            frame = {"choices": [{"delta": {"content": reply}}]}
            yield f"data: {json.dumps(frame)}\n\n"
            if question == "interrupt":
                await asyncio.sleep(30)
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream")

    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def transcript(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        return connection.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id", (SESSION,)
        ).fetchall()


def send_rest(port, message, status=200, session=SESSION):
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
        response = client.post(
            "/api/chat", headers={"Authorization": f"Bearer {TOKEN}"},
            json={"session_id": session, "message": message},
        )
        assert response.status_code == status, response.text
        return response.json()


@contextmanager
def websocket_turn(port, message):
    address = f"ws://127.0.0.1:{port}/api/chat/stream?session_id={SESSION}"
    with connect(address, additional_headers={"Authorization": f"Bearer {TOKEN}"}, open_timeout=5) as ws:
        ws.send(json.dumps({"message": message}))
        assert json.loads(ws.recv(timeout=5))["type"] == "started"
        assert json.loads(ws.recv(timeout=5))["type"] == "chunk"
        yield ws


def send_ws(port, message, interrupt=False):
    with websocket_turn(port, message) as ws:
        if interrupt:
            ws.send('{"type":"interrupt"}')
        terminal = json.loads(ws.recv(timeout=5))
        assert terminal["type"] == ("interrupted" if interrupt else "complete")


def model_settings(path, model_port):
    return {
        "YUNA_LOCAL_PROVIDER_PORT": str(model_port),
        "YUNA_LOCAL_PROVIDER_MODEL": "fixture",
        "YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB": str(path),
        "YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT": "1",
    }


def verify(binary, path, model_port):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(
            "PRAGMA journal_mode=WAL;"
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,"
            " content TEXT NOT NULL CHECK (content != 'reject storage'), timestamp TEXT NOT NULL);"
            "INSERT INTO messages VALUES (42, 'other', 'user', 'sentinel', 'legacy');"
        )
    settings = model_settings(path, model_port)
    read_only = {**settings, "YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT": "0"}
    with server([binary], overrides=read_only, log_on_failure=True) as port:
        send_rest(port, "read-only path")
        assert transcript(path) == []

    with server([binary], overrides=settings, log_on_failure=True) as port:
        assert send_rest(port, "first question")["reply"] == "fixed reply"
        assert transcript(path) == [("user", "first question"), ("assistant", "fixed reply")]

    with server([binary], overrides=settings, log_on_failure=True) as port:
        send_ws(port, "inspect history")
        send_ws(port, "interrupt", interrupt=True)
        with websocket_turn(port, "interrupt") as superseded:
            send_rest(port, "replacement")
            assert json.loads(superseded.recv(timeout=5))["type"] == "interrupted"
        failure = send_rest(port, "storage failure", status=500)
        assert failure["detail"]["error"] == "chat_failed"
        with websocket_turn(port, "storage failure") as failed:
            frame = json.loads(failed.recv(timeout=5))
            assert frame["type"] == "error" and frame["error"] == "stream_failed"
        assert transcript(path) == [
            ("user", "first question"), ("assistant", "fixed reply"),
            ("user", "inspect history"), ("assistant", "fixed reply"),
            ("user", "replacement"), ("assistant", "fixed reply"),
        ]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        assert connection.execute("SELECT content FROM messages WHERE id = 42").fetchone() == ("sentinel",)


def verify_backup(binary, source, copy, model_port):
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin,
        closing(sqlite3.connect(copy)) as destination,
    ):
        origin.execute("PRAGMA query_only=ON")
        origin.backup(destination)
    schema, before, healthy, version = inspect(copy)
    assert healthy
    with server([binary], overrides=model_settings(copy, model_port), log_on_failure=True) as port:
        session = f"transcript-rehearsal-{uuid4()}"
        send_rest(port, "rehearsal", session=session)
    new_schema, after, healthy, new_version = inspect(copy)
    assert healthy and new_version == version and new_schema == schema
    retained = before.pop("messages")
    messages = after.pop("messages")
    assert before == after
    assert not (retained - messages) and sum((messages - retained).values()) == 2
    return {"original_rows_verified": sum(sum(rows.values()) for rows in before.values()) + sum(retained.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("--source", type=Path, help="Rehearse against a read-only online backup")
    args = parser.parse_args()
    binary = args.rust_binary.resolve(strict=True)
    worker = python_worker("scripts.verify_rust_persisted_transcript", "serve_model")
    result = {"rest_commit": "pass", "ws_restart_history": "pass",
              "interrupted_turn": "pass", "failed_write_rollback": "pass"}
    with TemporaryDirectory() as directory, server(worker, log_on_failure=True) as model_port:
        verify(binary, Path(directory) / "fixture.db", model_port)
        if args.source:
            result.update(verify_backup(binary, args.source.resolve(strict=True), Path(directory) / "copy.db", model_port))
    print(json.dumps(result))


if __name__ == "__main__":
    main()

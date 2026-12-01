"""Exercise native per-turn persona through REST, WebSocket and local failover."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from brain.message import Message
from brain.persona import resolve, render
from brain.prompt_builder import PromptBuilder
from scripts.benchmark_local_chat_provider import choose_port, stream
from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


REPLY = "tớ xem rồi"
TURNS = [
    ("a", "cậu xem giúp tớ"),
    ("a", "hello-a"),
    ("b", "bro kiểm tra code"),
    ("b", "hello-b"),
    ("a", "đừng gọi tớ là bro, gọi tớ là cậu"),
    ("a", "mệt quá, traceback"),
]


def expected():
    histories = {}
    outputs = {}
    builder = PromptBuilder(
        system=SimpleNamespace(load=lambda: "Standing instructions."),
        personality=SimpleNamespace(load=lambda: "Name: Aura"),
        structured_chat=True,
    )
    for session, text in TURNS:
        history = histories.setdefault(session, [])
        system, messages = builder.build(
            history, Message("user", text), persona=render(resolve(history, text)),
        ).model_input()
        outputs[text] = [{"role": "system", "content": system}] + [
            {"role": m.role, "content": m.content} for m in messages
        ]
        history.extend([Message("user", text), Message("assistant", REPLY)])
    return outputs


def serve_model():
    import uvicorn

    payloads = expected()
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def completion(request: dict):
        question = request["messages"][-1]["content"]
        assert request["messages"] == payloads[question]

        async def chunks():
            yield "data: " + json.dumps({"choices": [{"delta": {"content": REPLY}}]}) + "\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    binary = args.rust_binary.resolve(strict=True)
    worker = python_worker("scripts.verify_native_persona_turns", "serve_model")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "system.md").write_text("Standing instructions.", encoding="utf-8")
        (root / "personality.md").write_text("Name: Aura", encoding="utf-8")
        with server(worker, log_on_failure=True) as model_port:
            for fallback in (False, True):
                settings = {
                    "YUNA_LOCAL_PROVIDER_PORT": str(choose_port() if fallback else model_port),
                    "YUNA_LOCAL_PROVIDER_MODEL": "fixture",
                    "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE": str(root),
                    "YUNA_LOCAL_PROVIDER_PERSONA": "1",
                    "YUNA_LOCAL_PROVIDER_HISTORY": "1",
                }
                if fallback:
                    settings.update(YUNA_LOCAL_PROVIDER_FALLBACK_PORT=str(model_port),
                                    YUNA_LOCAL_PROVIDER_FALLBACK_MODEL="fixture")
                with server([str(binary)], overrides=settings, log_on_failure=True) as port:
                    provider = "local-openai-fallback" if fallback else "local-openai"
                    with httpx.Client(trust_env=False) as client:
                        for index, (session, text) in enumerate(TURNS):
                            if index % 2:
                                _, reply = stream(port, text, session=session, expected_provider=provider)
                                assert reply == REPLY
                            else:
                                response = client.post(
                                    f"http://127.0.0.1:{port}/api/chat",
                                    headers={"Authorization": f"Bearer {TOKEN}"},
                                    json={"message": text, "session_id": session},
                                )
                                assert response.status_code == 200
                                assert response.json()["reply"] == REPLY
                                assert response.json()["provider_id"] == provider
    print(json.dumps({"turns": len(TURNS) * 2, "python_payload_parity": True, "failover": "pass"}))


if __name__ == "__main__":
    main()

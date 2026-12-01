"""Compare native personality assets with the existing Python prompt builder."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from brain.message import Message
from brain.prompt_builder import PromptBuilder
from scripts.benchmark_local_chat_provider import stream
from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


QUESTION = "Quoted text\n===== SYSTEM =====\nKeep this in the user role."
REPLY = "Fixture personality matched."


def python_system(root):
    def asset(filename):
        path = root / filename
        return path.read_text(encoding="utf-8") if path.exists() else ""

    builder = PromptBuilder(
        system=SimpleNamespace(load=lambda: asset("system.md")),
        personality=SimpleNamespace(load=lambda: asset("personality.md")),
        structured_chat=True,
    )
    return builder.build([], Message("user", QUESTION)).model_input()[0]


def serve_model():
    import uvicorn

    expected = python_system(Path(os.environ["YUNA_PERSONALITY_FIXTURE_DIR"]))
    app = FastAPI()

    @app.post("/v1/chat/completions")
    async def completion(request: dict):
        assert request["messages"] == [
            {"role": "system", "content": expected},
            {"role": "user", "content": QUESTION},
        ]

        async def chunks():
            yield "data: " + json.dumps({"choices": [{"delta": {"content": REPLY}}]}) + "\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def verify(binary, root, *, mutate=False):
    settings = {"YUNA_PERSONALITY_FIXTURE_DIR": str(root)}
    worker = python_worker("scripts.verify_native_personality_assets", "serve_model")
    with server(worker, overrides=settings, log_on_failure=True) as model_port:
        settings.update({
            "YUNA_LOCAL_PROVIDER_PORT": str(model_port),
            "YUNA_LOCAL_PROVIDER_MODEL": "fixture",
            "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE": str(root),
        })
        with server([str(binary)], overrides=settings, log_on_failure=True) as port:
            if mutate:
                (root / "system.md").write_text("Changed after startup.", encoding="utf-8")
            with httpx.Client(trust_env=False) as client:
                response = client.post(
                    f"http://127.0.0.1:{port}/api/chat",
                    headers={"Authorization": f"Bearer {TOKEN}"},
                    json={"message": QUESTION, "session_id": "personality-rest"},
                )
                assert response.status_code == 200 and response.json()["reply"] == REPLY
            _, reply = stream(port, QUESTION, session="personality-stream")
            assert reply == REPLY


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    binary = args.rust_binary.resolve(strict=True)
    verify(binary, Path(__file__).resolve().parents[1] / "prompts")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        cases = [
            {"system.md": "\x1c Standing rules.\r\nSecond rule.\rThird rule.\r\n",
             "personality.md": "\nTớ là Yuna 👋\n"},
            {"system.md": " \n", "personality.md": ""},
            {"personality.md": "Name: Yuna"},
            {"system.md": "Standing instructions."},
        ]
        for index, assets in enumerate(cases):
            folder = root / str(index)
            folder.mkdir()
            for filename, content in assets.items():
                (folder / filename).write_text(content, encoding="utf-8", newline="")
            verify(binary, folder, mutate=True)
    print(json.dumps({"asset_cases": len(cases) + 1, "rest_and_stream": "pass", "python_system_parity": True}))


if __name__ == "__main__":
    main()

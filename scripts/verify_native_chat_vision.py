"""Verify native REST and WebSocket image input against a local vision model."""

import argparse
import base64
import io
import json
from pathlib import Path
import re
import socket

import httpx
from PIL import Image
from websockets.sync.client import connect

from scripts.benchmark_local_chat_provider import ALIAS, choose_port, llama_command, wait_for_model
from scripts.benchmark_rust_chat_transport import server
from scripts.record_rust_chat_contract import TOKEN

PROMPT = "What is the main color in this picture? Answer with one word."


def request(color, image_format):
    with Image.new("RGB", (128, 128), color) as image, io.BytesIO() as data:
        image.save(data, format=image_format)
        encoded = base64.b64encode(data.getvalue()).decode("ascii")
    return {"message": PROMPT, "image": encoded, "image_mime": f"image/{image_format.lower()}"}


def stream(port, body):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as tcp:
        url = f"ws://127.0.0.1:{port}/api/chat/stream?token={TOKEN}"
        with connect(url, sock=tcp, compression=None, close_timeout=2) as ws:
            ws.send(json.dumps(body))
            chunks = []
            while True:
                frame = json.loads(ws.recv(timeout=30))
                if frame["type"] == "chunk":
                    assert frame["index"] == len(chunks)
                    chunks.append(frame["chunk"])
                elif frame["type"] == "complete":
                    assert frame["text"] == "".join(chunks)
                    assert frame["provider"] == "local-openai"
                    return frame["text"]
                elif frame["type"] != "started":
                    raise AssertionError(f"unexpected frame {frame['type']}")


def verify(port):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False, timeout=35) as client:
        red = request("red", "PNG")
        response = client.post("/api/chat", json=red)
        response.raise_for_status()
        result = response.json()
        assert result["provider_id"] == "local-openai"
        red_text = result["reply"]
        blue_text = stream(port, request("blue", "JPEG"))
        invalid = client.post("/api/chat", json={**red, "image_mime": "image/jpeg"})
        assert invalid.status_code == 422
        assert invalid.json()["detail"]["error"] == "invalid_image"
    result = {
        "rest_png_color_correct": bool(re.search(r"\bred\b", red_text, re.I)),
        "ws_jpeg_color_correct": bool(re.search(r"\bblue\b", blue_text, re.I)),
        "mismatched_media_rejected": True,
    }
    if not all(result.values()):
        raise AssertionError({**result, "synthetic_rest_reply": red_text, "synthetic_ws_reply": blue_text})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("llama_binary", type=Path)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("projector", type=Path)
    args = parser.parse_args()
    port = choose_port()
    command = llama_command(args.llama_binary, args.gguf, port, True)
    command += ["--mmproj", str(args.projector.resolve(strict=True))]
    with (
        server(command, log_on_failure=True) as model_port,
        server([str(args.rust_binary.resolve(strict=True))], overrides={
            "YUNA_LOCAL_PROVIDER_PORT": str(port),
            "YUNA_LOCAL_PROVIDER_MODEL": ALIAS,
            "YUNA_LOCAL_PROVIDER_VISION": "1",
        }) as rust_port,
    ):
        if model_port != port:
            raise RuntimeError("llama.cpp reported an unexpected port")
        wait_for_model(port)
        checks = verify(rust_port)
    print(json.dumps(checks, sort_keys=True))


if __name__ == "__main__":
    main()

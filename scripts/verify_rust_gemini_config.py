"""Check release Gemini configuration and authentication using only local requests."""

import argparse
import json
import os
from pathlib import Path
import subprocess

import httpx

from scripts.benchmark_rust_chat_transport import server
from scripts.record_rust_chat_contract import TOKEN


MODEL = "gemini-fixture"
KEY = "synthetic-gemini-fixture-key"


def verify_invalid(binary, settings):
    inherited = {name: os.environ[name] for name in ("SYSTEMROOT", "PATH") if name in os.environ}
    for overrides, expected in (
        ({"YUNA_TRANSPORT_TOKEN": ""}, "Gemini requires YUNA_TRANSPORT_TOKEN"),
        ({"GEMINI_API_KEY": KEY, "YUNA_TRANSPORT_TOKEN": KEY}, "distinct"),
        ({"GEMINI_API_KEY": ""}, "invalid Gemini API key format"),
        ({"YUNA_GEMINI_MODEL": "../fixture"}, "invalid Gemini model ID"),
        ({"YUNA_GEMINI_FALLBACK_LOCAL_PORT": "8304"}, "both local fallback settings"),
        ({"YUNA_LOCAL_PROVIDER_PORT": "8304"}, "select one of"),
    ):
        # A rejected configuration never starts the listener. If it does,
        # the short timeout fails the test and subprocess.run reaps it.
        env = {**inherited, "YUNA_TRANSPORT_PORT": "0", **settings, **overrides}
        result = subprocess.run(binary, env=env, capture_output=True, text=True, timeout=8)
        assert result.returncode != 0 and expected in result.stderr, result.stderr
        assert KEY not in (result.stderr + result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    binary = [str(args.rust_binary.resolve(strict=True))]
    settings = {"YUNA_GEMINI_MODEL": MODEL, "GEMINI_API_KEY": KEY, "YUNA_TRANSPORT_TOKEN": TOKEN}
    verify_invalid(binary, settings)
    with server(binary, overrides=settings, log_on_failure=True) as port:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            denied = client.post("/api/chat", json={"message": "fixture"})
            assert denied.status_code == 401 and KEY not in denied.text
            ready = client.get("/api/ready")
            assert ready.status_code == 200 and ready.json()["llm_provider"] == "gemini"
            health = client.get("/api/health", headers={"Authorization": f"Bearer {TOKEN}"})
            assert health.status_code == 200 and health.json()["runtime"]["llm_provider"] == "gemini"
    print(json.dumps({"configuration_rejections": 6, "gemini_health": "pass"}))


if __name__ == "__main__":
    main()

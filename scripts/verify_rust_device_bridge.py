"""Verify Android screen, device and agent steps through Rust using local fixtures."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aUrkAAAAASUVORK5CYII="
)


def serve_device():
    import uvicorn

    from agent.runtime import AgentRuntime
    from brain.native_fc import ModelTurn
    from core.observations import ObservationStore
    from server.device_gateway import DeviceGateway
    from server.routes import agent, device, screen
    from tools.registry import ToolRegistry

    class OfflineModel:
        def generate_with_tools(self, system, messages, tools):
            return ModelTurn(text="Synthetic final answer.")

    gateway = DeviceGateway()
    stats = SimpleNamespace(polls=0, submissions=0)

    def poll(timeout):
        stats.polls += 1
        return gateway.poll(timeout)

    def observe(observation):
        stats.submissions += 1
        if observation.frame:
            assert observation.frame.data == PNG
            assert observation.frame.image_format == "png"
        else:
            assert observation.screen_text == "Màn hình mẫu"
        return {"accepted": True}

    local = SimpleNamespace(
        screen_enabled=True,
        observe_screen=observe,
        screen_source=stats,
        vision=None,
    )
    agent.configure_agent_runtime(AgentRuntime(
        llm=OfflineModel(), registry=ToolRegistry(), observations=ObservationStore(),
        system_prompt="Offline transport fixture.", deferred=True,
    ))
    app = FastAPI()
    for router in (screen.router, device.router, agent.router):
        app.include_router(router)

    @app.get("/fixture-polls")
    def polls():
        return {"polls": stats.polls}

    fixture_gateway = SimpleNamespace(heartbeat=gateway.heartbeat, poll=poll, complete=gateway.complete)
    with (
        patch.object(screen, "get_runtime", return_value=local),
        patch.object(device, "get_device_gateway", return_value=fixture_gateway),
    ):
        uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def checked(response, status=200):
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def verify_screen(client):
    response = checked(client.post("/api/screen", json={"session_id": "sample", "screen_text": "Màn hình mẫu"}))
    assert response["accepted"] and response["observation_id"] == "obs-1"
    data = {"session_id": "sample", "application": "Màn hình mẫu"}
    upload = checked(client.post("/api/screen/upload", data=data, files={"screenshot": ("test.png", PNG, "image/png")}))
    assert upload["accepted"] and upload["size_bytes"] == len(PNG)
    invalid = client.post("/api/screen/upload", data=data, files={"screenshot": ("test.txt", b"fixture", "text/plain")})
    assert checked(invalid, 415)["detail"]["error"] == "unsupported_image_type"
    oversized = client.post("/api/screen/upload", headers={"Connection": "close"},
                            content=b"0" * (9 * 1024 * 1024 + 1))
    assert oversized.status_code == 413


def verify_device(client, direct):
    path = "/api/device/poll"
    body = {"device_id": "sample", "timeout_s": 10.2}
    with ThreadPoolExecutor(max_workers=2) as pool:
        polls = [pool.submit(client.post, path, json=body, timeout=20) for _ in range(2)]
        deadline = monotonic() + 5
        while direct.get("/fixture-polls").json()["polls"] < 2:
            assert monotonic() < deadline and not any(future.done() for future in polls)
            sleep(0.05)
        assert client.post(path).status_code == 429
        reported = checked(client.post("/api/device/results", json={
            "device_id": "sample", "reports": [{"invocation_id": "fixture-missing", "ok": False}],
        }))
        assert reported == {"accepted": 0, "rejected": ["fixture-missing"]}
        for future in polls:
            assert checked(future.result()) == {"invocations": []}


def verify_agent(client):
    agent_step = "/api/agent/step"
    payload = {"session_id": "sample", "goal": "Return the offline fixture answer"}
    denied = client.post(agent_step, json=payload, headers={"Authorization": ""})
    assert denied.status_code == 401 and denied.headers["WWW-Authenticate"] == "Bearer"
    response = checked(client.post(agent_step, json=payload))
    assert response["directive"] == {"type": "final", "text": "Synthetic final answer."}
    follow_up = {"session_id": "other", "run_id": response["run_id"]}
    checked(client.post(agent_step, json=follow_up), 403)
    assert client.post("/api/device/invoke").status_code == 404


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    worker = python_worker("scripts.verify_rust_device_bridge", "serve_device")
    binary = [str(args.rust_binary.resolve(strict=True))]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TemporaryDirectory() as directory:
        upstream_settings = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN}
        with server(worker, overrides=upstream_settings, log_on_failure=True) as upstream:
            with server(binary, upstream_port=upstream) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
                    assert client.post("/api/screen/upload").status_code == 404
                    assert client.post("/api/device/poll").status_code == 404
            options = {"YUNA_TRANSPORT_ANDROID_SCREEN": "1", "YUNA_TRANSPORT_ANDROID_DEVICE": "1"}
            with (
                server(binary, upstream_port=upstream, overrides=options, log_on_failure=True) as port,
                httpx.Client(base_url=f"http://127.0.0.1:{upstream}", trust_env=False) as direct,
                httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client,
            ):
                verify_screen(client)
                verify_device(client, direct)
                verify_agent(client)
    print(json.dumps({"screen_multipart": "pass", "device_long_poll": "pass", "agent_session_guard": "pass"}))


if __name__ == "__main__":
    main()

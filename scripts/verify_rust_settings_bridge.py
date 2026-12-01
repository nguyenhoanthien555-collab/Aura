"""Verify the Android settings and provider contract on disposable loopback state."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


KEY = "synthetic-provider-fixture-0123456789ABCD"


def serve_settings():
    import uvicorn

    from brain.router import PROVIDER_KEYS
    from core.credentials import CredentialStore, set_credential_store
    from core.paths import DATA_DIR
    from core.settings_store import RuntimeSettings, set_runtime_settings
    from server import runtime, settings_service
    from server.routes import settings as routes

    for key in PROVIDER_KEYS.values():
        os.environ.pop(key, None)
    credentials = CredentialStore(DATA_DIR / "credentials.enc", secret="fixture-storage-secret")
    set_credential_store(credentials)
    overlay = RuntimeSettings(DATA_DIR / "settings.json")
    set_runtime_settings(overlay)
    base = {"llm": {"provider": "mock"}, "server": {"screen": {"min_interval": 8.0}}}
    local = SimpleNamespace(
        settings_store=overlay,
        config=base,
        services=SimpleNamespace(vision=SimpleNamespace(min_interval=8.0)),
        engine=SimpleNamespace(conversation=SimpleNamespace(llm=None)),
    )
    local.settings_service = settings_service.SettingsService(local)
    app = FastAPI()
    app.include_router(routes.router)
    with (
        patch.object(routes, "get_runtime", return_value=local),
        patch.object(runtime, "load_config", return_value=base),
        patch.object(settings_service, "load_config", side_effect=lambda: overlay.effective(base)),
    ):
        uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def checked(response, status=200):
    assert response.status_code == status, response.status_code
    assert response.headers["Cache-Control"] == "no-store"
    assert KEY not in response.text
    return response.json()


def verify(client, storage):
    patch_body = {"settings": {"server.screen.min_interval": 30}}
    denied = client.patch("/api/settings", json=patch_body, headers={"Authorization": ""})
    assert denied.status_code == 401 and denied.headers["WWW-Authenticate"] == "Bearer"
    checked(client.patch("/api/settings", json={"settings": {"unknown_fixture": True}}), 422)
    assert checked(client.patch("/api/settings", json=patch_body))["applied"] == ["server.screen.min_interval"]
    assert checked(client.get("/api/settings"))["effective"]["server"]["screen"]["min_interval"] == 30
    reset = checked(client.post("/api/settings/reset", json={"paths": ["server.screen.min_interval"]}))
    assert reset["reset"] == ["server.screen.min_interval"]
    assert checked(client.get("/api/settings"))["effective"]["server"]["screen"]["min_interval"] == 8
    assert checked(client.post("/api/providers/test", json={"provider": "mock"}))["ok"]

    endpoint = "/api/providers/groq/key"
    denied = client.put(endpoint, json={"key": KEY}, headers={"Authorization": ""})
    assert denied.status_code == 401 and KEY not in denied.text
    assert not (storage / "credentials.enc").exists()
    saved = checked(client.put(endpoint, json={"key": KEY}))
    assert saved["persistent"] and saved["key_masked"].endswith("ABCD")
    assert KEY.encode() not in (storage / "credentials.enc").read_bytes()
    checked(client.get("/api/providers"))
    assert checked(client.delete(endpoint))["deleted"]
    assert not checked(client.delete(endpoint))["deleted"]
    assert client.put("/api/providers/invalid%20name/key").status_code == 400
    assert client.post("/api/providers/unlisted").status_code == 404


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    worker = python_worker("scripts.verify_rust_settings_bridge", "serve_settings")
    binary = [str(args.rust_binary.resolve(strict=True))]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TemporaryDirectory() as directory:
        upstream_options = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN,
                            "PYTEST_CURRENT_TEST": "rust settings bridge fixture"}
        read = {"YUNA_TRANSPORT_ANDROID_READS": "1"}
        with server(worker, overrides=upstream_options, log_on_failure=True) as upstream:
            with server(binary, upstream_port=upstream, overrides=read) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
                    assert client.patch("/api/settings").status_code == 405
                    assert client.put("/api/providers/groq/key").status_code == 404
            settings = {**read, "YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES": "1"}
            with server(binary, upstream_port=upstream, overrides=settings, log_on_failure=True) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
                    verify(client, Path(directory))
    print(json.dumps({"settings_patch_reset": "pass", "offline_provider_probe": "pass",
                      "masked_credential_lifecycle": "pass"}))


if __name__ == "__main__":
    main()

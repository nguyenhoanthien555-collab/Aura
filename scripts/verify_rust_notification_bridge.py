"""Verify Android notifications through the Rust bridge and FastAPI on loopback."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from events.bus import EventBus
from events.types import CompanionNotificationEvent
from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN
from server import auth
from server.notifications import DurableNotificationOutbox, build_notification_outbox
from server.routes import notifications


CLAIM = "/api/notifications/claim"
ACK = "/api/notifications/acknowledge"
POLL = "/api/notifications"
DEVICE = "phone chào"


def serve_notifications():
    import uvicorn

    store = build_notification_outbox(os.environ["YUNA_NOTIFICATION_FIXTURE_DB"])
    assert isinstance(store, DurableNotificationOutbox)
    instant = float(os.environ["YUNA_NOTIFICATION_FIXTURE_TIME"])
    store.clock = lambda: instant
    if instant == 1000:
        bus = EventBus()
        store.attach(bus)
        bus.publish(CompanionNotificationEvent(message="Chào từ Yuna", device_id=DEVICE))
        bus.publish(CompanionNotificationEvent(message="Legacy poll", device_id="old-phone"))
    elif instant == 2000:
        bus = EventBus()
        store.attach(bus)
        bus.publish(CompanionNotificationEvent(message="Yuna fixture notification"))
    runtime = SimpleNamespace(notifications=store, companion_engine=object(), consider_proactive=lambda: None)
    app = FastAPI()
    app.include_router(notifications.router)
    with (
        patch.object(notifications, "get_runtime", return_value=runtime),
        patch.object(auth, "settings", SimpleNamespace(auth_token=TOKEN)),
    ):
        uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def notification_batch(response):
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["notifications"]


def first_claim(client, headers):
    denied = client.post(CLAIM, json={"device_id": DEVICE})
    assert denied.status_code == 401 and denied.headers["WWW-Authenticate"] == "Bearer"
    assert client.post(CLAIM, json={"device_id": ""}, headers=headers).status_code == 422
    oversized = client.post(CLAIM, json={"device_id": "x" * 8192}, headers=headers)
    assert oversized.status_code == 413
    assert client.head(POLL, params={"device_id": DEVICE}, headers=headers).status_code == 405
    assert client.post(POLL, json={}, headers=headers).status_code == 405
    assert client.get("/api/settings", headers=headers).status_code == 404
    [notice] = notification_batch(client.post(CLAIM, json={"device_id": DEVICE}, headers=headers))
    assert notice["message"] == "Chào từ Yuna"
    assert notification_batch(client.get(POLL, params={"device_id": DEVICE}, headers=headers)) == []
    [legacy] = notification_batch(client.get(POLL, params={"device_id": "old-phone"}, headers=headers))
    assert legacy["message"] == "Legacy poll" and "lease_token" not in legacy
    assert notification_batch(client.get(POLL, params={"device_id": "old-phone"}, headers=headers)) == []
    return notice


def finish_recovered_claim(client, headers, first):
    [notice] = notification_batch(client.post(CLAIM, json={"device_id": DEVICE}, headers=headers))
    assert notice["notification_id"] == first["notification_id"]
    assert notice["lease_token"] != first["lease_token"]
    payload = dict(device_id=DEVICE, notification_id=notice["notification_id"])
    stale = client.post(ACK, json={**payload, "lease_token": first["lease_token"]}, headers=headers)
    assert stale.status_code == 409
    for _ in range(2):
        valid = client.post(ACK, json={**payload, "lease_token": notice["lease_token"]}, headers=headers)
        assert valid.status_code == 200 and valid.json() == {"acknowledged": True}
    assert notification_batch(client.post(CLAIM, json={"device_id": DEVICE}, headers=headers)) == []


def verify_emulator(serial, bridge_command, upstream_command, path):
    if not serial.startswith("emulator-") or not serial.removeprefix("emulator-").isdigit():
        raise ValueError("Use a dedicated local Android emulator serial")
    settings = {"YUNA_NOTIFICATION_FIXTURE_DB": str(path), "YUNA_NOTIFICATION_FIXTURE_TIME": "2000"}
    with (
        server(upstream_command, overrides=settings, log_on_failure=True) as upstream,
        server(
            bridge_command, upstream_port=upstream,
            overrides={"YUNA_TRANSPORT_ANDROID_NOTIFICATIONS": "1"}, log_on_failure=True,
        ) as port,
    ):
        command = ["adb", "-s", serial, "shell", "am", "instrument", "-w",
                   "-e", "class", "com.aura.companion.work.NotificationBridgeTest",
                   "-e", "fixturePort", str(port),
                   "com.aura.companion.test/androidx.test.runner.AndroidJUnitRunner"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=70, check=True)
        assert "OK (1 test)" in result.stdout, result.stdout + result.stderr
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            receipts = connection.execute("SELECT delivered_at FROM notifications").fetchall()
        assert receipts == [(2_000_000,)], receipts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("--emulator", help="Also verify with an installed debug app and test APK")
    args = parser.parse_args()
    upstream_command = python_worker("scripts.verify_rust_notification_bridge", "serve_notifications")
    bridge_command = [str(args.rust_binary.resolve(strict=True))]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TemporaryDirectory() as directory:
        database = {"YUNA_NOTIFICATION_FIXTURE_DB": str(Path(directory) / "outbox.db")}
        for instant in ("1000", "1061"):
            config = {**database, "YUNA_NOTIFICATION_FIXTURE_TIME": instant}
            with server(upstream_command, overrides=config, log_on_failure=True) as upstream:
                if instant == "1000":
                    with server(bridge_command, upstream_port=upstream) as disabled:
                        with httpx.Client(base_url=f"http://127.0.0.1:{disabled}", trust_env=False) as client:
                            assert client.post(CLAIM, json={"device_id": DEVICE}, headers=headers).status_code == 404
                with server(
                    bridge_command, upstream_port=upstream,
                    overrides={"YUNA_TRANSPORT_ANDROID_NOTIFICATIONS": "1"}, log_on_failure=True,
                ) as port:
                    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                        if instant == "1000":
                            first = first_claim(client, headers)
                        else:
                            finish_recovered_claim(client, headers, first)
        results = {"legacy_poll": "pass", "claim_ack_restart": "pass"}
        if args.emulator:
            verify_emulator(args.emulator, bridge_command, upstream_command, Path(directory) / "emulator.db")
            results["android_worker"] = "pass"
    print(json.dumps(results))


if __name__ == "__main__":
    main()

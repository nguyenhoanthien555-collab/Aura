"""Exercise both FastAPI polling contracts over the optional SQLx wheel."""

import os
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from events.bus import EventBus
from events.types import CompanionNotificationEvent
from server.config import settings
from server.notifications import DurableNotificationOutbox, build_notification_outbox
from server.routes import notifications


@pytest.fixture
def web(monkeypatch):
    app = FastAPI()
    app.include_router(notifications.router)
    runtime = SimpleNamespace(companion_engine=object(), consider_proactive=lambda: None)
    monkeypatch.setattr(notifications, "get_runtime", lambda: runtime)
    monkeypatch.setattr(settings, "auth_token", "fixture-token")
    with TestClient(app, headers={"Authorization": "Bearer fixture-token"}) as client:
        yield client, runtime


def test_legacy_server_rejects_leasing_and_still_supports_old_poll(web):
    client, runtime = web
    runtime.notifications = build_notification_outbox(None)
    assert client.post("/api/notifications/claim", json={"device_id": "phone"}).status_code == 404
    assert client.get("/api/notifications").json()["notifications"] == []


def test_lease_survives_reopen_and_only_the_live_holder_can_ack(web, tmp_path):
    if os.environ.get("YUNA_NATIVE_MODE") != "native":
        pytest.importorskip("yuna_autonomy_rs")
    path = str(tmp_path / "notifications.db")
    client, runtime = web
    clock = [1000.0]

    def reopen():
        store = build_notification_outbox(path)
        assert isinstance(store, DurableNotificationOutbox)
        store.clock = lambda: clock[0]
        runtime.notifications = store
        return store

    bus = EventBus()
    first_store = reopen()
    first_store.attach(bus)
    bus.publish(CompanionNotificationEvent(message="For phone A", device_id="phone-a"))
    bus.publish(CompanionNotificationEvent(message="Broadcast", device_id=""))

    def claim(device):
        response = client.post("/api/notifications/claim", json={"device_id": device})
        assert response.status_code == 200, response.text
        return response.json()["notifications"]

    assert client.post(
        "/api/notifications/claim", headers={"Authorization": ""}, json={"device_id": "phone-a"}
    ).status_code == 401
    initial = {row["message"]: row for row in claim("phone-a")}
    assert set(initial) == {"For phone A", "Broadcast"}
    assert claim("phone-b") == []
    assert client.get("/api/notifications?device_id=phone-a").json()["notifications"] == []

    reopen()
    clock[0] += 61
    recovered = {row["message"]: row for row in claim("phone-a")}
    for message, row in recovered.items():
        assert row["notification_id"] == initial[message]["notification_id"]
        assert row["lease_token"] != initial[message]["lease_token"]

    def acknowledge(device, row):
        return client.post("/api/notifications/acknowledge", json={
            "device_id": device,
            "notification_id": row["notification_id"],
            "lease_token": row["lease_token"],
        })

    assert acknowledge("phone-a", initial["For phone A"]).status_code == 409
    assert acknowledge("phone-b", recovered["For phone A"]).status_code == 409
    for row in recovered.values():
        assert acknowledge("phone-a", row).json() == {"acknowledged": True}
        assert acknowledge("phone-a", row).json() == {"acknowledged": True}
    clock[0] += 61
    assert claim("phone-a") == []

    bus.publish(CompanionNotificationEvent(message="For the old poll"))
    legacy = client.get("/api/notifications").json()["notifications"]
    assert [row["message"] for row in legacy] == ["For the old poll"]
    assert "lease_token" not in legacy[0]
    assert claim("phone-a") == []

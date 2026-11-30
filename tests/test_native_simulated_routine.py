"""Check simulated state through the existing daemon and authenticated API."""

import os
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.temporal import TemporalClock
from daemon.simulated_routine import build_simulated_routine
from daemon.supervisor import AuraDaemon
from server import runtime
from server.config import settings
from server.routes.system import router


@pytest.fixture
def simulated_client(monkeypatch):
    active = SimpleNamespace(daemon=None)
    monkeypatch.setattr(runtime, "get_runtime", lambda: active)
    monkeypatch.setattr(settings, "auth_token", "synthetic-routine-api-test")
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield active, client


def get_state(client):
    response = client.get(
        "/api/system/simulated-state",
        headers={"Authorization": "Bearer synthetic-routine-api-test"},
    )
    assert response.status_code == 200
    return response.json()


def test_disabled_or_missing_wheel_creates_no_database(monkeypatch, tmp_path, simulated_client):
    active, client = simulated_client
    assert client.get("/api/system/simulated-state").status_code == 401
    assert get_state(client) == {"enabled": False, "simulated": True}
    assert build_simulated_routine(None, {}) is None
    monkeypatch.setitem(sys.modules, "yuna_autonomy_rs", None)
    path = tmp_path / "routine.db"
    active.daemon = AuraDaemon(simulated_routine=build_simulated_routine(path, {}))
    active.daemon._step_simulated_routine()
    assert not path.exists()
    assert get_state(client) == {"enabled": False, "simulated": True}


def test_daemon_exposes_simulation_across_restart(monkeypatch, tmp_path, simulated_client):
    if os.environ.get("YUNA_NATIVE_MODE") != "native":
        pytest.importorskip("yuna_autonomy_rs")
    active, client = simulated_client
    now = datetime(2026, 11, 30, 9)
    clock = TemporalClock(now=lambda: now)
    monkeypatch.setattr(TemporalClock, "from_config", lambda _config: clock)
    path = tmp_path / "routine.db"
    active.daemon = AuraDaemon(simulated_routine=build_simulated_routine(path, {}))
    active.daemon._step_simulated_routine()
    active.daemon._step_simulated_routine()
    first = get_state(client)
    assert first["simulated"] and first["enabled"]
    assert first["date"] == "2026-11-30"
    assert first["goal"]["steps"] == 1

    active.daemon = AuraDaemon(simulated_routine=build_simulated_routine(path, {}))
    active.daemon._step_simulated_routine()
    assert get_state(client) == first
    now = datetime(2026, 11, 30, 18)
    active.daemon._step_simulated_routine()
    assert get_state(client)["goal"]["status"] == "paused"
    now = datetime(2026, 12, 2, 9)
    active.daemon._step_simulated_routine()
    state = get_state(client)
    assert state["goal"]["steps"] == 2
    assert [entry["date"] for entry in state["journal"]] == ["2026-12-02", "2026-11-30"]
    assert active.daemon.notifications_outbox is None


def test_server_passes_configured_clock_to_simulated_routine(monkeypatch, tmp_path):
    if os.environ.get("YUNA_NATIVE_MODE") != "native":
        pytest.importorskip("yuna_autonomy_rs")
    monkeypatch.setattr(AuraDaemon, "start", lambda self: None)
    server = runtime.ServerRuntime(config={
        "temporal": {"timezone": "Asia/Ho_Chi_Minh"},
        "server": {"daemon": {
            "enabled": True,
            "simulated_routine_db": str(tmp_path / "routine.db"),
        }},
    })
    try:
        server.start()
        assert server.daemon.simulated_routine.clock.timezone_name == "Asia/Ho_Chi_Minh"
    finally:
        server.stop()

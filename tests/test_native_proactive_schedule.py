"""Exercise the installed SQLx wheel through AuraDaemon's production tick."""

import os
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.temporal import TemporalClock
from daemon import supervisor
from events.bus import EventBus
from proactive.engine import ProactiveEngine
from proactive.policy import ProactivePolicy, ProactiveSettings
from server.notifications import NotificationOutbox


def require_native():
    if os.environ.get("YUNA_NATIVE_MODE") == "native":
        import yuna_autonomy_rs
        return yuna_autonomy_rs
    return pytest.importorskip("yuna_autonomy_rs")


def test_missing_wheel_leaves_the_existing_schedule_available(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "yuna_autonomy_rs", None)
    path = tmp_path / "unused.db"
    assert supervisor.build_proactive_schedule(str(path), 1.0) is None
    assert not path.exists()

    engine = Mock()
    engine.tick.return_value = None
    daemon = supervisor.AuraDaemon(proactive_engine=engine, proactive_interval=1.0)
    daemon._step_proactive_worker()
    engine.tick.assert_called_once_with()


def test_rust_schedule_recovers_pending_policy_tick_without_device_poll(monkeypatch, tmp_path):
    require_native()
    clock = TemporalClock(now=lambda: datetime(2026, 11, 30, 14))
    engine = ProactiveEngine(
        policy=ProactivePolicy(
            settings=ProactiveSettings(enabled=True), clock=clock.now,
        ),
        events=EventBus(),
        clock=clock,
    )
    engine._last_user_message_at = clock.now() - timedelta(hours=9)
    outbox = NotificationOutbox()
    outbox.attach(engine.events)
    wall = [100.0]
    monkeypatch.setattr(supervisor, "time", SimpleNamespace(time=lambda: wall[0]))
    path = tmp_path / "schedule.db"

    original = supervisor.build_proactive_schedule(str(path), 1.0)
    assert original is not None
    original_daemon = supervisor.AuraDaemon(proactive_engine=engine, proactive_schedule=original)
    original_daemon._step_proactive_worker()
    assert outbox.pending() == 0

    wall[0] = 101.0
    reopened = supervisor.build_proactive_schedule(str(path), 1.0)
    assert reopened is not None
    daemon = supervisor.AuraDaemon(proactive_engine=engine, proactive_schedule=reopened)
    daemon._step_proactive_worker()
    daemon._step_proactive_worker()
    assert outbox.pending() == 1

    wall[0] = 102.0
    daemon._step_proactive_worker()
    assert outbox.pending() == 1


def test_rust_worker_retries_failure_then_advances_schedule(monkeypatch, tmp_path):
    require_native()
    engine = Mock()
    engine.tick.side_effect = [RuntimeError("synthetic"), None, None]
    wall = [100.0]
    monkeypatch.setattr(supervisor, "time", SimpleNamespace(time=lambda: wall[0]))
    schedule = supervisor.build_proactive_schedule(str(tmp_path / "schedule.db"), 4.0)
    assert schedule is not None
    daemon = supervisor.AuraDaemon(proactive_engine=engine, proactive_schedule=schedule)

    for instant, expected_calls in [(103.0, 0), (104.0, 1), (104.5, 1), (105.0, 2), (108.0, 2), (109.0, 3)]:
        wall[0] = instant
        daemon._step_proactive_worker()
        assert engine.tick.call_count == expected_calls

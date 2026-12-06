"""Exercise the installed SQLx wheel through AuraDaemon's production tick."""

import os
import subprocess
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
from server.notifications import NotificationOutbox, build_notification_outbox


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


def build_atomic_fixture(path, wall):
    clock = TemporalClock(now=lambda: datetime(2026, 11, 30, 14))
    engine = ProactiveEngine(
        policy=ProactivePolicy(
            settings=ProactiveSettings(enabled=True, max_per_day=1), clock=clock.now,
        ),
        events=EventBus(),
        clock=clock,
    )
    engine._last_user_message_at = clock.now() - timedelta(hours=9)
    notifications = build_notification_outbox(path)
    notifications.clock = lambda: wall[0]
    notifications.attach(engine.events)
    daemon = supervisor.AuraDaemon(
        proactive_engine=engine,
        proactive_schedule=supervisor.build_proactive_schedule(path, 1.0),
        notifications_outbox=notifications,
        atomic_proactive_delivery=True,
    )
    return daemon, engine, notifications


def exit_after_commit(path):
    wall = [100.0]
    supervisor.time = SimpleNamespace(time=lambda: wall[0])
    daemon, engine, _ = build_atomic_fixture(path, wall)

    def interrupt(*_args, **_kwargs):
        assert not engine.policy.history()
        os._exit(77)

    engine._deliver = interrupt
    wall[0] = 101.0
    daemon._step_proactive_worker()


def test_atomic_send_recovers_policy_after_interruption_before_python_bookkeeping(monkeypatch, tmp_path):
    require_native()
    path = str(tmp_path / "combined.db")
    child = subprocess.run(
        [sys.executable, "-B", "-c",
         "from tests.test_native_proactive_schedule import exit_after_commit; "
         "import sys; exit_after_commit(sys.argv[1])", path],
        capture_output=True, timeout=20,
    )
    assert child.returncode == 77, child.stderr.decode(errors="replace")

    wall = [102.0]
    monkeypatch.setattr(supervisor, "time", SimpleNamespace(time=lambda: wall[0]))
    reopened, engine, notifications = build_atomic_fixture(path, wall)
    reopened._step_proactive_worker()
    assert engine.policy.sent_today() == 1
    assert len(reopened.proactive_schedule.recent_sends()) == 1
    rows = notifications.claim("fixture-phone")
    assert len(rows) == 1
    assert rows[0]["source"] == "proactive"
    assert notifications.acknowledge("fixture-phone", rows[0]["notification_id"], rows[0]["lease_token"])
    assert notifications.claim("fixture-phone") == []


def test_stale_atomic_lease_cannot_publish_or_start_cooldown(monkeypatch):
    from events.types import CompanionNotificationEvent

    clock = TemporalClock(now=lambda: datetime(2026, 11, 30, 14))
    engine = ProactiveEngine(
        policy=ProactivePolicy(settings=ProactiveSettings(enabled=True), clock=clock.now),
        events=EventBus(),
        clock=clock,
    )
    engine._last_user_message_at = clock.now() - timedelta(hours=9)
    seen = []
    engine.events.subscribe(CompanionNotificationEvent, seen.append)
    schedule = Mock()
    schedule.recent_sends.return_value = []
    schedule.complete_send.return_value = False
    monkeypatch.setattr(supervisor, "time", SimpleNamespace(time=lambda: 100.0))
    worker = supervisor.AuraDaemon(
        proactive_engine=engine, proactive_schedule=schedule, atomic_proactive_delivery=True,
    )
    worker._step_proactive_worker()
    schedule.complete_send.assert_called_once()
    schedule.retry.assert_called_once_with(schedule.claim.return_value, 100_000)
    assert engine.policy.history() == ()
    assert seen == []


def test_server_enables_atomic_schedule_only_with_a_shared_outbox(monkeypatch, tmp_path):
    from server.runtime import ServerRuntime

    require_native()
    shared_path = str(tmp_path / "shared.db")
    separate_path = str(tmp_path / "separate.db")
    monkeypatch.setattr(supervisor.AuraDaemon, "start", lambda self: None)
    for schedule_path, expected in [(shared_path, True), (separate_path, False)]:
        runtime = ServerRuntime(config={"server": {
            "notification_outbox_db": shared_path,
            "daemon": {"enabled": True, "proactive_schedule_db": schedule_path},
        }})
        try:
            runtime.start()
            assert runtime.daemon.atomic_proactive_delivery is expected
            if expected and runtime.services.proactive is not None:
                tick = Mock(side_effect=AssertionError("poll evaluated a worker-owned schedule"))
                monkeypatch.setattr(runtime.services.proactive, "tick", tick)
                assert runtime.consider_proactive() is None
                tick.assert_not_called()
        finally:
            runtime.stop()

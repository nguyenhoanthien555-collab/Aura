"""
AURA 24/7 Persistent Daemon & Subsystem Supervisor.

Runs continuously in the background, independently of HTTP request lifecycles.
Coordinates bounded background workers:
    - TaskWorker: Drives and recovers durable tasks across disconnects and restarts.
    - ProactiveWorker: Evaluates proactive messaging triggers on an interval.
    - BackupWorker: Creates periodic atomic backups of the memory database.
    - PruningWorker: Prunes acknowledged outbox and processed inbox records.
    - HealthMonitor: Subsystem health tracking (HEALTHY, DEGRADED, UNAVAILABLE).
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
import inspect
import threading
import time
from typing import Any, Dict, List, Optional

from core.logger import logger


def build_proactive_schedule(database_path: str, interval_seconds: float):
    """Load the optional SQLx schedule for the existing proactive policy."""
    try:
        from pathlib import Path

        from core.paths import DATA_DIR
        from yuna_autonomy_rs import ProactiveSchedule

        path = Path(database_path).expanduser()
        cadence_ms = int(interval_seconds * 1000)
        first_due_ms = int(time.time() * 1000) + cadence_ms
        return ProactiveSchedule(DATA_DIR / path, first_due_ms, cadence_ms)
    except (ImportError, OSError, TypeError, ValueError, RuntimeError, OverflowError) as error:
        logger.warning("Rust proactive schedule unavailable (%s)", type(error).__name__)
        return None


class SubsystemHealth(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass
class DaemonHealthStatus:
    daemon: str = SubsystemHealth.HEALTHY.value
    memory: str = SubsystemHealth.HEALTHY.value
    task_runtime: str = SubsystemHealth.HEALTHY.value
    tool_registry: str = SubsystemHealth.HEALTHY.value
    android: str = SubsystemHealth.HEALTHY.value
    storage: str = SubsystemHealth.HEALTHY.value
    backup: str = SubsystemHealth.HEALTHY.value
    sync_pruning: str = SubsystemHealth.HEALTHY.value
    backups_created: int = 0
    records_pruned: int = 0
    uptime_seconds: float = 0.0
    timestamp: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class AuraDaemon:
    """
    Persistent 24/7 Daemon for AURA.
    Owns background loops with bounded intervals and event-driven wakeups.
    """

    def __init__(
        self,
        task_runtime: Optional[Any] = None,
        tool_registry: Optional[Any] = None,
        tool_executor: Optional[Any] = None,
        offline: bool = True,
        poll_interval: float = 1.0,
        proactive_engine: Optional[Any] = None,
        proactive_interval: float = 60.0,
        notifications_outbox: Optional[Any] = None,
        backup_interval: float = 86400.0,
        backup_dir: Optional[Any] = None,
        prune_interval: float = 3600.0,
        prune_retention_limit: int = 5000,
        overnight_service: Optional[Any] = None,
        proactive_schedule: Optional[Any] = None,
        atomic_proactive_delivery: bool = False,
        simulated_routine: Optional[Any] = None,
    ):
        self.offline = offline
        self.poll_interval = poll_interval
        self.proactive_engine = proactive_engine
        self.proactive_interval = proactive_interval
        self.proactive_schedule = proactive_schedule
        self.atomic_proactive_delivery = atomic_proactive_delivery
        self.simulated_routine = simulated_routine
        self.notifications_outbox = notifications_outbox
        self._last_proactive_tick = 0.0
        self.backup_interval = backup_interval
        self.backup_dir = backup_dir
        self._last_backup_tick = 0.0
        self.prune_interval = prune_interval
        self.prune_retention_limit = prune_retention_limit
        self._last_prune_tick = 0.0
        self.task_runtime = task_runtime
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor
        self.overnight_service = overnight_service

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._started_at = 0.0
        self._lock = threading.RLock()

        # Worker metrics
        self.tasks_processed = 0
        self.backups_created = 0
        self.records_pruned = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Starts the persistent background daemon thread."""
        with self._lock:
            if self.is_running:
                return
            self._stop_event.clear()
            now = time.time()
            self._started_at = now
            if self._last_proactive_tick == 0.0:
                self._last_proactive_tick = now
            if self._last_backup_tick == 0.0:
                self._last_backup_tick = now
            if self._last_prune_tick == 0.0:
                self._last_prune_tick = now
            self._thread = threading.Thread(target=self._daemon_loop, name="aura-daemon-24-7", daemon=True)
            self._thread.start()
            logger.info("AURA 24/7 Daemon started (offline=%s)", self.offline)

    def stop(self, timeout: float = 5.0) -> None:
        """Stops the daemon gracefully."""
        with self._lock:
            if self.overnight_service is not None:
                try:
                    self.overnight_service.shutdown()
                except Exception:
                    logger.error("Overnight shutdown persistence failed; admission is revoked")
            if not self.is_running:
                return
            self._stop_event.set()
            self._wake_event.set()
            if self._thread:
                self._thread.join(timeout=timeout)
            self._thread = None
            logger.info("AURA 24/7 Daemon stopped")

    def wakeup(self) -> None:
        """Wakes up the daemon immediately when new events arrive."""
        self._wake_event.set()

    def step_once(self) -> None:
        """Execute a single step across the supervisory workers."""
        self._step_task_worker()
        self._step_simulated_routine()
        self._step_proactive_worker()
        self._step_backup_worker()
        self._step_pruning_worker()

    def _daemon_loop(self) -> None:
        """Main 24/7 supervisory loop."""
        while not self._stop_event.is_set():
            try:
                if self._stop_event.is_set():
                    break
                # 1. Task Worker Step
                self._step_task_worker()
                if self._stop_event.is_set():
                    break

                # 2. Local Routine and Proactive Messaging
                self._step_simulated_routine()
                self._step_proactive_worker()
                if self._stop_event.is_set():
                    break

                # 3. Periodic Backup Step
                self._step_backup_worker()
                if self._stop_event.is_set():
                    break

                # 4. Outbox / Inbox Pruning Step
                self._step_pruning_worker()
                if self._stop_event.is_set():
                    break

                # 5. Sleep until next poll interval or wake event
                self._wake_event.wait(timeout=self.poll_interval)
                self._wake_event.clear()

            except Exception as e:
                logger.error("Error in AURA 24/7 daemon loop: %s", e, exc_info=True)
                if not self._stop_event.is_set():
                    time.sleep(self.poll_interval)

    def _step_task_worker(self) -> None:
        """Processes any ready task steps or recovers pending tasks."""
        if self.overnight_service is not None:
            # Short coordination tick; TaskRuntime owns all worker threads.
            # Persistence errors abort this tick before any additional admission.
            self.overnight_service.tick()
        if self.task_runtime is None:
            return

        try:
            if hasattr(self.task_runtime, "run_all_ready_steps"):
                worker = self.task_runtime.run_all_ready_steps
                if inspect.signature(worker).parameters:
                    processed = worker(self.tool_executor)
                else:
                    processed = worker()
                if processed:
                    self.tasks_processed += processed
            elif hasattr(self.task_runtime, "step"):
                # single step
                pass
        except Exception as e:
            logger.debug("Task worker tick error: %s", e)

    def _step_simulated_routine(self) -> None:
        if self.simulated_routine is not None:
            try:
                self.simulated_routine.tick()
            except (RuntimeError, ValueError) as error:
                logger.debug("Simulated routine tick failed (%s)", type(error).__name__)

    def _step_proactive_worker(self) -> None:
        """Periodically evaluates proactive messaging triggers unprompted."""
        if not self.proactive_engine:
            return
        policy = getattr(self.proactive_engine, "policy", None)
        if policy and hasattr(policy, "settings"):
            if not getattr(policy.settings, "enabled", False):
                return
        now = time.time()
        schedule = self.proactive_schedule
        lease = None
        try:
            if schedule is None:
                if (now - self._last_proactive_tick) < self.proactive_interval:
                    return
                self._last_proactive_tick = now
            else:
                lease = schedule.claim(int(now * 1000))
                if lease is None:
                    return

            try:
                if lease is not None and self.atomic_proactive_delivery:
                    decision = self._tick_scheduled(lease)
                    if decision.send:
                        logger.info("[AuraDaemon] Proactive notification committed")
                        return
                else:
                    decision = self.proactive_engine.tick()
                    if decision and getattr(decision, "send", False):
                        self._deliver_proactive_decision(decision)
                if lease is not None and not schedule.complete(lease, int(time.time() * 1000)):
                    logger.warning("Proactive tick finished after its schedule lease")
            except Exception:
                if lease is not None:
                    schedule.retry(lease, int(time.time() * 1000))
                raise
        except Exception as error:
            logger.debug("Proactive worker tick error (%s)", type(error).__name__)

    def _tick_scheduled(self, lease):
        from core.temporal import parse_timestamp
        from server.notifications import DEFAULT_MAX_AGE

        schedule = self.proactive_schedule

        def recover():
            for text, category, message in schedule.recent_sends():
                when = parse_timestamp(text)
                if when is None:
                    raise RuntimeError("Unreadable durable proactive send time")
                yield when, category, message

        def commit(decision, message, when):
            fields = {
                "sent_at": when.isoformat(),
                "category": str(decision.category),
                "message": message,
                "reason": decision.reason,
                "priority": decision.priority.value,
                "ttl_ms": int(DEFAULT_MAX_AGE * 1000),
            }
            if not schedule.complete_send(lease, int(time.time() * 1000), fields):
                raise RuntimeError("Proactive schedule lease is no longer current")

        return self.proactive_engine.tick_scheduled(recover, commit)

    def _deliver_proactive_decision(self, decision) -> None:
        logger.info("[AuraDaemon] Proactive decision approved")
        # A bus-backed engine publishes during tick. The explicit
        # outbox is a fallback for engines without a bus.
        if (
            self.notifications_outbox is None
            or getattr(self.proactive_engine, "events", None) is not None
        ):
            return
        try:
            from server.notifications import PendingNotification

            self.notifications_outbox.add(
                PendingNotification(
                    message=getattr(decision, "detail", "") or str(decision),
                    reason=getattr(decision, "reason", "proactive"),
                    priority=getattr(getattr(decision, "priority", None), "value", "normal"),
                    source="proactive",
                    confidence=1.0,
                )
            )
        except Exception as error:
            logger.debug("Proactive outbox enqueue failed (%s)", type(error).__name__)

    def _step_backup_worker(self) -> None:
        """Periodically creates an atomic online backup of memory.db with integrity check."""
        if self.backup_interval <= 0:
            return
        now = time.time()
        if (now - self._last_backup_tick) < self.backup_interval:
            return
        self._last_backup_tick = now
        try:
            from memory.backup import create_database_backup
            backup_path = create_database_backup(tag="auto_periodic", backup_dir=self.backup_dir, max_backups_to_keep=7)
            self.backups_created += 1
            logger.info("[AuraDaemon] Periodic backup created successfully: %s", backup_path.name)
        except Exception as e:
            logger.error("[AuraDaemon] Periodic backup failed: %s", e)

    def _step_pruning_worker(self) -> None:
        """Periodically prunes acknowledged outbox and processed inbox records."""
        if self.prune_interval <= 0:
            return
        now = time.time()
        if (now - self._last_prune_tick) < self.prune_interval:
            return
        self._last_prune_tick = now
        from server.notifications import DurableNotificationOutbox

        if isinstance(self.notifications_outbox, DurableNotificationOutbox):
            try:
                self.records_pruned += self.notifications_outbox.prune_expired()
            except (RuntimeError, ValueError) as error:
                logger.warning("Rust notification pruning failed (%s)", type(error).__name__)
        try:
            from memory.sqlite import db_lock
            with db_lock:
                from core.sync.outbox import OutboxManager
                from core.sync.inbox import InboxProcessor
                outbox = OutboxManager()
                inbox = InboxProcessor()
                pruned_out = outbox.prune_acknowledged(max_records_to_keep=self.prune_retention_limit)
                pruned_in = inbox.prune_processed(max_records_to_keep=self.prune_retention_limit)
                self.records_pruned += (pruned_out + pruned_in)
                if pruned_out or pruned_in:
                    logger.info("[AuraDaemon] Pruned %d outbox and %d inbox records", pruned_out, pruned_in)
        except Exception as e:
            logger.debug("[AuraDaemon] Pruning worker tick error: %s", e)

    def get_health(self) -> DaemonHealthStatus:
        """Compiles health metrics across all AURA subsystems."""
        now = datetime.now().isoformat(timespec="seconds")
        uptime = (time.time() - self._started_at) if self.is_running else 0.0

        task_health = SubsystemHealth.HEALTHY.value if self.task_runtime else SubsystemHealth.DEGRADED.value
        tool_health = SubsystemHealth.HEALTHY.value if self.tool_registry else SubsystemHealth.DEGRADED.value

        return DaemonHealthStatus(
            daemon=SubsystemHealth.HEALTHY.value if self.is_running else SubsystemHealth.DEGRADED.value,
            memory=SubsystemHealth.HEALTHY.value,
            task_runtime=task_health,
            tool_registry=tool_health,
            android=SubsystemHealth.HEALTHY.value,
            storage=SubsystemHealth.HEALTHY.value,
            backup=SubsystemHealth.HEALTHY.value,
            sync_pruning=SubsystemHealth.HEALTHY.value,
            backups_created=self.backups_created,
            records_pruned=self.records_pruned,
            uptime_seconds=round(uptime, 1),
            timestamp=now,
        )

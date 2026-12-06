"""
Pending notifications, per device.

The companion engine publishes a `CompanionNotificationEvent` and stops
caring. Something has to hold that message until the phone next asks for
it, because a phone is not always connected and a decision Aura already
made should not be lost to a dropped socket.

The default uses a bounded in-memory deque per device. The optional
SQLx store keeps leases and acknowledgements across restarts. Both use
a 30-minute delivery window.
"""

import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

from core.logger import logger
from core.paths import DATA_DIR


DEFAULT_MAX_PER_DEVICE = 20

# Anything older than this is dropped unread.
DEFAULT_MAX_AGE = 1800.0

# Notifications with no device attached go here, and any device asking
# for its mail also gets these.
BROADCAST = "*"


@dataclass(frozen=True)
class PendingNotification:
    """One undelivered notification."""

    message: str
    reason: str = ""
    priority: str = "normal"
    confidence: float = 0.0
    source: str = ""
    device_id: str = ""
    created_at: float = field(default_factory=time.time)
    notification_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def as_dict(self) -> dict:
        return {
            "notification_id": self.notification_id,
            "message": self.message,
            "reason": self.reason,
            "priority": self.priority,
            "confidence": round(self.confidence, 3),
            "source": self.source,
            "created_at": self.created_at,
        }


class NotificationOutbox:
    """
    Holds notifications until a device collects them.

    Thread-safe. `drain` is destructive: a collected notification is
    gone, which is what makes polling idempotent from the device's point
    of view - it never sees the same remark twice.
    """

    def __init__(
        self,
        max_per_device: int = DEFAULT_MAX_PER_DEVICE,
        max_age: float = DEFAULT_MAX_AGE,
        clock=time.time,
    ):
        self.max_per_device = max_per_device
        self.max_age = max_age
        self.clock = clock

        self._lock = Lock()
        self._queues: dict[str, deque] = defaultdict(
            lambda: deque(maxlen=self.max_per_device)
        )

    def add(self, notification: PendingNotification) -> None:

        key = notification.device_id or BROADCAST

        with self._lock:
            self._queues[key].append(notification)

    def drain(self, device_id: str = "") -> list[PendingNotification]:
        """
        Take everything waiting for this device, newest last.

        Includes the broadcast queue, so a notification raised without a
        device attached reaches whoever asks first.
        """

        now = self.clock()

        keys = [BROADCAST]

        if device_id and device_id != BROADCAST:
            keys.append(device_id)

        collected: list[PendingNotification] = []

        with self._lock:
            for key in keys:

                queue = self._queues.get(key)

                if not queue:
                    continue

                collected.extend(queue)
                queue.clear()

        fresh = [
            item for item in collected
            if now - item.created_at <= self.max_age
        ]

        fresh.sort(key=lambda item: item.created_at)

        return fresh

    def pending(self, device_id: str = "") -> int:
        """How many are waiting, without collecting them."""

        keys = [BROADCAST]

        if device_id and device_id != BROADCAST:
            keys.append(device_id)

        with self._lock:
            return sum(len(self._queues.get(key) or ()) for key in keys)

    def clear(self) -> None:
        with self._lock:
            self._queues.clear()

    # ------------------------------------------------------------------

    def attach(self, bus) -> None:
        """
        Subscribe to the event bus.

        This is the only thing that connects the companion engine to a
        transport, and it is a subscription rather than a call - the
        engine still knows nothing about phones.
        """

        _attach(bus, self.add, self.clock)


def _attach(bus, add, clock) -> None:
    from events.types import CompanionNotificationEvent

    def handle(event: CompanionNotificationEvent) -> None:
        if event.delivery_committed:
            return
        add(PendingNotification(
            message=event.message,
            reason=event.reason,
            priority=event.priority,
            confidence=event.confidence,
            source=event.source,
            device_id=event.device_id,
            created_at=clock(),
        ))

    bus.subscribe(CompanionNotificationEvent, handle)


class DurableNotificationOutbox:
    """One delivery store shared by the legacy and leased polling routes."""

    def __init__(self, native, clock=time.time, *, path=None):
        self.native = native
        self.clock = clock
        self.path = path

    def attach(self, bus) -> None:
        _attach(bus, self.add, self.clock)

    def add(self, notification: PendingNotification) -> None:
        created = int(notification.created_at * 1000)
        fields = notification.as_dict()
        fields.update(
            device_id="" if notification.device_id == BROADCAST else notification.device_id,
            created_at_ms=created,
            expires_at_ms=created + int(DEFAULT_MAX_AGE * 1000),
        )
        self.native.enqueue(fields)

    def collect_legacy(self, device_id: str) -> list[dict]:
        device = "" if device_id == BROADCAST else device_id
        return self.native.collect_legacy(device, int(self.clock() * 1000), 2 * DEFAULT_MAX_PER_DEVICE)

    def claim(self, device_id: str) -> list[dict]:
        return self.native.claim(device_id, int(self.clock() * 1000), 60_000, DEFAULT_MAX_PER_DEVICE)

    def acknowledge(self, device_id: str, notification_id: str, lease_token: str) -> bool:
        return self.native.acknowledge(device_id, notification_id, lease_token, int(self.clock() * 1000))

    def prune_expired(self) -> int:
        return self.native.prune_expired(int(self.clock() * 1000))


def build_notification_outbox(database_path: str | None):
    if database_path:
        try:
            from yuna_autonomy_rs import DurableNotifications

            path = (DATA_DIR / Path(database_path).expanduser()).resolve()
            return DurableNotificationOutbox(DurableNotifications(path), path=path)
        except (ImportError, OSError, TypeError, ValueError, RuntimeError) as error:
            logger.warning("Rust notification outbox unavailable (%s)", type(error).__name__)
    return NotificationOutbox()

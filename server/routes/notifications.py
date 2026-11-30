"""
Notification collection.

The companion engine decides Aura should say something; this is where a
device comes to find out. Polling rather than pushing, for the MVP: a
phone that has been asleep for ten minutes reconnects, asks once, and
gets whatever is still worth hearing.

The legacy poll consumes its batch in one request. The optional durable
protocol leases a batch and waits for the device to acknowledge delivery.
"""

from typing import Any, Dict, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from server.auth import verify_token
from server.notifications import BROADCAST, DurableNotificationOutbox
from server.runtime import get_runtime


router = APIRouter(prefix="/api", tags=["notifications"])


class NotificationsResponse(BaseModel):
    """Everything waiting for one device."""

    notifications: List[Dict[str, Any]] = Field(default_factory=list)
    count: int = 0
    companion_enabled: bool = False


class NotificationDevice(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)

    @field_validator("device_id")
    @classmethod
    def validate_device(cls, value: str) -> str:
        if value == BROADCAST or not value.strip() or len(value.encode()) > 128:
            raise ValueError("invalid notification device ID")
        return value


class NotificationAcknowledgement(NotificationDevice):
    notification_id: UUID
    lease_token: UUID


class NotificationAcknowledgementResponse(BaseModel):
    acknowledged: bool


def _leased_outbox(runtime) -> DurableNotificationOutbox:
    outbox = runtime.notifications
    if not isinstance(outbox, DurableNotificationOutbox):
        raise HTTPException(404, "Leased notifications are unavailable")
    return outbox


@router.get("/notifications", response_model=NotificationsResponse)
async def get_notifications(
    device_id: str = Query(default="", max_length=128),
    token: str = Depends(verify_token),
):
    """
    Collect pending notifications for this device.

    Returns an empty list rather than an error when the companion is off,
    so a client can poll unconditionally without branching on server
    configuration.

    A running daemon evaluates proactive policy on its own schedule.
    When it is unavailable, polling evaluates policy before draining,
    so a notification produced by the poll can be collected immediately.

    A proactive decision is not reported in the response. A device needs
    the notifications it has to display, not the reasoning behind the
    silence it mostly gets.
    """

    runtime = get_runtime()

    runtime.consider_proactive()

    outbox = runtime.notifications
    if isinstance(outbox, DurableNotificationOutbox):
        if len(device_id.encode()) > 128:
            raise HTTPException(422, "Notification device ID exceeds 128 bytes")
        notifications = await run_in_threadpool(outbox.collect_legacy, device_id)
    else:
        notifications = [item.as_dict() for item in outbox.drain(device_id)]

    return NotificationsResponse(
        notifications=notifications,
        count=len(notifications),
        companion_enabled=runtime.companion_engine is not None,
    )


@router.post("/notifications/claim", response_model=NotificationsResponse)
async def claim_notifications(request: NotificationDevice, token: str = Depends(verify_token)):
    runtime = get_runtime()
    outbox = _leased_outbox(runtime)
    runtime.consider_proactive()
    notifications = await run_in_threadpool(outbox.claim, request.device_id)
    return NotificationsResponse(
        notifications=notifications,
        count=len(notifications),
        companion_enabled=runtime.companion_engine is not None,
    )


@router.post("/notifications/acknowledge", response_model=NotificationAcknowledgementResponse)
def acknowledge_notification(request: NotificationAcknowledgement, token: str = Depends(verify_token)):
    outbox = _leased_outbox(get_runtime())
    if not outbox.acknowledge(request.device_id, str(request.notification_id), str(request.lease_token)):
        raise HTTPException(409, "Notification lease is no longer current")
    return NotificationAcknowledgementResponse(acknowledged=True)

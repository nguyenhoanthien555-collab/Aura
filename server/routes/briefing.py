"""Authenticated, cached morning context consumed by alarm prefetch and console."""
from fastapi import APIRouter, Depends, Response
from companion.daily import DailyBriefing
from server.auth import verify_token
from server.config import settings
from server.runtime import get_runtime
from proactive.goals import CompanionGoalSource

router = APIRouter(prefix="/api/briefing", tags=["briefing"], dependencies=[Depends(verify_token)])
_service = None


def get_briefing_service():
    global _service
    if _service is None:
        def priorities():
            return CompanionGoalSource(get_runtime().services.companion).active_goals()
        _service = DailyBriefing(settings, priorities=priorities)
    return _service


@router.get("/morning")
async def morning_briefing(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await get_briefing_service().get()

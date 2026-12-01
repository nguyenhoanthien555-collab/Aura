from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from server.auth import verify_token
from server.runtime import get_runtime

router = APIRouter(prefix="/api/ambient", tags=["ambient"], dependencies=[Depends(verify_token)])

def get_ambient():
    service = getattr(get_runtime(), "ambient_controller", None)
    if service is None:
        raise HTTPException(503, "Ambient service is unavailable")
    return service

class PomodoroRequest(BaseModel):
    minutes: int = Field(default=25, ge=0, le=180)

@router.get("/status")
async def status():
    service = get_ambient()
    if not service.status()["metrics"]:
        await service.tick()
    return service.status()

@router.post("/pomodoro")
def pomodoro(request: PomodoroRequest):
    return get_ambient().pomodoro(request.minutes)

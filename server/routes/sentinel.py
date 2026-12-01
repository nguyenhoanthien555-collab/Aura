from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool
from server.auth import verify_token

router = APIRouter(prefix="/api/sentinel", tags=["sentinel"], dependencies=[Depends(verify_token)])

def get_sentinel():
    from companion.sentinel import TechSentinel
    from server.routes.briefing import get_briefing_service
    from server.runtime import get_runtime
    runtime = get_runtime()
    if not hasattr(runtime, "tech_sentinel"):
        runtime.tech_sentinel = TechSentinel(runtime.memory.session, get_briefing_service())
    return runtime.tech_sentinel

@router.get("/latest")
async def latest():
    service = await run_in_threadpool(get_sentinel)
    return await run_in_threadpool(service.latest)

@router.post("/refresh")
async def refresh():
    service = await run_in_threadpool(get_sentinel)
    return await service.collect()

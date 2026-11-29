from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from memory.dream import DreamConsolidator
from server.auth import verify_token
from server.runtime import get_runtime

router = APIRouter(prefix="/api/memory/dream", tags=["dream"], dependencies=[Depends(verify_token)])


def get_dream_service():
    runtime = get_runtime()
    if not hasattr(runtime, "dream_service"):
        pipeline = runtime.services.pipeline
        if pipeline is None:
            raise HTTPException(503, "Episodic memory is not configured")
        from memory.graph import EntityGraphStore
        from memory.models import EntityNode, EntityRelation
        from memory.sqlite import db_lock
        with db_lock:
            bind = pipeline.episodic.session.get_bind()
            EntityNode.__table__.create(bind, checkfirst=True)
            EntityRelation.__table__.create(bind, checkfirst=True)
        runtime.dream_service = DreamConsolidator(pipeline.episodic,
            EntityGraphStore(session=pipeline.episodic.session), user_model=pipeline.user_model)
    return runtime.dream_service


class DreamRequest(BaseModel):
    day: date


def get_semantic_dream_service():
    runtime=get_runtime()
    if not hasattr(runtime,"semantic_dream_service"):
        from brain.router import BrainRouter
        from memory.dream import SemanticDreamLearner
        digest=get_dream_service()
        runtime.semantic_dream_service=SemanticDreamLearner(digest.episodic,digest.user_model,
            llm=BrainRouter(),graph=digest.graph)
    return runtime.semantic_dream_service


@router.post("/consolidate")
def consolidate(request: DreamRequest):
    from zoneinfo import ZoneInfo
    from datetime import datetime
    from server.config import settings
    today = datetime.now(ZoneInfo(settings.briefing_timezone)).date()
    if not today - timedelta(days=366) <= request.day <= today:
        raise HTTPException(422, "Day must be within the past year")
    return get_dream_service().consolidate(request.day)


@router.get("/recent")
def recent():
    return {"digests": get_dream_service().recent()}

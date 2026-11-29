"""Authenticated coordination API. Task execution still belongs to TaskRuntime."""
from fastapi import APIRouter, Depends, HTTPException
import base64
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt
from starlette.concurrency import run_in_threadpool

from server.auth import verify_token
from agent.overnight import OvernightConflict

router = APIRouter(prefix="/api/agent/overnight", tags=["overnight"], dependencies=[Depends(verify_token)])


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_ids: list[str] = Field(min_length=1, max_length=50)
    client_request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="Overnight", min_length=1, max_length=200)
    not_before: StrictInt | StrictFloat
    ends_at: StrictInt | StrictFloat


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    client_request_id: str = Field(min_length=1, max_length=128)
    decision: str = Field(pattern=r"^(ACCEPTED|NEEDS_CHANGES)$")
    note: str = Field(default="", max_length=1000)


class TemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str = Field(max_length=64)
    budget_seconds: int = Field(default=1800, ge=60, le=43200)


class EngineeringRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_root: str = Field(min_length=1,max_length=500)
    sources: list[str] = Field(min_length=1,max_length=8)
    destinations: list[str] = Field(min_length=1,max_length=8)
    objective: str = Field(min_length=1,max_length=2000)
    mode: Literal["tests","refactor","optimize"] = "tests"
    budget_seconds: int = Field(default=1800,ge=60,le=43200)


class FileHygieneRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    directory:str=Field(min_length=1,max_length=500)
    budget_seconds:int=Field(default=600,ge=60,le=43200)


@router.post('/file-hygiene/prepare')
async def prepare_file_hygiene(request:FileHygieneRequest):
    from agent.overnight_templates import prepare_file_hygiene_job
    from server.routes.agent import get_task_runtime
    task=await call(prepare_file_hygiene_job,get_task_runtime(),get_service().executor,request.directory,request.budget_seconds)
    return {'task_id':task.task_id,'status':task.status,'prepared':True}


@router.post("/engineering/prepare")
async def prepare_engineering(request: EngineeringRequest):
    from agent.overnight_templates import prepare_engineering_job
    from server.routes.agent import get_task_runtime
    from server.runtime import get_runtime
    runtime = get_runtime()
    task = await call(prepare_engineering_job,get_task_runtime(),get_service().executor,
        runtime.config.get("tools",{}).get("commands",{}),request.project_root,request.sources,
        request.destinations,request.objective,request.mode,request.budget_seconds)
    return {"task_id":task.task_id,"status":task.status,"prepared":True}


@router.get("/templates")
def list_templates():
    from agent.overnight_templates import TEMPLATES
    return {"templates": [{"id": key, **value} for key, value in TEMPLATES.items()]}


@router.post("/templates/prepare")
async def prepare(request: TemplateRequest):
    from agent.overnight_templates import prepare_template
    from server.routes.agent import get_task_runtime
    from server.runtime import get_runtime
    runtime = get_runtime()
    task = await call(prepare_template, get_task_runtime(), get_service().executor,
        runtime.config.get("tools", {}).get("commands", {}), request.template_id, request.budget_seconds)
    return {"task_id": task.task_id, "status": task.status, "prepared": True}


def get_service():
    from server.runtime import get_runtime
    service = getattr(get_runtime(), "overnight_service", None)
    if service is None:
        raise HTTPException(503, "Overnight coordinator is unavailable")
    return service


def require_scheduler():
    from server.runtime import get_runtime
    runtime = get_runtime()
    if not getattr(getattr(runtime, "daemon", None), "is_running", False):
        raise HTTPException(503, "Enable server.daemon.enabled and restart Aura before scheduling")


async def call(method, *args, **kwargs):
    try:
        return await run_in_threadpool(method, *args, **kwargs)
    except KeyError:
        raise HTTPException(404, "Overnight resource not found")
    except OvernightConflict as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))
    except PermissionError:
        raise HTTPException(403, "Project source access is not permitted by configured roots")


@router.get("/readiness")
def readiness():
    service = get_service()
    from server.runtime import get_runtime
    active = bool(getattr(getattr(get_runtime(), "daemon", None), "is_running", False))
    from core.task_acceptance import VERIFIER_TOOL
    verifier_reason = service.executor.check(VERIFIER_TOOL)
    return {"ready": active and not service._closed, "scheduler_running": active,
            "max_window_seconds": 43200, "max_tasks": 50,
            "reason": "COORDINATOR_CLOSED" if service._closed else "" if active else "DAEMON_DISABLED",
            "task_source": "PREPARED_DURABLE_TASKS",
            "acceptance_available": not bool(verifier_reason),
            "acceptance_reason": verifier_reason,
            "acceptance_kinds": ["file_exists", "json_fields", "text_sections"]}


@router.get("/batches")
async def list_batches(limit: int = 20):
    return {"batches": await call(get_service().list, limit)}


@router.get("/prepared")
async def prepared_tasks():
    return {"tasks": await call(get_service().prepared)}


@router.post("/batches")
async def create_batch(request: BatchRequest):
    require_scheduler()
    return await call(get_service().create, **request.model_dump())


@router.get("/batches/{batch_id}")
async def batch_status(batch_id: str):
    return await call(get_service().status, batch_id)


@router.get("/batches/{batch_id}/report")
async def batch_report(batch_id: str):
    return {"schema_version": 2, "report": await call(get_service().status, batch_id)}


@router.post("/batches/{batch_id}/tasks/{task_id}/review")
async def review_task(batch_id: str, task_id: str, request: ReviewRequest):
    return await call(get_service().review, batch_id, task_id, **request.model_dump())


@router.get("/batches/{batch_id}/tasks/{task_id}/reviews")
async def review_history(batch_id: str, task_id: str):
    return {"reviews": await call(get_service().reviews, batch_id, task_id)}


@router.get("/batches/{batch_id}/tasks/{task_id}/artifacts/{criterion_id}")
async def artifact_snapshot(batch_id: str, task_id: str, criterion_id: str):
    from fastapi.responses import JSONResponse
    snapshot = await call(get_service().artifact, batch_id, task_id, criterion_id)
    return JSONResponse({"name": snapshot["name"], "sha256": snapshot["sha256"],
                         "bytes": len(snapshot["content"]),
                         "content_base64": base64.b64encode(snapshot["content"]).decode("ascii")},
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/batches/{batch_id}/pause")
async def pause_batch(batch_id: str):
    return await call(get_service().pause, batch_id)


@router.post("/batches/{batch_id}/resume")
async def resume_batch(batch_id: str):
    require_scheduler()
    return await call(get_service().resume, batch_id)


@router.post("/batches/{batch_id}/cancel")
async def cancel_batch(batch_id: str):
    return await call(get_service().pause, batch_id, cancel=True)

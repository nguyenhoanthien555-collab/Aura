"""
Chat endpoints (non-streaming).
"""
import time
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from server.runtime import get_runtime
from server.session import session_manager
from server.auth import verify_token
from server.errors import classify
from server.models import ChatRequest, ChatResponse, chat_turn_ids
from core.logger import logger


router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, token: str = Depends(verify_token)):
    """
    Process a chat message.

    Enters the existing Aura Brain/conversation pipeline.
    Reuses the existing ChatEngine and ConversationManager.
    """
    runtime = get_runtime()

    session = session_manager.ensure_session(request.session_id)

    session_manager.update_activity(session.session_id)

    # Generate or reuse client-provided message ID
    message_id = (request.context or {}).get("message_id") or str(uuid.uuid4())

    start_time = time.time()

    try:
        # Call the existing Aura chat pipeline
        # This goes through: ChatEngine -> ConversationManager -> LLM -> Memory
        #
        # Off the event loop, because every step of that pipeline is
        # synchronous and one of them is a network call to a model that may
        # take the whole `llm.timeout`. Awaiting it inline in an `async def`
        # route blocks the single ASGI loop for that entire time, so while
        # any turn is in flight nothing else is served - not `/api/health`,
        # not `/api/notifications`, and not the next agent tick from the
        # phone, which is the request most likely to arrive during a turn.
        # `ws_chat.py` already runs its own path through
        # `iterate_in_threadpool` for the same reason.
        chat_context = dict(request.context or {})
        chat_context.setdefault("message_id", message_id)
        chat_context.setdefault("session_id", session.session_id)
        if request.image:
            chat_context["image"] = request.image
            chat_context["image_mime"] = request.image_mime or "image/jpeg"
        if request.metadata:
            for k in ("client", "device", "platform"):
                if k in request.metadata and k not in chat_context:
                    chat_context[k] = request.metadata[k]
        # Normalize message content whether plain text string or dict
        raw_message = request.message
        if isinstance(raw_message, dict):
            text_message = str(raw_message.get("content", ""))
        else:
            text_message = str(raw_message)

        response = await run_in_threadpool(
            runtime.chat,
            text_message,
            session_id=session.session_id,
            source="text",
            context=chat_context,
        )

        elapsed = time.time() - start_time
        turn_ids = chat_turn_ids(chat_context)
        req_id = request.request_id or turn_ids.get("request_id") or str(uuid.uuid4())
        conv_id = request.conversation_id or turn_ids.get("conversation_id") or session.session_id
        provider_name = getattr(
            runtime.engine.conversation.llm,
            "provider_name",
            "agy_pc"
        )
        model_name = getattr(
            runtime.engine.conversation.llm,
            "model_name",
            "gemini-3.8-flash-low"
        )

        return ChatResponse(
            session_id=session.session_id,
            reply=response.text,
            message_id=message_id,
            request_id=req_id,
            conversation_id=conv_id,
            status="ok",
            provider_id="agy_pc" if "antigravity" in str(provider_name).lower() or "agy" in str(provider_name).lower() else str(provider_name),
            model_id=str(model_name),
            source_verified=True,
            transport_id="LAN",
            metadata={
                "elapsed_seconds": elapsed,
                "provider": str(provider_name),
                "persona_version": request.persona_version or "yuna-v1",
            }
        )

    except Exception as e:
        elapsed = time.time() - start_time

        failure = classify(e)

        # The exception text can carry internal hosts, filesystem paths or
        # provider key fragments, so it is logged and never returned. The
        # log is where "which provider, which exception" lives; the client
        # gets the category and the message_id that ties the two together.
        logger.error(
            "Chat failed (message_id=%s, classified=%s): %s: %s",
            message_id,
            failure.code,
            type(e).__name__,
            e,
        )

        detail = {
            "error": failure.code,
            "message": failure.message,
            "elapsed_seconds": elapsed,
            "message_id": message_id,
        }

        headers = None

        if failure.retry_after is not None:
            # Standard, and the reason a 429 is worth distinguishing at
            # all: a client can obey it without parsing the body.
            headers = {"Retry-After": str(int(failure.retry_after))}

        raise HTTPException(
            status_code=failure.status,
            detail=detail,
            headers=headers,
        )


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, token: str = Depends(verify_token)):
    """Get session info."""
    session = session_manager.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    return {
        "session_id": session.session_id,
        "created_at": session.created_at,
        "last_activity": session.last_activity,
        "message_count": session.message_count,
    }


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, token: str = Depends(verify_token)):
    """Delete a session."""
    if session_manager.delete_session(session_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/chat/history")
def get_chat_history(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session_id: str | None = None,
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    token: str = Depends(verify_token),
) -> dict:
    """
    Get conversation transcript history.
    """
    from sqlalchemy import func, select
    from memory.models import Message
    from memory.sqlite import SessionLocal, db_lock

    with db_lock:
        session = SessionLocal()
        try:
            stmt = select(Message)
            if session_id:
                stmt = stmt.where(Message.session_id == session_id)

            count_stmt = select(func.count(Message.id))
            if session_id:
                count_stmt = count_stmt.where(Message.session_id == session_id)
            total = session.scalar(count_stmt) or 0

            if order == "desc":
                stmt = stmt.order_by(Message.id.desc())
            else:
                stmt = stmt.order_by(Message.id.asc())

            stmt = stmt.offset(offset).limit(limit)
            rows = session.execute(stmt).scalars().all()

            return {
                "messages": [
                    {
                        "id": m.id,
                        "role": m.role,
                        "content": m.content,
                        "timestamp": m.timestamp,
                        "session_id": m.session_id,
                    }
                    for m in rows
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        finally:
            session.close()
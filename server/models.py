"""
Chat request/response models.

Every inbound model carries explicit size limits. The API is exposed to a
phone over a network, so "how big can this be" is a server-side decision,
not something the client gets to choose.
"""
from pydantic import BaseModel, Field, field_validator
from typing import Optional, Dict, Any, Union
from uuid import uuid4

from server.config import settings


def chat_turn_ids(context: Dict[str, Any]) -> Dict[str, str]:
    """Allow optional client correlation IDs across both chat transports."""
    return {
        key: value
        for key in ("request_id", "conversation_id", "client_msg_id")
        if isinstance(value := context.get(key), str) and 0 < len(value) <= 128
    }


class ChatRequest(BaseModel):
    """Chat request conforming to standard and Unified Logical Chat contracts."""
    session_id: Optional[str] = Field(
        default_factory=lambda: str(uuid4()),
        max_length=128,
    )
    message: Union[str, Dict[str, Any]] = Field(
        ...,
        description="Text message string or structured message dict {'role': 'user', 'content': '...'}",
    )
    request_id: Optional[str] = None
    conversation_id: Optional[str] = None
    client_msg_id: Optional[str] = None
    provider_policy: Optional[str] = "STRICT_AGY"
    source_constraints: Optional[list[str]] = None
    persona_version: Optional[str] = "yuna-v1"
    context_cursor: Optional[str] = None
    image: Optional[str] = Field(default=None, description="Base64 encoded image attachment")
    image_mime: Optional[str] = Field(default="image/jpeg", description="MIME type of image attachment")
    context: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def validate_message_content(cls, v: Union[str, Dict[str, Any]]) -> Union[str, Dict[str, Any]]:
        if isinstance(v, str):
            if len(v) < 1:
                raise ValueError("Message string cannot be empty")
            if len(v) > settings.max_message_length:
                raise ValueError(f"Message exceeds maximum allowed length of {settings.max_message_length}")
            return v
        elif isinstance(v, dict):
            if "content" not in v or not isinstance(v["content"], str):
                raise ValueError("Structured message must contain a 'content' string field")
            content = v["content"]
            if len(content) < 1:
                raise ValueError("Structured message content cannot be empty")
            if len(content) > settings.max_message_length:
                raise ValueError(f"Structured message content exceeds maximum allowed length of {settings.max_message_length}")
            return v
        raise ValueError("Message must be a string or a structured message dict")


class ChatResponse(BaseModel):
    """Chat response with Section 7.1 Unified Metadata."""
    session_id: str
    reply: str
    message_id: str = Field(default_factory=lambda: str(uuid4()))
    request_id: Optional[str] = None
    conversation_id: Optional[str] = None
    status: str = "ok"
    provider_id: str = "agy_pc"
    model_id: str = "gemini-3.8-flash-low"
    source_verified: bool = True
    transport_id: str = "LAN"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class StreamChunk(BaseModel):
    """Single chunk of a streaming response."""
    session_id: str
    chunk: str
    index: int
    is_final: bool = False
    message_id: Optional[str] = None

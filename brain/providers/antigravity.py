"""
Antigravity CLI Provider for Aura.

Uses the local Google Antigravity CLI binary (`agy.exe`) to execute prompts
against Gemini 3.8 Flash (Low, Medium, High) and Claude models.
No API key or external cloud billing is required; it leverages the user's
authenticated Google Antigravity session with auto-refreshing OAuth credentials.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Generator

from core.config import load_config
from core.logger import logger
from brain.providers.base import BaseProvider
from brain.providers.errors import (
    ProviderUnavailableError,
    ProviderTimeoutError,
)
from brain.native_fc import ModelTurn, ToolCallRequest


class AntigravityProvider(BaseProvider):
    provider_name = "antigravity"
    supports_text = True
    supports_vision = True

    def __init__(
        self,
        model: str | None = None,
        timeout: float = 60.0,
        effort: str = "low",
        cli_path: str | Path | None = None,
    ):
        config = load_config().get("llm", {})
        self.model = (
            model
            or config.get("antigravity_model")
            or os.getenv("ANTIGRAVITY_MODEL")
            or "gemini-3.8-flash-low"
        )
        self.timeout = float(timeout or config.get("timeout", 60.0))
        self.effort = str(effort or config.get("antigravity_effort") or "low").strip().lower()

        # Locate agy.exe
        resolved_path = (
            cli_path
            or os.getenv("ANTIGRAVITY_CLI_PATH")
            or config.get("antigravity_path")
        )
        if resolved_path and Path(resolved_path).is_file():
            self.cli_path = Path(resolved_path)
        else:
            default_path = Path.home() / ".gemini" / "bin" / "agy.exe"
            if default_path.is_file():
                self.cli_path = default_path
            else:
                which_agy = shutil.which("agy")
                if which_agy:
                    self.cli_path = Path(which_agy)
                else:
                    raise ProviderUnavailableError(
                        f"Antigravity CLI binary 'agy.exe' not found at {default_path} or in PATH."
                    )

    def generate(self, prompt: str, context: dict | None = None) -> str:
        from brain.providers.antigravity_inference import infer,image_bytes
        images=[]
        if context and context.get("data_only") is True:
            return self.generate_data(prompt)
        if context:
            if context.get("image"):
                value=str(context["image"])
                images.append(image_bytes(value if value.startswith("data:") else "data:image/png;base64,"+value))
            if context.get("image_path"):
                raise ProviderUnavailableError("Pass inline image bytes; inference cannot read arbitrary host image paths")
        envelope=infer(self,prompt,images=images)
        response=envelope.get("response")
        if not isinstance(response,str):raise ProviderUnavailableError("CLI returned no text response")
        return response.strip()

    def generate_data(self, prompt: str) -> str:
        from brain.providers.antigravity_inference import infer
        envelope=infer(self,prompt)
        response=envelope.get("response")
        if not isinstance(response,str):raise ProviderUnavailableError("CLI returned no data response")
        return response.strip()

    def stream(self, prompt: str, context: dict | None = None) -> Generator[str,None,None]:
        # Buffered inference deliberately exposes no independent CLI tool runner.
        # Consumers still receive the standard iterator contract.
        response=self.generate(prompt,context=context)
        if response:yield response

    def generate_with_tools(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        from brain.providers.antigravity_inference import infer,image_bytes
        names={str(item.get("function",item).get("name","")) for item in tools}
        names.discard("")
        schema={"type":"object","additionalProperties":False,"properties":{
            "thought":{"type":"string"},"tool_calls":{"type":"array","maxItems":8,"items":{
                "type":"object","additionalProperties":False,"properties":{
                    "name":{"type":"string",**({"enum":sorted(names)} if names else {})},
                    "arguments":{"type":"object"}},"required":["name","arguments"]}},
            "final_answer":{"type":"string"}},"required":["thought","tool_calls","final_answer"]}
        prompt=["SYSTEM INSTRUCTIONS\n"+system,
            "Return a JSON action proposal using this catalog. Never execute proposed actions with CLI tools.\n"+json.dumps(tools,ensure_ascii=False)]
        images=[]
        for message in messages:
            content=message.get("content","")
            if isinstance(content,list):
                parts=[]
                for item in content:
                    if item.get("type")=="text":parts.append(str(item.get("text","")))
                    elif item.get("type")=="image_url":
                        images.append(image_bytes(item.get("image_url",{}).get("url")))
                        parts.append("[Caller-supplied image attachment "+str(len(images)-1)+"]")
                content="\n".join(parts)
            prompt.append("["+str(message.get("role","user"))+"]: "+str(content))
        envelope=infer(self,"\n".join(prompt),images=images,schema=schema)
        structured=envelope.get("structured_output")
        if not isinstance(structured,dict):
            try:structured=json.loads(envelope.get("response",""))
            except (TypeError,ValueError):raise ProviderUnavailableError("CLI returned no structured action proposal") from None
        if not isinstance(structured,dict) or set(structured)-{"thought","tool_calls","final_answer"}:
            raise ProviderUnavailableError("Malformed CLI action proposal")
        raw_calls=structured.get("tool_calls",[])
        if not isinstance(raw_calls,list) or len(raw_calls)>8:raise ProviderUnavailableError("Invalid CLI tool proposal count")
        calls=[]
        for row in raw_calls:
            if not isinstance(row,dict) or set(row)!={"name","arguments"} or row["name"] not in names or not isinstance(row["arguments"],dict):
                raise ProviderUnavailableError("CLI proposed an undeclared or malformed tool")
            calls.append(ToolCallRequest(call_id="call_"+uuid.uuid4().hex[:12],name=row["name"],arguments=row["arguments"],raw=row))
        answer=structured.get("final_answer","")
        if not isinstance(answer,str):raise ProviderUnavailableError("Invalid CLI final response")
        return ModelTurn(text=answer.strip(),tool_calls=tuple(calls))

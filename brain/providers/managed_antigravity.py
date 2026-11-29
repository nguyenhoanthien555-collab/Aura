"""
Managed Antigravity Cloud Provider.

Connects to the YUNA Gateway Managed Interactions API (/v1/yuna/agent/interactions).
Uses server-side managed credentials; never extracts desktop cookies or tokens.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Generator, Optional

from brain.native_fc import ModelTurn
from brain.providers.base import BaseProvider
from brain.providers.errors import ProviderTimeoutError, ProviderUnavailableError
from core.config import load_config
from core.logger import logger


class ManagedAntigravityProvider(BaseProvider):
    provider_name = "agy_managed_cloud"
    supports_text = True
    supports_vision = False

    def __init__(
        self,
        gateway_url: Optional[str] = None,
        bearer_token: Optional[str] = None,
        timeout: float = 60.0,
    ):
        config = load_config().get("llm", {})
        self.gateway_url = (
            gateway_url
            or os.getenv("YUNA_GATEWAY_URL")
            or config.get("yuna_gateway_url")
            or "http://127.0.0.1:8787"
        ).rstrip("/")
        self.bearer_token = (
            bearer_token
            or os.getenv("YUNA_GATEWAY_TOKEN")
            or config.get("yuna_gateway_token")
            or ""
        )
        self.timeout = float(timeout)

    def is_available(self) -> bool:
        """Check if gateway is reachable and not blocked."""
        try:
            req = urllib.request.Request(f"{self.gateway_url}/healthz")
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                return resp.status == 200
        except Exception:
            return False

    def generate(self, prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        url = f"{self.gateway_url}/v1/yuna/agent/interactions"
        payload = {
            "prompt": prompt,
            "agent": "antigravity-preview-09-2026",
            "environment_id": context.get("environment_id") if context else None,
        }
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.bearer_token}",
        }

        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                if body.get("status") == "COMPLETED":
                    return str(body.get("output", ""))
                elif body.get("status") == "BLOCKED":
                    raise ProviderUnavailableError(f"Managed Antigravity BLOCKED: {body.get('reason')}")
                raise ProviderUnavailableError(f"Unexpected agent status: {body.get('status')}")
        except urllib.error.HTTPError as e:
            parsed = None
            try:
                raw = e.read()
                err_text = raw.decode("utf-8", errors="ignore") if isinstance(raw, (bytes, bytearray)) else str(raw)
                parsed = json.loads(err_text)
            except Exception:
                parsed = None

            if isinstance(parsed, dict) and parsed.get("status") == "BLOCKED":
                raise ProviderUnavailableError(f"Managed Antigravity Agent BLOCKED: {parsed.get('reason')}")

            msg = parsed.get("error", {}).get("message", str(e)) if isinstance(parsed, dict) else str(e)
            raise ProviderUnavailableError(f"Gateway interactions error: {msg}") from e
        except urllib.error.URLError as e:
            raise ProviderUnavailableError(f"Cannot reach YUNA Gateway at {self.gateway_url}: {e.reason}") from e

    def continue_interaction(self, interaction_id: str, prompt: str) -> str:
        url = f"{self.gateway_url}/v1/yuna/agent/interactions/{interaction_id}/continue"
        payload = {"prompt": prompt}
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.bearer_token}",
        }

        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                if body.get("status") == "COMPLETED":
                    return str(body.get("output", ""))
                elif body.get("status") == "BLOCKED":
                    raise ProviderUnavailableError(f"Managed Antigravity BLOCKED: {body.get('reason')}")
                raise ProviderUnavailableError(f"Unexpected agent status: {body.get('status')}")
        except urllib.error.HTTPError as e:
            raise ProviderUnavailableError(f"Gateway interaction continue error: {e}") from e
        except urllib.error.URLError as e:
            raise ProviderUnavailableError(f"Cannot reach YUNA Gateway at {self.gateway_url}: {e.reason}") from e

    def stream(self, prompt: str, context: Optional[Dict[str, Any]] = None) -> Generator[str, None, None]:
        res = self.generate(prompt, context)
        if res:
            yield res

    def generate_with_tools(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        prompt = system + "\n" + "\n".join(m.get("content", "") for m in messages if isinstance(m.get("content"), str))
        res = self.generate(prompt)
        return ModelTurn(text=res, tool_calls=())

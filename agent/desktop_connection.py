"""Explicit, tested API vision connection. A probe never dispatches OS input."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import secrets
import sys
import time

try:
    import sync_rs as _rust_sync
except ImportError:
    _rust_sync = None

from brain.native_fc import ModelTurn
from brain.router import BrainRouter, PROVIDER_KEYS, KEYLESS_PROVIDERS
from agent.desktop_session import DESKTOP_TOOLS, DesktopUnavailableError


def interactive_windows() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.OpenInputDesktop.restype = ctypes.c_void_p
        user32.CloseDesktop.argtypes = [ctypes.c_void_p]
        handle = user32.OpenInputDesktop(0, False, 0x0100)
        if not handle:
            return False
        user32.CloseDesktop(handle)
        return bool(user32.GetForegroundWindow())
    except Exception:
        return False


class DesktopConnection:
    def __init__(self, server, candidate_factory=None):
        self.server = server
        self._factory = candidate_factory or BrainRouter._instantiate_provider
        self._verified = None
        self._candidate = None
        self._identity = {}

    def _selection(self):
        config = self.server.config.get("llm") or {}
        provider = (config.get("task_models") or {}).get("vision", "")
        return str(provider or ""), config

    def _fingerprint(self):
        provider, config = self._selection()
        env = {key: os.environ.get(key, "") for key in (*PROVIDER_KEYS.values(),
               "OPENAI_BASE_URL", "GEMINI_BASE_URL", "CUSTOM_BASE_URL")}
        # Secrets contribute to invalidation, never to the public response.
        if _rust_sync is not None:
            try:
                return _rust_sync.compute_payload_hash([provider, config, env])
            except Exception:
                pass
        return hashlib.sha256(json.dumps([provider, config, env], sort_keys=True).encode()).hexdigest()

    def readiness(self):
        from server.config import settings
        provider, config = self._selection()
        vision = self.server.config.get("vision") or {}
        tools = getattr(self.server.services, "tools", None)
        allowed = [t.name for t in tools.registry.all()
                   if t.name in DESKTOP_TOOLS and tools.is_allowed(t.name)] if tools is not None else []
        checks = {
            "authentication": bool(settings.auth_token),
            "interactive_windows": interactive_windows(),
            "primary_monitor": vision.get("monitor", 1) == 1,
            "capture_enabled": vision.get("enabled") is not False and bool(vision.get("capture_screen")),
            "cloud_enabled": bool(vision.get("send_screen_to_cloud")),
            "desktop_tools": bool(allowed),
            "api_provider": provider in {*PROVIDER_KEYS,*KEYLESS_PROVIDERS} and provider != "chatgpt_web",
            "credential": provider in KEYLESS_PROVIDERS or bool(os.environ.get(PROVIDER_KEYS.get(provider, ""), "")),
            "probe_verified": self._verified is not None and self._verified == self._fingerprint(),
        }
        return {"ready": all(checks.values()), "checks": checks,
                "blocked": [name for name, passed in checks.items() if not passed],
                "provider": provider, "model": (self._identity.get("model", "") if checks["probe_verified"]
                    else config.get(f"{provider}_model", "")), "tools": allowed,
                "capture_scope": "primary_monitor", "durable_execution": False}

    def probe(self):
        from PIL import Image, ImageDraw, ImageFont
        provider, config = self._selection()
        self._verified, self._candidate, self._identity = None, None, {}
        if provider not in {*PROVIDER_KEYS,*KEYLESS_PROVIDERS} or provider == "chatgpt_web":
            raise DesktopUnavailableError("Select an API vision provider in the vision lane")
        fingerprint = self._fingerprint()
        started = time.monotonic()
        candidate = None
        def result(**values):
            return {"provider": provider, "model": str(getattr(candidate, "model", "") or config.get(f"{provider}_model", "")),
                    "latency_ms": round((time.monotonic() - started) * 1000),
                    "synthetic_image": True, "physical_acceptance": False, **values}
        try:
            if provider not in KEYLESS_PROVIDERS and not os.environ.get(PROVIDER_KEYS[provider]):
                return result(ok=False, error="authentication", http_status=None)
            candidate = self._factory(provider, config)
            if candidate is None or not callable(getattr(candidate, "generate_with_tools", None)):
                return result(ok=False, error="native_tools_unsupported")
            if getattr(candidate, "supports_vision", None) is False:
                return result(ok=False, error="image_unsupported")
            # Some legacy constructors reread disk. The effective server selection wins.
            selected_model = config.get(f"{provider}_model")
            if selected_model:
                candidate.model = selected_model
            marker = "".join(secrets.choice("23456789") for _ in range(6))
            picture = Image.new("RGB", (640, 240), "white")
            try:
                font = ImageFont.truetype("arial.ttf", 64)
            except OSError:
                font = ImageFont.load_default(size=64)
            ImageDraw.Draw(picture).text((70, 70), marker, fill="black", font=font)
            buffer = io.BytesIO()
            picture.save(buffer, format="PNG")
            url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
            messages = [{"role": "user", "content": [
                {"type": "text", "text": "Read the digits in this test image. Call report_visual_marker once with the exact digits. Do not return prose."},
                {"type": "image_url", "image_url": {"url": url}},
            ]}]
            tool = {"type": "function", "function": {"name": "report_visual_marker",
                "description": "Report the digits visible in the synthetic test image; does not execute anything.",
                "parameters": {"type": "object", "properties": {"marker": {"type": "string"}},
                               "required": ["marker"], "additionalProperties": False}}}
            turn = candidate.generate_with_tools("You are testing image and native function support.", messages, [tool])
            if not isinstance(turn, ModelTurn):
                return result(ok=False, error="malformed_response")
            if (len(turn.tool_calls) != 1 or turn.tool_calls[0].name != "report_visual_marker"
                    or not isinstance(turn.tool_calls[0].arguments, dict)
                    or set(turn.tool_calls[0].arguments) != {"marker"}):
                return result(ok=False, error="native_tool_contract_failed")
            if turn.tool_calls[0].arguments != {"marker": marker}:
                return result(ok=False, error="visual_marker_mismatch")
            if fingerprint != self._fingerprint():
                return result(ok=False, error="configuration_changed_during_probe")
            self._candidate, self._verified = candidate, fingerprint
            self._identity = {"provider": provider, "model": str(getattr(candidate, "model", ""))}
            return result(ok=True)
        except DesktopUnavailableError:
            raise
        except Exception as error:
            from brain.providers.errors import classify_provider_error
            return result(ok=False, **classify_provider_error(error))

    def guard(self):
        if self._verified is None or self._verified != self._fingerprint():
            raise DesktopUnavailableError("Vision model configuration changed or has not passed its probe")
        config = self.server.config.get("vision") or {}
        if config.get("enabled") is False or not config.get("capture_screen") or not config.get("send_screen_to_cloud"):
            raise PermissionError("Desktop capture/cloud permission is disabled")
        if not interactive_windows():
            raise DesktopUnavailableError("Interactive Windows desktop is unavailable")

    def require_verified(self):
        self.guard()
        return self._candidate

    @property
    def identity(self):
        return dict(self._identity)

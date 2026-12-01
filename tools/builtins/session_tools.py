"""
Cross-Device Session Tools for AURA Computer Use (Phase 5B).

Provides first-class orchestration tools for switching operating targets
(Desktop <-> Mobile), managing the CrossDeviceBuffer, and extracting OTP codes.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.base import Parameter, SideEffect, Tool, ToolResult, ToolRisk

if TYPE_CHECKING:
    from agent.computer_use_runtime import ComputerUseRuntime
    from agent.cross_device_buffer import CrossDeviceBuffer


class SwitchTargetTool(Tool):
    """Tool to dynamically switch operating target between Desktop and Mobile."""

    name = "session.switch_target"
    description = (
        "Switch the active operating target between Windows Desktop ('desktop') "
        "and Android Mobile Companion ('mobile'). Automatically resets the coordinate "
        "space, updates the screen edge HUD, and takes a fresh observation of the new target."
    )
    risk = ToolRisk.SAFE
    capability = "session.orchestration"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(
            name="target",
            description="Target environment to switch to ('desktop' or 'mobile').",
            required=True,
            type="string",
        ),
        Parameter(
            name="reason",
            description="Brief explanation of why the target switch is needed.",
            required=False,
            type="string",
        ),
    )

    def __init__(self, runtime: "ComputerUseRuntime"):
        self.runtime = runtime

    def execute(self, target: str, reason: str = "") -> ToolResult:
        if target not in ("desktop", "mobile"):
            return ToolResult(
                ok=False,
                error=f"Invalid target '{target}'. Must be 'desktop' or 'mobile'.",
                tool=self.name,
            )
        try:
            res = self.runtime.switch_target(target=target, reason=reason)
            return ToolResult(
                ok=True,
                output=res.get("notice", f"Switched target to {target}"),
                data=res,
                tool=self.name,
            )
        except Exception as err:
            return ToolResult(
                ok=False,
                error=f"Failed to switch target: {err}",
                tool=self.name,
            )


class BufferPutTool(Tool):
    """Tool to store shared context into CrossDeviceBuffer."""

    name = "session.buffer_put"
    description = (
        "Store a value (e.g. OTP code, URL, auth token, extracted text) into the "
        "CrossDeviceBuffer for handoff between devices."
    )
    risk = ToolRisk.SAFE
    capability = "session.buffer"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(
            name="key",
            description="Identifier key (e.g. 'otp_code', 'target_url').",
            required=True,
            type="string",
        ),
        Parameter(
            name="value",
            description="Content to store.",
            required=True,
            type="string",
        ),
        Parameter(
            name="data_type",
            description="Semantic data type ('otp_code', 'url', 'text', 'auth_token', 'clipboard').",
            required=False,
            type="string",
        ),
        Parameter(
            name="ttl_seconds",
            description="Optional TTL in seconds (default 300).",
            required=False,
            type="number",
        ),
    )

    def __init__(self, buffer: "CrossDeviceBuffer"):
        self.buffer = buffer

    def execute(
        self,
        key: str,
        value: str,
        data_type: str = "text",
        ttl_seconds: float = 300.0,
    ) -> ToolResult:
        try:
            entry = self.buffer.put(
                key=key,
                value=value,
                data_type=data_type,
                ttl_seconds=ttl_seconds,
            )
            return ToolResult(
                ok=True,
                output=f"Stored '{key}' ({data_type}) into cross-device buffer: {entry.masked_value}",
                data={"key": key, "data_type": data_type},
                tool=self.name,
            )
        except Exception as err:
            return ToolResult(
                ok=False,
                error=f"buffer_put failed: {err}",
                tool=self.name,
            )


class BufferGetTool(Tool):
    """Tool to retrieve a stored value from CrossDeviceBuffer."""

    name = "session.buffer_get"
    description = (
        "Retrieve a stored value from the CrossDeviceBuffer by key. "
        "Set consume=true for one-time values like OTP codes."
    )
    risk = ToolRisk.SAFE
    capability = "session.buffer"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(
            name="key",
            description="Identifier key to retrieve.",
            required=True,
            type="string",
        ),
        Parameter(
            name="consume",
            description="Whether to mark this value as consumed (default false).",
            required=False,
            type="boolean",
        ),
    )

    def __init__(self, buffer: "CrossDeviceBuffer"):
        self.buffer = buffer

    def execute(self, key: str, consume: bool = False) -> ToolResult:
        try:
            val = self.buffer.get(key, consume=consume)
            if val is None:
                return ToolResult(
                    ok=False,
                    error=f"Key '{key}' not found or expired in cross-device buffer.",
                    tool=self.name,
                )
            return ToolResult(
                ok=True,
                output=f"Retrieved '{key}': {val}",
                data={"key": key, "value": val, "consumed": consume},
                tool=self.name,
            )
        except Exception as err:
            return ToolResult(
                ok=False,
                error=f"buffer_get failed: {err}",
                tool=self.name,
            )


class ExtractOtpTool(Tool):
    """Tool to heuristically extract OTP/2FA codes from text."""

    name = "session.extract_otp"
    description = (
        "Extract an authentication or verification OTP code from text (e.g. SMS, "
        "notification text, or screen description), applying anti-noise filters."
    )
    risk = ToolRisk.SAFE
    capability = "session.otp"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(
            name="text",
            description="Unstructured text containing the verification code.",
            required=True,
            type="string",
        ),
        Parameter(
            name="store_key",
            description="Optional buffer key to store the code into (e.g. 'latest_otp').",
            required=False,
            type="string",
        ),
    )

    def __init__(self, buffer: "CrossDeviceBuffer | None" = None):
        self.buffer = buffer

    def execute(self, text: str, store_key: str = "latest_otp") -> ToolResult:
        try:
            from agent.cross_device_buffer import CrossDeviceBuffer

            otp = CrossDeviceBuffer.extract_otp(text)
            if not otp:
                return ToolResult(
                    ok=False,
                    error="No valid OTP verification code found in provided text.",
                    tool=self.name,
                )
            if self.buffer and store_key:
                self.buffer.put(key=store_key, value=otp, data_type="otp_code")
            return ToolResult(
                ok=True,
                output=f"Extracted OTP code: {otp}",
                data={"otp": otp, "stored_key": store_key},
                tool=self.name,
            )
        except Exception as err:
            return ToolResult(
                ok=False,
                error=f"extract_otp failed: {err}",
                tool=self.name,
            )

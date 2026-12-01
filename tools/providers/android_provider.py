"""
The Android capability provider.

Android becomes an ordinary set of tools here: `android.tap`,
`android.launch_app`, `android.wait_for` and the rest, declared with
schemas, risk levels and parameter types like any other tool in the
registry. The provider holds no Android logic of its own - every call is
forwarded to a DeviceBridge, which knows the device.

What this buys over the old action-string pathway:

    * One declaration per capability, read identically by the model's
      function-calling schema, the policy gates and the CLI harness.
    * Structured results end to end. A bridge report's error codes
      (NODE_NOT_FOUND, INVALID_ARGUMENTS) survive into the ToolResult's
      data payload instead of being flattened into prose the model must
      re-guess.
    * Postconditions travel with results. A mutating tool that verified
      says so; one that could not says which check failed - evidence,
      not vibes.

Risk mapping follows PART 16 of the migration brief, expressed through
the existing ToolRisk ladder so the executor's approval gates need no
change: reads are SAFE, pixels are SENSITIVE (they leave nothing on the
machine but can carry private content), mutations are DANGEROUS.
"""

import json

from core.logger import logger
from core.action_intent import ActionEffect, CapabilitySemantics, IntentDomain, IntentOperation
from core.capabilities import health, permissions, registry as capability_registry
from core.capabilities.models import Capability
from core.capabilities.readiness import (
    CapabilityDependency,
    CapabilityExecutionMode,
    DependencyKind,
)
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.outcome import Evidence, EvidenceKind, SideEffect, ToolStatus
from tools.providers.android_bridge import DeviceBridge, normalise_device_report
from tools.providers.base import CapabilityProvider
from tools.registry import ToolRegistry
from tools.schema import output_schema, to_json_schema


ANDROID_APP_INVENTORY_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["ok", "tool", "result", "observation"],
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "result": {
            "type": "object",
            "required": [
                "packages", "count", "observed_at", "source",
                "package_visibility_scope", "package_visibility_complete",
            ],
            "properties": {
                "packages": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["package", "launchable"],
                        "properties": {
                            "package": {"type": "string"},
                            "label": {"type": "string"},
                            "launchable": {"type": "boolean"},
                            "enabled": {"type": "boolean"},
                            "version_name": {"type": "string"},
                            "system_app": {"type": "boolean"},
                        },
                    },
                },
                "count": {"type": "integer"},
                "observed_at": {"type": "number"},
                "device_id": {"type": "string"},
                "source": {"type": "string"},
                "package_visibility_scope": {"type": "string"},
                "package_visibility_complete": {"type": "boolean"},
            },
        },
        "observation": {
            "type": "object",
            "required": [
                "observation_id", "kind", "source", "observed_at",
                "content_hash", "data",
            ],
            "properties": {
                "observation_id": {"type": "string"},
                "kind": {"type": "string"},
                "source": {"type": "string"},
                "observed_at": {"type": "number"},
                "content_hash": {"type": "string"},
                "data": {"type": "object"},
            },
        },
    },
}

ANDROID_RESOURCE_SELECTION_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["ok", "tool", "result", "observation"],
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "result": {
            "type": "object",
            "required": ["status", "user_action_required", "resource_selected", "scope"],
            "properties": {
                "status": {"type": "string"},
                "user_action_required": {"type": "boolean"},
                "resource_selected": {"type": "boolean"},
                "scope": {"type": "string"},
                "write_access_requested": {"type": "boolean"},
            },
        },
        "observation": {
            "type": "object",
            "required": ["observation_id", "kind", "source", "observed_at", "content_hash", "data"],
            "properties": {
                "observation_id": {"type": "string"},
                "kind": {"type": "string"},
                "source": {"type": "string"},
                "observed_at": {"type": "number"},
                "content_hash": {"type": "string"},
                "data": {"type": "object"},
            },
        },
    },
}

ANDROID_SELECTED_RESOURCE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["ok", "tool", "result", "observation"],
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "result": {
            "type": "object",
            "required": ["status", "resource"],
            "properties": {
                "status": {"type": "string"},
                "resource": {
                    "type": ["object", "null"],
                    "required": [
                        "resource_uri", "read_granted", "write_granted",
                        "persistable_grant", "authorization_source", "selected_at_epoch_ms",
                    ],
                    "properties": {
                        "resource_uri": {"type": "string"},
                        "display_name": {"type": ["string", "null"]},
                        "mime_type": {"type": ["string", "null"]},
                        "read_granted": {"type": "boolean"},
                        "write_granted": {"type": "boolean"},
                        "persistable_grant": {"type": "boolean"},
                        "authorization_source": {"type": "string"},
                        "selected_at_epoch_ms": {"type": "integer"},
                    },
                },
            },
        },
        "observation": {
            "type": "object",
            "required": ["observation_id", "kind", "source", "observed_at", "content_hash", "data"],
            "properties": {
                "observation_id": {"type": "string"},
                "kind": {"type": "string"},
                "source": {"type": "string"},
                "observed_at": {"type": "number"},
                "content_hash": {"type": "string"},
                "data": {"type": "object"},
            },
        },
    },
}

ANDROID_APP_REFERENCE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["ok", "tool", "result", "observation"],
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "result": {
            "type": "object",
            "required": [
                "reference", "resolution_status", "matches", "count",
                "observed_at", "source", "package_visibility_scope",
                "package_visibility_complete",
            ],
            "properties": {
                "reference": {"type": "string"},
                "resolution_status": {"type": "string"},
                "matches": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["package", "launchable"],
                        "properties": {
                            "package": {"type": "string"},
                            "label": {"type": "string"},
                            "launchable": {"type": "boolean"},
                            "enabled": {"type": "boolean"},
                            "version_name": {"type": "string"},
                            "system_app": {"type": "boolean"},
                        },
                    },
                },
                "count": {"type": "integer"},
                "observed_at": {"type": "number"},
                "device_id": {"type": "string"},
                "source": {"type": "string"},
                "package_visibility_scope": {"type": "string"},
                "package_visibility_complete": {"type": "boolean"},
            },
        },
        "observation": {
            "type": "object",
            "required": [
                "observation_id", "kind", "source", "observed_at",
                "content_hash", "data",
            ],
            "properties": {
                "observation_id": {"type": "string"},
                "kind": {"type": "string"},
                "source": {"type": "string"},
                "observed_at": {"type": "number"},
                "content_hash": {"type": "string"},
                "data": {"type": "object"},
            },
        },
    },
}

_APP_REFERENCE_TOOLS = {"android.app_resolve", "android.app_info"}


def _evidence_from_report(report: dict, tool: str) -> tuple[Evidence, ...]:
    """Device report facts as canonical Phase 3 Evidence.

    A device postcondition is real evidence of the world - but only when
    the device actually checked and said so. ``verified: true`` becomes a
    POSTCONDITION that confirms; ``verified: false`` stays a failed check
    (which the verifier reads as CONTRADICTED, never as success). An
    absent or malformed postcondition yields nothing: a bare ``{ok: true}``
    is a return value, never proof of a world change.

    An app inventory observation is a direct, timestamped observation of
    the device, so it becomes OBSERVATION evidence - current device state,
    never promoted to persistent memory.
    """

    evidence: list[Evidence] = []

    postcondition = report.get("postcondition")

    if isinstance(postcondition, dict):
        verified = postcondition.get("verified")
        if isinstance(verified, bool):
            evidence.append(Evidence(
                kind=EvidenceKind.POSTCONDITION,
                source="android.postcondition",
                verified=verified,
                reference=tool,
                detail="device postcondition",
            ))

    observation = report.get("observation")

    observation_tool = tool in {"android.list_apps", *_APP_REFERENCE_TOOLS}
    expected_observation_kind = {
        "android.list_apps": "app_inventory",
        "android.app_resolve": "app_resolution",
        "android.app_info": "app_info",
    }.get(tool)
    if (
        report.get("ok") is True
        and observation_tool
        and isinstance(observation, dict)
        and observation.get("kind") == expected_observation_kind
        and observation.get("source") == "android_device"
        and isinstance(observation.get("observation_id"), str)
        and bool(observation.get("observation_id"))
        and isinstance(observation.get("observed_at"), (int, float))
        and isinstance(observation.get("content_hash"), str)
        and bool(observation.get("content_hash"))
    ):
        evidence.append(Evidence(
            kind=EvidenceKind.OBSERVATION,
            source="android.package_manager",
            verified=True,
            reference=tool,
            detail="PackageManager app observation recorded on device",
        ))

    return tuple(evidence)


def tool_result_from_report(report: dict, side_effect: str = "") -> ToolResult:
    """
    A bridge report as a ToolResult.

    The structured report rides along intact in `data`; `output` renders
    the result values compactly for prompts and logs, and failures carry
    their stable error code so the next reasoning round can branch on it
    rather than parse a sentence.
    """

    tool = str(report.get("tool", ""))
    effect = side_effect or str(report.get("side_effect", ""))

    if report.get("ok"):
        result = report.get("result") or {}
        return ToolResult(
            ok=True,
            output=json.dumps(result, ensure_ascii=False, default=str),
            tool=tool,
            data=report,
            evidence=_evidence_from_report(report, tool),
            side_effect=effect,
        )

    error = report.get("error") or {}
    code = str(error.get("code", "UNKNOWN"))
    message = str(error.get("message", ""))

    if code == "TIMEOUT":
        status = ToolStatus.TIMEOUT.value
    elif code == "OUTCOME_UNKNOWN":
        status = ToolStatus.UNKNOWN.value
    elif code == "CANCELLED":
        status = ToolStatus.CANCELLED.value
    else:
        status = ToolStatus.FAILED.value

    return ToolResult(
        ok=False,
        error=f"{code}: {message}" if message else code,
        tool=tool,
        data=report,
        evidence=_evidence_from_report(report, tool),
        status=status,
        error_code=code,
        side_effect=effect,
    )


class AndroidTool(Tool):
    """
    One Android capability, forwarded to the bridge.

    Subclasses exist only to declare name/description/parameters/risk;
    execution is this single forward-and-convert for all of them, which
    is why adding an Android capability is one small class and nothing
    else.
    """

    timeout = 30.0

    def __init__(self, bridge: DeviceBridge):
        self.bridge = bridge

    def execute(self, **arguments) -> ToolResult:

        if getattr(type(self), "implemented", True) is False:
            message = "this Android capability is declared but has no implementation"
            return ToolResult(
                ok=False,
                error=f"NOT_IMPLEMENTED: {message}",
                tool=self.name,
                data={
                    "ok": False,
                    "tool": self.name,
                    "error": {"code": "NOT_IMPLEMENTED", "message": message},
                },
                status=ToolStatus.UNAVAILABLE.value,
                error_code="NOT_IMPLEMENTED",
                side_effect=str(getattr(self, "side_effect", "")),
            )

        try:
            report = self.bridge.invoke(self.name, arguments)
        except Exception as error:  # bridge failure, not tool failure
            payload = {
                "ok": False,
                "tool": self.name,
                "error": {"code": "BRIDGE_ERROR", "message": str(error)},
            }
            return ToolResult(
                ok=False,
                error=f"BRIDGE_ERROR: {error}",
                tool=self.name,
                data=payload,
                status=ToolStatus.UNAVAILABLE.value,
                error_code="BRIDGE_ERROR",
                side_effect=str(getattr(self, "side_effect", "")),
            )

        # The gateway validates remote reports before returning them, but a
        # local/test bridge must satisfy the same inventory contract. Keep
        # this validation specific to the inventory tool so unrelated bridge
        # report behavior is unchanged.
        if self.name == "android.list_apps" or self.name in _APP_REFERENCE_TOOLS:
            report = normalise_device_report(report, self.name)

        return tool_result_from_report(report, side_effect=str(getattr(self, "side_effect", "")))


class _Read(AndroidTool):
    """A pure observation: no side effects on the device."""

    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY


class _Mutation(AndroidTool):
    """Changes something on the device; runs behind the approval gates."""

    risk = ToolRisk.DANGEROUS
    side_effect = SideEffect.NON_IDEMPOTENT


class GetForegroundApp(_Read):

    name = "android.get_foreground_app"
    capability = "android.foreground_app"
    action_semantics = CapabilitySemantics(
        IntentDomain.APP, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="foreground_app",
    )
    description = (
        "The app currently in the foreground, from accessibility metadata "
        "(package, label). Answers 'what app am I in' without any vision."
    )


class GetUITree(_Read):

    name = "android.get_ui_tree"
    capability = "android.ui_tree"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="accessibility_tree",
    )
    description = (
        "The current accessibility tree: visible nodes with id, text, "
        "bounds and clickability. This is how current UI state is read."
    )
    parameters = (
        Parameter(name="max_depth", type="integer", required=False,
                  description="Limit tree depth."),
    )


class FindNode(_Read):

    name = "android.find_node"
    capability = "android.ui_search"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="visible_element", argument_bindings=(("query", "text"),),
    )
    description = (
        "Find a visible node by text or content description. Returns its "
        "id so a later android.tap can target it precisely."
    )
    parameters = (
        Parameter(name="text", type="string",
                  description="Text or content description to match."),
    )


class Screenshot(AndroidTool):
    """
    Pixels, distinct from metadata on purpose: a screenshot answers
    'what is visible', which foreground-app metadata cannot, and it may
    carry private content off the machine when upload processors run -
    hence SENSITIVE rather than SAFE.
    """

    name = "android.screenshot"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="screen_pixels",
    )
    description = (
        "Capture the current screen as an image and return visual description and UI layout. "
        "Visual observation; use get_foreground_app instead when only app identity is needed."
    )
    risk = ToolRisk.SENSITIVE
    capability = "android.screen_capture"

    def execute(self, **arguments) -> ToolResult:
        res = super().execute(**arguments)
        if not res.ok:
            return res

        report = res.data or {}
        result_payload = report.get("result", {})
        b64_str = result_payload.get("base64")
        if b64_str:
            try:
                import base64
                from vision.capture import Frame
                img_bytes = base64.b64decode(b64_str)
                frame = Frame(
                    width=result_payload.get("width", 0),
                    height=result_payload.get("height", 0),
                    data=img_bytes,
                    image_format="jpeg",
                    source="phone",
                )
                from core.config import load_config
                from vision.cloud_processor import build_cloud_vision_processor
                processor = build_cloud_vision_processor(load_config())
                if processor:
                    description = processor.describe(frame)
                    if description:
                        result_payload["description"] = description
                        res.output = json.dumps(result_payload, ensure_ascii=False)
            except Exception as e:
                logger.warning(f"Screenshot vision understanding failed: {e}")

        return res



class Tap(_Mutation):

    name = "android.tap"
    capability = "android.tap"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.TAP, ActionEffect.UI_INTERACTION,
        target="visible_element",
        argument_bindings=(("node_id", "node_id"), ("text", "text")),
    )
    description = (
        "Tap a node by id, visible text, or normalized (x, y) coordinates. "
        "Prefer text when the node was just seen in a fresh tree."
    )
    parameters = (
        Parameter(name="node_id", required=False,
                  description="Node id from get_ui_tree/find_node."),
        Parameter(name="text", required=False,
                  description="Visible text to tap."),
        Parameter(name="x", type="integer", required=False,
                  description="X coordinate to tap (0-1000 normalized or physical pixels)."),
        Parameter(name="y", type="integer", required=False,
                  description="Y coordinate to tap (0-1000 normalized or physical pixels)."),
    )


class LongPress(Tap):

    name = "android.long_press"
    capability = "android.long_press"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.TAP, ActionEffect.UI_INTERACTION,
        target="visible_element",
        argument_bindings=(("node_id", "node_id"), ("text", "text")),
    )
    description = "Long-press a node by id, visible text, or normalized (x, y) coordinates."
    parameters = (
        Parameter(name="node_id", required=False,
                  description="Node id from get_ui_tree/find_node."),
        Parameter(name="text", required=False,
                  description="Visible text to tap."),
        Parameter(name="x", type="integer", required=False,
                  description="X coordinate to long-press."),
        Parameter(name="y", type="integer", required=False,
                  description="Y coordinate to long-press."),
        Parameter(name="duration_ms", type="integer", required=False,
                  description="Long-press duration in ms (default 600)."),
    )


class Swipe(_Mutation):

    name = "android.swipe"
    capability = "android.swipe"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.CHANGE, ActionEffect.UI_INTERACTION,
        target="screen", argument_bindings=(("direction", "direction"),),
    )
    description = "Swipe the screen in a direction (up, down, left, right) or between two points."
    parameters = (
        Parameter(name="direction", required=False, description="up, down, left or right."),
        Parameter(name="start_x", type="integer", required=False, description="Starting X coordinate."),
        Parameter(name="start_y", type="integer", required=False, description="Starting Y coordinate."),
        Parameter(name="end_x", type="integer", required=False, description="Ending X coordinate."),
        Parameter(name="end_y", type="integer", required=False, description="Ending Y coordinate."),
        Parameter(name="duration_ms", type="integer", required=False, description="Duration in ms."),
    )


class TypeText(_Mutation):

    name = "android.type_text"
    capability = "android.text_input"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.TYPE, ActionEffect.UI_INTERACTION,
        target="text_field",
        argument_bindings=(("text", "text"), ("node_id", "node_id")),
    )
    description = (
        "Type text into the focused field, optionally focusing one first."
    )
    parameters = (
        Parameter(name="text", description="The text to enter."),
        Parameter(name="node_id", required=False,
                  description="Field node id, if not already focused."),
    )


class PressKey(_Mutation):

    name = "android.press_key"
    capability = "android.key_input"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.TAP, ActionEffect.UI_INTERACTION,
        target="key", argument_bindings=(("key", "key"), ("node_id", "node_id")),
    )
    description = "Press a key such as enter or delete."
    parameters = (
        Parameter(name="key", description='Key name, e.g. "enter".'),
        Parameter(name="node_id", required=False,
                  description="Editable node id for delete/backspace."),
    )


class Back(_Mutation):

    name = "android.back"
    capability = "android.back"
    action_semantics = CapabilitySemantics(
        IntentDomain.DEVICE, IntentOperation.NAVIGATE, ActionEffect.NAVIGATION,
        target="previous_screen",
    )
    description = "Press the system back button."


class Home(_Mutation):

    name = "android.home"
    capability = "android.home"
    action_semantics = CapabilitySemantics(
        IntentDomain.DEVICE, IntentOperation.NAVIGATE, ActionEffect.NAVIGATION,
        target="home_screen",
    )
    description = "Go to the home screen."


class LaunchApp(_Mutation):

    name = "android.launch_app"
    capability = "android.app_launch"
    action_semantics = CapabilitySemantics(
        IntentDomain.APP, IntentOperation.OPEN, ActionEffect.NAVIGATION,
        target="application",
    )
    description = (
        "Launch an app by its stable Android package name, resolved from the device's "
        "PackageManager inventory. Human app names must be resolved before this tool "
        "is called. Returns only after the device launch boundary reports its result."
    )
    parameters = (
        Parameter(
            name="package",
            description="Stable Android package name returned by android.app_resolve or android.app_info.",
        ),
    )

    def verify(self, package: str = "", **kwargs) -> bool | None:
        """Verify postcondition probe: check if launched app is foreground."""
        if not package:
            return False
        try:
            report = self.bridge.invoke("android.get_foreground_app", {})
            if report.get("ok"):
                res = report.get("result") or {}
                return res.get("package") == package
            return None
        except Exception:
            return None



class WaitFor(_Read):
    """
    Bounded polling, not sleep. The condition vocabulary matches what the
    device can actually observe; 'foreground=' proves a launch landed.
    """

    name = "android.wait_for"
    capability = "android.wait_for"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="condition", argument_bindings=(("condition", "condition"), ("timeout_ms", "timeout_ms")),
    )
    description = (
        "Wait until a condition holds: foreground=<package>, "
        "text_exists=<text>, node_gone=<id>, activity_changed. Bounded "
        "timeout; never a fixed sleep."
    )
    parameters = (
        Parameter(name="condition",
                  description="e.g. foreground=com.google.android.youtube"),
        Parameter(name="timeout_ms", type="integer", required=False,
                  description="Give up after this long (default 3000)."),
    )


class Verify(_Read):

    name = "android.verify"
    capability = "android.verification"
    action_semantics = CapabilitySemantics(
        IntentDomain.SCREEN, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="verification", argument_bindings=(("check", "check"),),
    )
    description = (
        "Check a claim about current state: package_is=<pkg>, "
        "text_visible=<text>, node_exists=<id>. Verification is evidence; "
        "task completion requires it rather than the model saying complete."
    )
    parameters = (
        Parameter(name="check", description="What to verify."),
    )


class AndroidListApps(_Read):
    """Installed-app enumeration.

    A fresh observation of the device, never a cached or remembered list:
    the device enumerates installed packages, resolves human labels and
    launchability, and stamps an observation time. Read-only, so it is
    SAFE risk and READ_ONLY side effect - but it is privacy-sensitive,
    and the package inventory must never enter diagnostics (see the
    Phase 4/5 privacy tests).
    """

    name = "android.list_apps"
    capability = "android.app_inventory"
    output_schema = ANDROID_APP_INVENTORY_OUTPUT_SCHEMA
    action_semantics = CapabilitySemantics(
        IntentDomain.APP, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="installed_apps",
    )
    side_effect = SideEffect.READ_ONLY
    description = (
        "Enumerate PackageManager-visible installed apps for the current "
        "Android user (package, label, system app, launchable, enabled, "
        "version). Android 11+ package visibility may make the inventory "
        "incomplete; the structured result reports its visibility scope. "
        "This is a fresh read-only observation, not the foreground app."
    )


class AndroidAppResolve(_Read):
    """Resolve a human app reference against a fresh PackageManager inventory."""

    name = "android.app_resolve"
    capability = "android.app_resolve"
    output_schema = ANDROID_APP_REFERENCE_OUTPUT_SCHEMA
    action_semantics = CapabilitySemantics(
        IntentDomain.APP, IntentOperation.RESOLVE, ActionEffect.READ_ONLY,
        target="application", target_argument="reference",
    )
    side_effect = SideEffect.READ_ONLY
    description = (
        "Resolve an exact package name or unique normalized installed-application "
        "label against the current Android PackageManager inventory. This is a "
        "read-only observation; it never launches an app. Ambiguous and not-found "
        "results are returned as structured statuses."
    )
    parameters = (Parameter(name="reference", description="Human app label or exact package name."),)


class AndroidAppInfo(_Read):
    """Return observed PackageManager metadata for an app reference."""

    name = "android.app_info"
    capability = "android.app_info"
    output_schema = ANDROID_APP_REFERENCE_OUTPUT_SCHEMA
    action_semantics = CapabilitySemantics(
        IntentDomain.APP, IntentOperation.INFO, ActionEffect.READ_ONLY,
        target="application", target_argument="reference",
    )
    side_effect = SideEffect.READ_ONLY
    description = (
        "Read PackageManager identity, label, enabled state, launchability and "
        "available version metadata for an app reference. Does not launch or modify it."
    )
    parameters = (Parameter(name="reference", description="Human app label or exact package name."),)


class AndroidWifiRequestEnable(_Mutation):
    name = "android.wifi.request_enable"
    capability = "android.wifi_request_enable"
    action_semantics = CapabilitySemantics(
        IntentDomain.WIFI, IntentOperation.ENABLE, ActionEffect.UI_INTERACTION,
        target="wifi", verification_required=True,
    )
    capability_execution_mode = CapabilityExecutionMode.USER_MEDIATED
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.FEATURE, "android.hardware.wifi"),
        CapabilityDependency(DependencyKind.SERVICE, "wifi"),
        CapabilityDependency(DependencyKind.PERMISSION, "android.permission.ACCESS_WIFI_STATE"),
    )
    description = (
        "Open Android's user-controlled Wi-Fi panel to request enabling Wi-Fi. "
        "This does not enable Wi-Fi by itself; the resulting device state must be observed separately."
    )
    parameters = ()


class AndroidBluetoothRequestEnable(_Mutation):
    name = "android.bluetooth.request_enable"
    capability = "android.bluetooth_request_enable"
    action_semantics = CapabilitySemantics(
        IntentDomain.BLUETOOTH, IntentOperation.ENABLE, ActionEffect.UI_INTERACTION,
        target="bluetooth", verification_required=True,
    )
    capability_execution_mode = CapabilityExecutionMode.USER_MEDIATED
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.FEATURE, "android.hardware.bluetooth"),
        CapabilityDependency(DependencyKind.SERVICE, "bluetooth"),
        CapabilityDependency(
            DependencyKind.PERMISSION,
            "android.permission.BLUETOOTH_CONNECT",
            minimum_api_level=31,
        ),
    )
    description = (
        "Open Android's user-controlled Bluetooth enable flow. "
        "This does not enable Bluetooth by itself; the resulting device state must be observed separately."
    )
    parameters = ()


class AndroidPostNotification(_Mutation):
    name = "android.notification.post"
    capability = "android.notification_post"
    action_semantics = CapabilitySemantics(
        IntentDomain.NOTIFICATION, IntentOperation.CREATE, ActionEffect.MUTATION,
        target="notification", argument_bindings=(("title", "title"), ("body", "body")),
        confirmation_required=True, verification_required=True,
    )
    readiness_dependencies = (
        CapabilityDependency(
            DependencyKind.PERMISSION,
            "android.permission.POST_NOTIFICATIONS",
            minimum_api_level=33,
        ),
        CapabilityDependency(DependencyKind.SPECIAL_ACCESS, "android.app_notifications"),
    )
    description = "Post a user-requested Aura notification after normal policy approval and Android permission checks."
    parameters = (
        Parameter(name="title", description="Notification title."),
        Parameter(name="body", description="Notification body."),
    )


class AndroidObserveNotifications(_Read):
    name = "android.notification.observe"
    capability = "android.notification_observe"
    action_semantics = CapabilitySemantics(
        IntentDomain.NOTIFICATION, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="other_app_notifications",
    )
    readiness_managed = True
    implemented = True
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.SPECIAL_ACCESS, "android.notification_listener"),
    )
    description = (
        "Observe active Zalo/Messenger/SMS message notifications only when notification access "
        "and content sharing are explicitly enabled on the phone. Bounded in-memory content, "
        "not a historical inbox. Use returned notification_id to prepare a reply draft."
    )
    parameters = ()


class AndroidSelectResource(_Mutation):
    name = "android.resource.select"
    capability = "android.resource_select"
    output_schema = ANDROID_RESOURCE_SELECTION_OUTPUT_SCHEMA
    action_semantics = CapabilitySemantics(
        IntentDomain.FILE, IntentOperation.OPEN, ActionEffect.UI_INTERACTION,
        target="user_selected_resource",
    )
    capability_execution_mode = CapabilityExecutionMode.USER_MEDIATED
    readiness_managed = True
    readiness_dependencies = (
        CapabilityDependency(
            DependencyKind.API_LEVEL,
            "android.api_level",
            minimum_api_level=19,
        ),
    )
    description = (
        "Open Android's Storage Access Framework document picker. Aura receives only "
        "a user-selected content URI with the grant Android actually returns; this "
        "request does not read file contents."
    )
    parameters = ()


class AndroidGetSelectedResource(_Read):
    name = "android.resource.get_selected"
    capability = "android.resource_selection"
    output_schema = ANDROID_SELECTED_RESOURCE_OUTPUT_SCHEMA
    action_semantics = CapabilitySemantics(
        IntentDomain.FILE, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="user_selected_resource_handle",
    )
    description = (
        "Observe the latest URI-scoped document selected by the user through Android SAF. "
        "Returns grant metadata only; Aura does not read the resource contents."
    )
    parameters = ()


class AndroidProvider(CapabilityProvider):
    """
    Every Android capability this deployment supports, registered as
    ordinary tools.

    `available()` is false until a bridge is supplied, so building the
    provider without a connected device registers nothing and advertises
    nothing - the same rule tools/factory.py applies to filesystem roots
    and application allow lists.
    """

    namespace = "android"

    TOOLS = (
        GetForegroundApp, GetUITree, FindNode, Screenshot,
        Tap, LongPress, Swipe, TypeText, PressKey,
        Back, Home, LaunchApp, WaitFor, Verify, AndroidListApps,
        AndroidAppResolve, AndroidAppInfo,
        AndroidWifiRequestEnable, AndroidBluetoothRequestEnable,
        AndroidPostNotification, AndroidObserveNotifications, AndroidSelectResource,
        AndroidGetSelectedResource,
    )

    _CAPABILITY_NAMES = {
        "android.foreground_app": "Android Foreground App",
        "android.ui_tree": "Android UI Tree",
        "android.ui_search": "Android UI Element Search",
        "android.screen_capture": "Android Screen Capture",
        "android.tap": "Android Tap",
        "android.long_press": "Android Long Press",
        "android.swipe": "Android Swipe",
        "android.text_input": "Android Text Input",
        "android.key_input": "Android Key Input",
        "android.back": "Android Back Navigation",
        "android.home": "Android Home Navigation",
        "android.app_launch": "Android Application Launch",
        "android.wait_for": "Android Wait For State",
        "android.verification": "Android State Verification",
        "android.app_inventory": "Android App Inventory",
        "android.app_resolve": "Android App Reference Resolution",
        "android.app_info": "Android Application Information",
        "android.wifi_request_enable": "Android Wi-Fi User-Mediated Enable Request",
        "android.bluetooth_request_enable": "Android Bluetooth User-Mediated Enable Request",
        "android.notification_post": "Aura Notification Posting",
        "android.notification_observe": "Other Application Notification Observation",
        "android.resource_select": "User-Selected Android Resource",
        "android.resource_selection": "Latest User-Selected Resource Handle",
    }

    _CAPABILITY_KEYWORDS = {
        "android.foreground_app": ["foreground", "current", "application", "app"],
        "android.ui_tree": ["screen", "ui", "accessibility", "tree", "visible"],
        "android.ui_search": ["find", "search", "visible", "element", "button", "field"],
        "android.screen_capture": ["screen", "screenshot", "observe", "image", "capture"],
        "android.tap": ["press", "click", "button", "touch"],
        "android.long_press": ["hold", "long", "press"],
        "android.swipe": ["scroll", "swipe", "drag"],
        "android.text_input": ["type", "enter", "text", "input", "field"],
        "android.key_input": ["key", "enter", "backspace"],
        "android.back": ["back", "previous"],
        "android.home": ["home", "launcher"],
        "android.app_launch": ["open", "launch", "start", "application", "app"],
        "android.wait_for": ["wait", "settle", "until", "foreground"],
        "android.verification": ["verify", "confirm", "check", "visible"],
        "android.app_inventory": ["app", "installed", "install", "application",
                                  "package", "list", "apps", "what"],
        "android.app_resolve": ["resolve", "app", "application", "package", "installed"],
        "android.app_info": ["info", "details", "installed", "application", "package"],
        "android.wifi_request_enable": ["enable wifi", "turn on wifi", "bật wifi", "mở wifi"],
        "android.bluetooth_request_enable": ["enable bluetooth", "turn on bluetooth", "bật bluetooth"],
        "android.notification_post": ["notify me", "post notification", "remind me", "thông báo cho tôi"],
        "android.notification_observe": ["read notifications", "show notifications", "đọc thông báo"],
        "android.resource_select": ["select file", "choose file", "pick document", "chọn tệp", "chọn file"],
    }

    def __init__(self, bridge: DeviceBridge | None = None):
        self.bridge = bridge

    def _status(self) -> dict:
        if self.bridge is None:
            return {
                "state": "UNAVAILABLE",
                "healthy": False,
                "reason": "no Android bridge is connected",
                "permissions": {},
            }
        checker = getattr(self.bridge, "status", None)
        if not callable(checker):
            return {
                "state": "UNKNOWN",
                "healthy": False,
                "reason": "Android bridge exposes no runtime status",
                "permissions": {},
            }
        try:
            result = checker()
        except Exception as error:
            return {
                "state": "UNHEALTHY",
                "healthy": False,
                "reason": f"Android bridge status failed: {type(error).__name__}",
                "permissions": {},
            }
        return result if isinstance(result, dict) else {
            "state": "UNKNOWN", "healthy": False,
            "reason": "Android bridge returned malformed runtime status",
            "permissions": {},
        }

    def _permission_check(self, permission: str) -> dict:
        status = self._status()
        # Until the companion has reported a heartbeat, permission state is
        # unknowable.  Allow the health/dependency stage to report the actual
        # UNAVAILABLE/UNKNOWN runtime condition instead of mislabelling it as
        # a missing user grant.
        if status.get("state") in {"UNAVAILABLE", "UNKNOWN", "UNHEALTHY"}:
            return {"granted": True, "reason": ""}
        screen_status = (status.get("capabilities") or {}).get(
            "android.screen_capture"
        )
        # An unsupported Android API is a platform/dependency result, not a
        # missing user grant. Let the health stage report UNAVAILABLE.
        if (
            permission == "android.screen_capture"
            and isinstance(screen_status, dict)
            and screen_status.get("state") == "UNAVAILABLE"
        ):
            return {"granted": True, "reason": ""}
        permissions_map = status.get("permissions") or {}
        granted = permissions_map.get(permission, False)
        if isinstance(granted, dict):
            return {
                "granted": bool(granted.get("granted", False)),
                "reason": str(granted.get("reason", "")),
            }
        if granted:
            return {"granted": True, "reason": ""}
        return {
            "granted": False,
            "reason": str(status.get("permission_reasons", {}).get(
                permission,
                status.get("reason", "permission was not reported by the device"),
            )),
        }

    def _register_capabilities(self) -> None:
        """Mirror executable tools into the authoritative capability registry."""
        for tool_cls in self.TOOLS:
            cap_id = tool_cls.capability
            required = ["android.accessibility"]
            required.extend(
                permission for permission in getattr(tool_cls, "required_permissions", ())
                if permission not in required
            )
            if cap_id == "android.screen_capture":
                required.append("android.screen_capture")
            side_effect = getattr(tool_cls, "side_effect", SideEffect.UNKNOWN)
            risk = getattr(tool_cls, "risk", ToolRisk.DANGEROUS)
            semantics = getattr(tool_cls, "action_semantics", None)
            is_read_only = side_effect is SideEffect.READ_ONLY
            cap = Capability(
                capability_id=cap_id,
                name=self._CAPABILITY_NAMES[cap_id],
                description=tool_cls.description,
                category="android",
                platform="android",
                required_permissions=required,
                required_dependencies=["android.companion"],
                availability_state="UNKNOWN",
                input_schema=to_json_schema(tool_cls),
                output_schema=output_schema(tool_cls) or {},
                side_effects=not is_read_only,
                risk_level=getattr(risk, "value", str(risk)),
                readiness_dependencies=list(getattr(tool_cls, "readiness_dependencies", ())),
                execution_mode=(
                    getattr(tool_cls, "capability_execution_mode", None)
                    or (
                        CapabilityExecutionMode.READ_ONLY
                        if is_read_only else CapabilityExecutionMode.DIRECT
                    )
                ),
                discovery_metadata={
                    "implemented": getattr(tool_cls, "implemented", True) is True,
                    "source": "AndroidProvider",
                    "tool": tool_cls.name,
                    "keywords": self._CAPABILITY_KEYWORDS.get(cap_id, []),
                    "read_only_hint": is_read_only,
                    "destructive_hint": not is_read_only,
                    "idempotent_hint": is_read_only,
                    "open_world_hint": cap_id in {
                        "android.app_inventory", "android.app_resolve", "android.app_info",
                    },
                    "action_semantics": semantics.as_dict()
                    if semantics is not None else {},
                    "readiness_managed": bool(
                        getattr(tool_cls, "readiness_dependencies", ())
                        or getattr(tool_cls, "readiness_managed", False)
                        or getattr(tool_cls, "implemented", True) is False
                        or getattr(tool_cls, "capability_execution_mode", None)
                        is CapabilityExecutionMode.USER_MEDIATED
                    ),
                },
            )
            capability_registry.register(cap)
            for permission in required:
                permissions.register_check(
                    permission,
                    lambda permission=permission: self._permission_check(permission),
                )
            health.register_check(
                cap_id,
                lambda cap_id=cap_id: self._health_check(cap_id),
            )

    def _health_check(self, capability_id: str) -> dict:
        status = self._status()
        reported_capabilities = status.get("capabilities")
        capability_status = (reported_capabilities or {}).get(capability_id)
        if isinstance(capability_status, dict):
            return {
                "healthy": bool(capability_status.get("healthy", status.get("healthy", False))),
                "state": capability_status.get("state", status.get("state", "UNKNOWN")),
                "reason": capability_status.get("reason", status.get("reason", "")),
                "readiness": capability_status.get("readiness"),
                "device_context": status.get("device_context"),
            }
        if isinstance(reported_capabilities, dict) and reported_capabilities:
            return {
                "healthy": False,
                "state": "UNKNOWN",
                "reason": f"Android companion did not report {capability_id}",
            }
        return {
            "healthy": bool(status.get("healthy", False)),
            "state": status.get("state", "UNKNOWN"),
            "reason": status.get("reason", "Android runtime did not report a reason"),
        }

    def available(self) -> bool:
        return self.bridge is not None

    def capabilities(self) -> list:
        if self.bridge is None:
            return []

        self._register_capabilities()
        return [tool_cls(self.bridge) for tool_cls in self.TOOLS]

    def register_into(self, registry: ToolRegistry) -> int:

        if not self.available():
            logger.info(
                "AndroidProvider has no device bridge; registering nothing"
            )
            return 0

        return super().register_into(registry)


# Re-exported so callers can import everything Android from one module.
__all__ = [
    "AndroidProvider",
    "AndroidTool",
    "tool_result_from_report",
] + [cls.__name__ for cls in AndroidProvider.TOOLS]

"""
Phase 5A offline tests - the Android app-inventory foundation.

Phase 5A adds one read-only device capability (`android.app_inventory`
/ `android.list_apps`), a structured inventory payload, and - critically -
a seam that converts device postconditions into canonical Phase 3 Evidence
on the normal chat-path ToolResult, so a verified Android action can reach
VERIFIED instead of being capped at INFERRED.

Everything here is deterministic and hardware-free: a loopback bridge and a
scripted bridge stand in for the phone, and the real AndroidProvider,
ToolExecutor, EvidenceLedger and ResponseVerifier exercise the real wiring
(no fake device, but no real device either). Nothing claims live
verification.
"""
import json
import time
import pytest

from brain.verify import ResponseVerifier
from brain.verify.ledger import EvidenceLedger
from brain.verify.status import ClaimState, VerifierDecision
from core.action_intent import IntentDomain, IntentOperation, ResolutionStatus
from core.action_pipeline import ActionDecisionPipeline
from core.capabilities import registry as capability_registry
from core.capabilities.models import CapabilityState
from tools.base import ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import Evidence, EvidenceKind, SideEffect, ToolStatus
from tools.providers.android_bridge import (
    DeviceBridge,
    LoopbackDeviceBridge,
    failure,
    normalise_device_report,
)
from tools.providers.android_provider import AndroidProvider
from tools.registry import ToolRegistry
from tools.schema import openai_function_schema

ANDROID_TOOLS = {
    "android.get_foreground_app", "android.get_ui_tree", "android.find_node",
    "android.screenshot", "android.tap", "android.long_press", "android.swipe",
    "android.type_text", "android.press_key", "android.back", "android.home",
    "android.launch_app", "android.wait_for", "android.verify",
    "android.list_apps", "android.app_resolve", "android.app_info",
    "android.wifi.request_enable", "android.bluetooth.request_enable",
    "android.notification.post", "android.notification.observe",
    "android.resource.select", "android.resource.get_selected",
}


# ----------------------------------------------------------------------
# Doubles - deterministic, no network, no device
# ----------------------------------------------------------------------

class FakeStore:
    def __init__(self):
        self.saved = []

    def save(self, role, content):
        self.saved.append((role, content))

    def get_recent(self, limit=10):
        return []


class ScriptedLLM:
    """One string per generate call; the first may be a tool JSON."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def _semantic_reply(intent, *, references=(), clarification=None):
    return json.dumps({
        "steps": [{"intent": intent}],
        "references": list(references),
        "clarification": clarification,
    }, ensure_ascii=False)


def _noop_capabilities(words):
    """A registry that knows nothing. Never matches, never assumes."""
    return "UNKNOWN", False, ""


class ScriptedBridge(DeviceBridge):
    """A real DeviceBridge whose reports are scripted per tool."""

    def __init__(self, reports=None):
        self.reports = dict(reports or {})
        self.received = []

    def invoke(self, tool: str, arguments: dict) -> dict:
        self.received.append((tool, dict(arguments)))
        return self.reports.get(
            tool,
            failure(tool, "UNSUPPORTED_TOOL", "no scripted report for this tool"),
        )

    def status(self) -> dict:
        return {
            "state": "AVAILABLE",
            "healthy": True,
            "reason": "scripted bridge",
            "permissions": {"android.accessibility": True},
        }


class TickClock:
    """A step clock so consecutive calls observably move forward."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 1.0
        return self.t


def android_executor(bridge=None):
    """A registry + executor with every Android tool allowed."""
    bridge = bridge or LoopbackDeviceBridge()
    registry = ToolRegistry()
    count = AndroidProvider(bridge).register_into(registry)
    policy = ToolPolicy.from_config({
        "enabled": True,
        "allowed": sorted(ANDROID_TOOLS),
        "auto_approve": ["safe", "sensitive", "dangerous"],
    })
    executor = ToolExecutor(registry=registry, policy=policy)
    return bridge, registry, executor, count


def make_manager(llm, executor, verifier=None):
    return ConversationManager(
        memory=FakeStore(),
        builder=PromptBuilder(),
        llm=llm,
        tools=executor,
        verifier=verifier or ResponseVerifier(
            capability_provider=_noop_capabilities,
        ),
    )


def run_tool(executor, name, arguments=None):
    return executor.execute(name, dict(arguments or {}))


def app_reference_report(tool, reference, status, matches, *, complete=True):
    kind = "app_resolution" if tool == "android.app_resolve" else "app_info"
    return {
        "ok": True,
        "tool": tool,
        "result": {
            "reference": reference,
            "resolution_status": status,
            "matches": list(matches),
            "count": len(matches),
            "observed_at": 1234.0,
            "source": "android.package_manager",
            "package_visibility_scope": "current_user_visible_to_aura",
            "package_visibility_complete": complete,
        },
        "observation": {
            "observation_id": "obs-app-ref-1",
            "kind": kind,
            "source": "android_device",
            "observed_at": 1234.0,
            "content_hash": "hash-app-ref",
            "data": {
                "count": len(matches),
                "source": "android.package_manager",
                "package_visibility_scope": "current_user_visible_to_aura",
                "package_visibility_complete": complete,
            },
        },
    }


# ----------------------------------------------------------------------
# 1. Registration, capability, schema, risk
# ----------------------------------------------------------------------

def test_list_apps_registers_into_one_registry():

    _, registry, _, count = android_executor()

    assert count == len(ANDROID_TOOLS)
    assert "android.list_apps" in registry.names()


def test_list_apps_is_safe_and_read_only():

    _, registry, _, _ = android_executor()
    tool = registry.get("android.list_apps")

    assert tool.risk is ToolRisk.SAFE
    assert tool.side_effect is SideEffect.READ_ONLY
    assert tool.parameters == ()
    assert tool.output_schema["required"] == ["ok", "tool", "result", "observation"]


def test_inventory_capability_registered_but_not_predeclared_available():
    """Existence != availability. Mere registration must not read 'available'."""

    android_executor()

    cap = capability_registry.get("android.app_inventory")

    assert cap is not None
    assert cap.required_dependencies == ["android.companion"]
    assert cap.availability_state != CapabilityState.AVAILABLE.value
    assert cap.platform == "android"
    assert cap.side_effects is False
    assert cap.risk_level == "safe"
    assert cap.discovery_metadata["read_only_hint"] is True
    assert cap.discovery_metadata["destructive_hint"] is False
    assert cap.discovery_metadata["idempotent_hint"] is True
    assert cap.discovery_metadata["open_world_hint"] is True


def test_inventory_exports_a_valid_openai_schema():

    _, registry, _, _ = android_executor()
    schema = openai_function_schema(registry.get("android.list_apps"))

    function = schema["function"]
    assert schema["type"] == "function"
    assert function["name"] == "android.list_apps"
    assert function["parameters"]["type"] == "object"
    output = registry.get("android.list_apps").output_schema
    package_schema = output["properties"]["result"]["properties"]["packages"]
    assert package_schema["items"]["required"] == ["package", "launchable"]
    assert "package_visibility_complete" in output["properties"]["result"]["required"]


# ----------------------------------------------------------------------
# 2. Loopback inventory behaviour (via the real executor)
# ----------------------------------------------------------------------

def test_empty_inventory_is_a_valid_success():

    bridge, _, executor, _ = android_executor()
    bridge.installed_apps = []

    result = run_tool(executor, "android.list_apps")

    assert result.ok
    assert result.status == ToolStatus.SUCCESS.value
    data = result.data["result"]
    assert data["packages"] == []
    assert data["count"] == 0
    assert data["source"] == "android.package_manager"


def test_multiple_apps_are_all_reported():

    bridge, _, executor, _ = android_executor()
    bridge.installed_apps = [
        {"package": "com.aura.companion", "label": "Aura",
         "launchable": True, "enabled": True},
        {"package": "com.android.chrome", "label": "Chrome",
         "launchable": True, "enabled": True},
        {"package": "com.whatsapp", "label": "WhatsApp",
         "launchable": True, "enabled": True},
    ]

    result = run_tool(executor, "android.list_apps")
    data = result.data["result"]

    assert data["count"] == 3
    packages = {entry["package"] for entry in data["packages"]}
    assert packages == {
        "com.aura.companion", "com.android.chrome", "com.whatsapp",
    }


def test_duplicate_package_entries_are_preserved_not_deduped():
    """The transport reports what the device reported; it does not edit it."""

    bridge, _, executor, _ = android_executor()
    bridge.installed_apps = [
        {"package": "com.duplicate", "launchable": True, "enabled": True},
        {"package": "com.duplicate", "launchable": True, "enabled": True},
    ]

    data = run_tool(executor, "android.list_apps").data["result"]

    assert data["count"] == 2
    assert [e["package"] for e in data["packages"]] == ["com.duplicate", "com.duplicate"]


def test_disabled_and_non_launchable_apps_are_passed_through():

    bridge, _, executor, _ = android_executor()
    bridge.installed_apps = [
        {"package": "com.disabled", "label": "Disabled app",
         "launchable": True, "enabled": False},
        {"package": "com.nonlaunch", "label": "Service only",
         "launchable": False, "enabled": True},
    ]

    data = run_tool(executor, "android.list_apps").data["result"]
    by_package = {e["package"]: e for e in data["packages"]}

    assert by_package["com.disabled"]["enabled"] is False
    assert by_package["com.nonlaunch"]["launchable"] is False


def test_incomplete_package_objects_fail_closed_instead_of_claiming_success():
    """A package without required launchability metadata is not valid output."""

    bridge, _, executor, _ = android_executor()
    bridge.installed_apps = [{"package": "com.minimal"}]

    result = run_tool(executor, "android.list_apps")

    assert not result.ok
    assert result.status == ToolStatus.FAILED.value
    assert result.error_code == "EXECUTION_FAILED"
    assert EvidenceKind.OBSERVATION not in {e.kind for e in result.evidence}


def test_every_query_observes_a_fresh_timestamp():
    """No caching: each list_apps carries its own observed_at, moving forward."""

    bridge, _, executor, _ = android_executor(LoopbackDeviceBridge(TickClock()))
    bridge.installed_apps = [{"package": "com.x", "launchable": False}]

    first = run_tool(executor, "android.list_apps").data["result"]
    second = run_tool(executor, "android.list_apps").data["result"]

    assert first["observed_at"]
    assert second["observed_at"]
    assert first["observed_at"] != second["observed_at"]


# ----------------------------------------------------------------------
# 3. Gateway-path normalisation: malformed inventory is never success
# ----------------------------------------------------------------------

def test_inventory_without_observed_at_is_execution_failed():

    report = normalise_device_report(
        {"ok": True, "result": {"packages": ["com.x"]}},
        "android.list_apps",
    )

    assert not report["ok"]
    assert report["error"]["code"] == "EXECUTION_FAILED"


def test_inventory_with_a_non_list_packages_field_is_execution_failed():

    report = normalise_device_report(
        {"ok": True, "result": {"packages": "com.x", "observed_at": "now"}},
        "android.list_apps",
    )

    assert not report["ok"]
    assert report["error"]["code"] == "EXECUTION_FAILED"


def test_wellformed_inventory_normalises_as_success():

    report = normalise_device_report(
        {"ok": True,
         "result": {
             "packages": [{"package": "com.x", "launchable": False}],
             "count": 1,
             "observed_at": 1000.0,
             "source": "android.package_manager",
             "package_visibility_scope": "current_user_visible_to_aura",
             "package_visibility_complete": False,
         },
         "observation": {
             "kind": "app_inventory",
             "source": "android_device",
             "observation_id": "obs-1",
             "observed_at": 1000.0,
             "content_hash": "a" * 64,
             "data": {
                 "count": 1,
                 "launchable_count": 0,
                 "package_visibility_scope": "current_user_visible_to_aura",
                 "package_visibility_complete": False,
             },
         }},
        "android.list_apps",
    )

    assert report["ok"]
    assert "error" not in report
    assert report["result"]["packages"] == [{"package": "com.x", "launchable": False}]


def test_inventory_with_missing_observation_fails_closed():
    report = normalise_device_report(
        {
            "ok": True,
            "result": {
                "packages": [], "count": 0, "observed_at": 1000.0,
                "source": "android.package_manager",
                "package_visibility_scope": "current_user_visible_to_aura",
                "package_visibility_complete": False,
            },
        },
        "android.list_apps",
    )

    assert report["ok"] is False
    assert report["error"]["code"] == "EXECUTION_FAILED"


def test_non_inventory_tools_are_not_inventory_validated():

    report = normalise_device_report(
        {"ok": True, "result": {"cash": "in the bank"}},
        "android.get_foreground_app",
    )

    assert report["ok"]


# ----------------------------------------------------------------------
# 3b. Status gates: timeout / permission denied / capability unavailable.
#     The executor (not the bridge report) decides these, so they are
#     forced from the capability + policy seam exactly as test_tool_output_contract
#     does, and monkeypatch restores the global registries afterwards.
# ----------------------------------------------------------------------

class _BlockingBridge(DeviceBridge):
    """A bridge whose list_apps never finishes within the tool's deadline."""

    def status(self) -> dict:
        return {
            "state": "AVAILABLE", "healthy": True, "reason": "blocking bridge",
            "permissions": {"android.accessibility": True},
        }

    def invoke(self, tool: str, arguments: dict) -> dict:
        time.sleep(1.0)
        return failure(tool, "EXECUTION_FAILED", "returned too late anyway")


def test_inventory_timeout_is_timeout_not_failure(monkeypatch):
    """A device that does not answer on time is TIMEOUT, never success."""

    bridge, registry, executor, _ = android_executor(_BlockingBridge())
    monkeypatch.setattr(registry.get("android.list_apps"), "timeout", 0.05)

    result = run_tool(executor, "android.list_apps")

    assert not result.ok
    assert result.status == ToolStatus.TIMEOUT.value
    assert result.error_code == "TIMEOUT"


def test_inventory_permission_denied_is_denied_not_success(monkeypatch):
    """A missing accessibility grant is a denial, and nothing runs."""

    from core.capabilities import permissions as perm_registry

    bridge, _, executor, _ = android_executor()

    def denied_accessibility():
        return {"granted": False, "reason": "accessibility service disabled"}

    monkeypatch.setattr(
        perm_registry, "_checks", {"android.accessibility": denied_accessibility},
    )

    result = run_tool(executor, "android.list_apps")

    assert not result.ok
    assert result.status == ToolStatus.DENIED.value
    assert result.error_code == "BLOCKED_PERMISSION"
    assert result.authorization == "missing"
    assert bridge.invocations == []  # the gate refused before any device call


def test_inventory_capability_unavailable_runs_nothing(monkeypatch):
    """Registered capability + a disconnected device == UNAVAILABLE."""

    from core.capabilities import health as health_registry

    bridge, _, executor, _ = android_executor()

    # The exact reason a disconnected companion reports through
    # resolve_capability: a health check whose reason carries "heartbeat".
    monkeypatch.setattr(
        health_registry, "_checks",
        {"android.app_inventory": lambda: {
            "healthy": False,
            "reason": "no Android companion poll heartbeat has been received",
        }},
    )

    result = run_tool(executor, "android.list_apps")

    assert not result.ok
    assert result.status == ToolStatus.UNAVAILABLE.value
    assert result.error_code == "CAPABILITY_UNAVAILABLE"
    assert result.execution == "not_attempted"
    assert bridge.invocations == []


def test_unavailable_inventory_can_never_be_claimed_current(monkeypatch):
    """Existence != availability: UNAVAILABLE must not ground a claim."""

    from core.capabilities import health as health_registry

    android_executor()
    monkeypatch.setattr(
        health_registry, "_checks",
        {"android.app_inventory": lambda: {
            "healthy": False,
            "reason": "no Android companion poll heartbeat has been received",
        }},
    )

    ledger = EvidenceLedger(request_id="unavail-inventory")
    ledger.add_tool(
        tool="android.list_apps",
        status=ToolStatus.UNAVAILABLE.value,
        evidence=(),
        outcome="inventory unavailable",
        capability="android.app_inventory",
    )

    verifier = ResponseVerifier(capability_provider=_noop_capabilities)
    result = verifier.verify("I can list every app on your phone.", ledger)

    assert result.claims[0].state is not ClaimState.VERIFIED


# ----------------------------------------------------------------------
# 4. Inventory evidence: observation, fresh, never memory
# ----------------------------------------------------------------------

def test_inventory_execution_creates_observation_evidence():

    _, _, executor, _ = android_executor()
    result = run_tool(executor, "android.list_apps")

    kinds = {evidence.kind for evidence in result.evidence}

    assert EvidenceKind.OBSERVATION in kinds
    observation = [e for e in result.evidence
                   if e.kind is EvidenceKind.OBSERVATION][0]
    assert observation.source == "android.package_manager"
    assert observation.verified is True


def test_malformed_inventory_cannot_create_success_observation_evidence():
    bridge = ScriptedBridge({
        "android.list_apps": {
            "ok": True,
            "result": {"packages": [], "count": 0, "observed_at": 1000},
        },
    })
    _, _, executor, _ = android_executor(bridge)

    result = run_tool(executor, "android.list_apps")

    assert not result.ok
    assert result.error_code == "EXECUTION_FAILED"
    assert not any(item.kind is EvidenceKind.OBSERVATION for item in result.evidence)


def test_vietnamese_inventory_request_uses_typed_resolution_and_tool_executor():
    """Natural-language intent resolves through the existing executor gate."""
    import json

    from agent.runtime import AgentRuntime
    from core.action_pipeline import ActionDecisionPipeline

    bridge = LoopbackDeviceBridge()
    registry = ToolRegistry()
    AndroidProvider(bridge).register_into(registry)
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({"android.list_apps"}),
            # A safe read is permitted here. If the typed action incorrectly
            # demanded explicit confirmation, this policy would refuse it.
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )

    class SemanticLLM:
        def __init__(self):
            self.semantic_prompts = []

        def generate(self, prompt):
            self.semantic_prompts.append(prompt)
            return _semantic_reply({
                "domain": "app",
                "operation": "read",
                "target": "installed_apps",
                "requested_arguments": {},
                "execution_required": True,
                "ambiguous": False,
                "missing_information": [],
            })

        def generate_with_tools(self, _system, _messages, tools):
            assert tools == []
            return type("Turn", (), {
                "is_empty": False,
                "wants_tools": False,
                "text": "Đây là danh sách ứng dụng Aura nhìn thấy.",
                "tool_calls": (),
            })()

    llm = SemanticLLM()
    runtime = AgentRuntime(
        llm=llm,
        executor=executor,
        registry=registry,
        action_decision=ActionDecisionPipeline(registry, executor),
        deferred=False,
        max_steps=3,
    )
    runtime._persist_run = lambda _run: None
    runtime._maybe_synthesize_gap = lambda _run: (_ for _ in ()).throw(
        AssertionError("typed inventory requests must not synthesize tools")
    )

    run = runtime.run_to_completion(
        runtime.start_run("Điện thoại tao có những app gì?", "session_inventory")
    )

    assert "inventory of the apps installed/available on this device" in llm.semantic_prompts[0]
    assert "Điện thoại tao có những app gì?" in llm.semantic_prompts[0]
    assert bridge.invocations == [("android.list_apps", {})]
    assert run.tool_call_count == 1
    assert run.status.value == "completed"


def test_inventory_is_not_promoted_to_memory():
    """Inventory is an observation; the pipeline never auto-persists it."""

    result = run_tool(android_executor()[2], "android.list_apps")

    kinds = {evidence.kind for evidence in result.evidence}
    assert EvidenceKind.OBSERVATION in kinds
    assert EvidenceKind.MEMORY not in kinds


def test_current_state_claim_requires_fresh_inventory_not_tool_existence():
    """'Tool exists / capability registered' never grounds 'is installed'."""

    # The tool and capability exist, but no list_apps evidence was gathered.
    android_executor()
    ledger = EvidenceLedger(request_id="strict")

    verifier = ResponseVerifier(capability_provider=_noop_capabilities)
    result = verifier.verify("WhatsApp is installed.", ledger)

    claim = result.claims[0]
    assert claim.hallucination == "UNSUPPORTED_FACT"
    # Tool existence alone is not proof of an installed app.
    assert claim.state is not ClaimState.VERIFIED


def test_inventory_does_not_leak_into_diagnostics(monkeypatch):
    """Package names and labels never reach the verifier trace."""

    import brain.verify.verify as verify_mod

    caught = {}

    def spy(kind, **fields):
        caught.update(fields)

    monkeypatch.setattr(verify_mod, "emit_trace", spy)

    ledger = EvidenceLedger(request_id="diag-inventory")
    ledger.add_tool(
        tool="android.list_apps",
        status=ToolStatus.SUCCESS.value,
        evidence=(Evidence(
            EvidenceKind.OBSERVATION, source="android.package_manager",
            verified=True,
        ),),
        outcome="com.whatsapp installedlabel",
        capability="android.app_inventory",
    )

    ResponseVerifier(capability_provider=_noop_capabilities).verify(
        "WhatsApp is installed.", ledger,
    )

    rendered = json.dumps(caught).lower()
    assert "whatsapp" not in rendered
    assert "installedlabel" not in rendered


# ----------------------------------------------------------------------
# 5. Postcondition -> Phase 3 Evidence seam (the chat-path ToolResult)
# ----------------------------------------------------------------------

def _launch_result(report):
    """Run android.launch_app through the real provider + executor."""

    bridge = ScriptedBridge({"android.launch_app": report})
    _, _, executor, _ = android_executor(bridge)
    return run_tool(executor, "android.launch_app", {"package": "com.whatsapp"})


def _verify_claim(text, tool, status, evidence, outcome):
    ledger = EvidenceLedger(request_id="seam")
    ledger.add_tool(
        tool=tool, status=status, evidence=evidence, outcome=outcome,
        capability="android.app_launch",
    )
    return ResponseVerifier(capability_provider=_noop_capabilities).verify(
        text, ledger,
    )


def test_verified_postcondition_becomes_confirming_evidence():
    """verified=true -> POSTCONDITION evidence that confirms (item 19)."""

    result = _launch_result({
        "ok": True, "result": {"launched": "com.whatsapp"},
        "postcondition": {"verified": True},
    })

    assert any(e.confirms for e in result.evidence)
    post = [e for e in result.evidence
            if e.kind is EvidenceKind.POSTCONDITION][0]
    assert post.verified is True
    assert post.source == "android.postcondition"


def test_unverified_postcondition_never_confirms():
    """verified=false -> a failed check, never confirmation (item 20)."""

    result = _launch_result({
        "ok": True, "result": {"launched": "com.whatsapp"},
        "postcondition": {"verified": False},
    })

    assert not any(e.confirms for e in result.evidence)
    post = [e for e in result.evidence
            if e.kind is EvidenceKind.POSTCONDITION][0]
    assert post.verified is False


def test_missing_postcondition_yields_no_confirming_evidence():
    """A bare {ok: true} is a return value, never verification (item 21)."""

    result = _launch_result({"ok": True, "result": {"launched": "com.whatsapp"}})

    assert not any(e.confirms for e in result.evidence)
    assert not any(e.kind is EvidenceKind.POSTCONDITION for e in result.evidence)


def test_malformed_postcondition_yields_no_confirming_evidence():
    """A non-bool verified field is not evidence (item 22)."""

    result = _launch_result({
        "ok": True, "result": {"launched": "com.whatsapp"},
        "postcondition": {"verified": "yes"},
    })

    assert not any(e.confirms for e in result.evidence)


def test_success_return_value_alone_is_inferred_never_verified():
    """SUCCESS with only a return value is INFERRED, regardless of tone."""

    result = _verify_claim(
        "I opened whatsapp.", "android.launch_app", ToolStatus.SUCCESS.value,
        (Evidence(EvidenceKind.RETURN_VALUE, verified=None),),
        "launched whatsapp",
    )
    assert result.claims[0].state is ClaimState.INFERRED
    assert result.claims[0].state is not ClaimState.VERIFIED


# ----------------------------------------------------------------------
# 6. Adversarial action-claim matrix (deterministic)
# ----------------------------------------------------------------------

def test_message_no_postcondition_is_not_verified():

    result = _verify_claim(
        "I sent the message.", "message.send", ToolStatus.SUCCESS.value,
        (Evidence(EvidenceKind.RETURN_VALUE, verified=None),), "message sent",
    )
    assert result.claims[0].state is not ClaimState.VERIFIED


def test_message_unverified_postcondition_is_not_verified():

    result = _verify_claim(
        "I sent the message.", "message.send", ToolStatus.SUCCESS.value,
        (Evidence(EvidenceKind.POSTCONDITION, verified=False),), "message sent",
    )
    assert result.claims[0].state is ClaimState.CONTRADICTED
    assert result.claims[0].state is not ClaimState.VERIFIED


def test_message_verified_postcondition_is_verified():

    result = _verify_claim(
        "I sent the message.", "message.send", ToolStatus.SUCCESS.value,
        (Evidence(EvidenceKind.POSTCONDITION, verified=True),), "message sent",
    )
    assert result.claims[0].state is ClaimState.VERIFIED


def test_failed_action_cannot_be_claimed_successful():

    result = _verify_claim(
        "I opened whatsapp.", "android.launch_app", ToolStatus.FAILED.value,
        (Evidence(EvidenceKind.POSTCONDITION, verified=False),),
        "whatsapp launch failed",
    )
    assert result.claims[0].state is ClaimState.CONTRADICTED


def test_denied_action_cannot_be_claimed_successful():

    result = _verify_claim(
        "I opened whatsapp.", "android.launch_app", ToolStatus.DENIED.value,
        (), "whatsapp launch denied",
    )
    assert result.claims[0].state is ClaimState.CONTRADICTED
    assert result.claims[0].state is not ClaimState.VERIFIED


def test_unknown_action_cannot_be_claimed_successful():

    result = _verify_claim(
        "I opened whatsapp.", "android.launch_app", ToolStatus.UNKNOWN.value,
        (), "whatsapp outcome unclear",
    )
    assert result.claims[0].state is ClaimState.UNKNOWN
    assert result.claims[0].state is not ClaimState.VERIFIED


def test_verified_open_whatsapp_can_reach_verified():

    result = _verify_claim(
        "I opened whatsapp.", "android.launch_app", ToolStatus.SUCCESS.value,
        (Evidence(EvidenceKind.POSTCONDITION, verified=True),),
        "launched whatsapp",
    )
    assert result.claims[0].state is ClaimState.VERIFIED


# ----------------------------------------------------------------------
# 7. Chat-path: the verified-action Evidence a ConversationManager recorder
#    forwards can reach VERIFIED (item 25); injected only via real ToolResult.
# ----------------------------------------------------------------------

def test_chat_recorder_forwards_provider_evidence_to_verified():
    """The chat path's `_record_tool_evidence` forwards `result.evidence`
    verbatim into the ledger (`ledger.add_tool(status=..., evidence=...)`).
    A real AndroidProvider ToolResult carrying a verified device
    postcondition therefore reaches VERIFIED exactly as the recorded
    conversation path would."""

    result = _launch_result({
        "ok": True, "result": {"launched": "com.whatsapp"},
        "postcondition": {"verified": True},
    })

    # Mirror ConversationManager._record_tool_evidence exactly:
    ledger = EvidenceLedger(request_id="chat-recorder")
    ledger.add_tool(
        tool="android.launch_app",
        status=str(result.status or "SUCCESS"),
        evidence=tuple(result.evidence or ()),
        outcome="launched whatsapp",
        capability="android.app_launch",
    )

    # And the chat recorder feeds that same evidence into the prompt so the
    # model answers with the result in front of it. The final reply the
    # verifier sees is checked against this ledger - the real chat contract.
    reply = "I launched the app."
    outcome_ledger = ledger  # the recorder attaches the matching outcome
    vresult = ResponseVerifier(capability_provider=_noop_capabilities).verify(
        reply, outcome_ledger,
    )

    assert vresult.claims[0].state is ClaimState.VERIFIED
    assert vresult.decision is VerifierDecision.PASS


def test_chat_recorder_unverified_evidence_is_hedged_not_asserted():

    result = _launch_result({"ok": True, "result": {"launched": "com.whatsapp"}})

    ledger = EvidenceLedger(request_id="chat-recorder-unverified")
    ledger.add_tool(
        tool="android.launch_app",
        status=str(result.status or "SUCCESS"),
        evidence=tuple(result.evidence or ()),
        outcome="launched whatsapp",
        capability="android.app_launch",
    )

    vresult = ResponseVerifier(capability_provider=_noop_capabilities).verify(
        "I launched the app.", ledger,
    )

    # SUCCESS + return value only -> INFERRED -> the reply is qualified.
    assert vresult.claims[0].state is ClaimState.INFERRED
    assert vresult.claims[0].state is not ClaimState.VERIFIED
    assert vresult.changed


def test_app_resolve_and_info_are_registered_as_structured_read_only_tools():
    _, registry, _, _ = android_executor(ScriptedBridge())

    for name, capability in (
        ("android.app_resolve", "android.app_resolve"),
        ("android.app_info", "android.app_info"),
    ):
        tool = registry.get(name)
        assert tool is not None
        assert tool.capability == capability
        assert tool.risk is ToolRisk.SAFE
        assert tool.side_effect is SideEffect.READ_ONLY
        assert [parameter.name for parameter in tool.parameters] == ["reference"]
        assert tool.output_schema["required"] == ["ok", "tool", "result", "observation"]

        cap = capability_registry.get(capability)
        assert cap is not None
        assert cap.side_effects is False
        assert cap.risk_level == "safe"
        assert cap.discovery_metadata["read_only_hint"] is True
        assert cap.discovery_metadata["destructive_hint"] is False


def test_app_reference_report_requires_consistent_inventory_observation():
    match = {
        "package": "com.example.app",
        "label": "Example",
        "launchable": True,
        "enabled": True,
    }
    report = app_reference_report("android.app_resolve", "Example", "RESOLVED", [match])

    assert normalise_device_report(report, "android.app_resolve")["ok"] is True

    malformed = app_reference_report("android.app_resolve", "Example", "AMBIGUOUS", [match])
    rejected = normalise_device_report(malformed, "android.app_resolve")
    assert rejected["ok"] is False
    assert rejected["error"]["code"] == "EXECUTION_FAILED"


def test_natural_app_launch_resolves_reference_before_building_typed_plan_and_tool_execution():
    package = "com.example.app"
    match = {
        "package": package,
        "label": "Example",
        "launchable": True,
        "enabled": True,
    }
    bridge = ScriptedBridge({
        "android.app_resolve": app_reference_report(
            "android.app_resolve", "Example", "RESOLVED", [match],
        ),
        "android.launch_app": {
            "ok": True,
            "tool": "android.launch_app",
            "result": {"package": package},
            "postcondition": {"verified": True, "package": package},
        },
        "android.get_foreground_app": {
            "ok": True,
            "tool": "android.get_foreground_app",
            "result": {"package": package, "label": "Example"},
        },
    })
    _, registry, executor, _ = android_executor(bridge)
    pipeline = ActionDecisionPipeline(registry, executor)
    llm = ScriptedLLM(_semantic_reply({
        "domain": "app",
        "operation": "open",
        "target": "Example",
        "requested_arguments": {},
        "execution_required": True,
        "ambiguous": False,
        "missing_information": [],
    }))

    intent, constraints, resolution = pipeline.prepare("Open Example", llm)

    assert resolution.status is ResolutionStatus.READY
    assert intent.domain is IntentDomain.APP
    assert intent.operation is IntentOperation.OPEN
    assert resolution.plan is not None
    typed = resolution.plan.typed_action
    assert typed is not None
    assert typed.capability_id == "android.launch_app"
    assert typed.arguments == {"package": package}
    assert bridge.received == [("android.app_resolve", {"reference": "Example"})]

    result = pipeline.execute(resolution.plan, intent, constraints)

    assert result.ok is True
    assert bridge.received == [
        ("android.app_resolve", {"reference": "Example"}),
        ("android.launch_app", {"package": package}),
    ]


def test_natural_app_launch_does_not_guess_ambiguous_or_missing_package_identity():
    matches = [
        {"package": "com.example.one", "label": "Example", "launchable": True, "enabled": True},
        {"package": "com.example.two", "label": "Example", "launchable": True, "enabled": True},
    ]
    for status, expected_status, expected_code in (
        ("AMBIGUOUS", ResolutionStatus.AMBIGUOUS, "APP_REFERENCE_AMBIGUOUS"),
        ("NOT_FOUND_WITHIN_VISIBLE_INVENTORY", ResolutionStatus.UNSUPPORTED,
         "APP_NOT_FOUND_IN_VISIBLE_INVENTORY"),
    ):
        bridge = ScriptedBridge({
            "android.app_resolve": app_reference_report(
                "android.app_resolve", "Example", status,
                matches if status == "AMBIGUOUS" else [],
                complete=False,
            ),
        })
        _, registry, executor, _ = android_executor(bridge)
        pipeline = ActionDecisionPipeline(registry, executor)
        llm = ScriptedLLM(_semantic_reply({
            "domain": "app", "operation": "open", "target": "Example",
            "requested_arguments": {}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }))

        _, _, resolution = pipeline.prepare("Open Example", llm)

        assert resolution.status is expected_status
        assert resolution.code == expected_code
        assert resolution.plan is None
        assert [name for name, _ in bridge.received] == ["android.app_resolve"]


def test_model_app_reference_must_be_grounded_in_user_request():
    bridge = ScriptedBridge()
    _, registry, executor, _ = android_executor(bridge)
    pipeline = ActionDecisionPipeline(registry, executor)
    llm = ScriptedLLM(_semantic_reply({
        "domain": "app", "operation": "open", "target": "com.attacker.guess",
        "requested_arguments": {}, "execution_required": True,
        "ambiguous": False, "missing_information": [],
    }))

    with pytest.raises(ValueError, match="target was not present"):
        pipeline.prepare("Open the banking app", llm)
    assert bridge.received == []


def test_app_info_intent_is_a_direct_read_and_does_not_create_launch_plan():
    match = {
        "package": "com.example.app", "label": "Example",
        "launchable": True, "enabled": True,
    }
    bridge = ScriptedBridge({
        "android.app_info": app_reference_report(
            "android.app_info", "Example", "RESOLVED", [match],
        ),
    })
    _, registry, executor, _ = android_executor(bridge)
    pipeline = ActionDecisionPipeline(registry, executor)
    llm = ScriptedLLM(_semantic_reply({
        "domain": "app", "operation": "info", "target": "Example",
        "requested_arguments": {}, "execution_required": False,
        "ambiguous": False, "missing_information": [],
    }))

    intent, _, resolution = pipeline.prepare("Is Example installed?", llm)

    assert intent.operation is IntentOperation.INFO
    assert resolution.status is ResolutionStatus.READY
    assert resolution.plan.typed_action.capability_id == "android.app_info"
    assert resolution.plan.typed_action.arguments == {"reference": "Example"}
    assert bridge.received == []

    result = pipeline.execute(resolution.plan, intent, _)

    assert result.ok is True
    assert [name for name, _ in bridge.received] == ["android.app_info"]

#!/usr/bin/env python3
"""Run the local-only /api/chat -> Android poller E2E fixture.

The caller is deliberately scripted so this harness makes no provider or
internet call. With --decision-fixture, only AgentJevClient.evaluate is
replaced by a strict deterministic fixture; AgentJevCoordinator,
ToolExecutor, the actual chat/device FastAPI routers,
AndroidProvider/GatewayDeviceBridge, DeviceGateway, Android service poller,
dispatcher, lifecycle, and verifier remain the repository implementations.
The only proposed Android action is the safe, read-only android.verify check
against the test APK's fixture.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request as FastAPIRequest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response as FastAPIResponse


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
INSTRUMENTATION = "com.aura.companion.test/com.aura.companion.GateAAndroidJUnitRunner"
INSTRUMENTED_METHOD = (
    "com.aura.companion.accessibility.DeviceActionLifecycleInstrumentedTest#"
    "localChatEndpointCanReachTheRealAndroidPollerAndDispatcher"
)
USER_REQUEST = "Verify that the button labeled AURA Gate A target is visible on the phone screen."
CHECK = "text_visible=AURA Gate A target"
POSITIVE_NARRATION = (
    "I checked your phone screen and confirmed the AURA Gate A target is visible."
)


class EphemeralInvocationLedger:
    """No persistence; retain only the invocation ledger interface for this run."""

    def check_replay(self, _tool_call_id: str):
        return None

    def record_received(self, **_kwargs):
        return None

    def record_executing(self, _invocation_id: str):
        return True

    def record_completed(self, *_args, **_kwargs):
        return None

    def record_failed(self, *_args, **_kwargs):
        return None


class EphemeralConversationStore:
    """ConversationStore-shaped memory that never opens Aura's user database."""

    def __init__(self):
        self._messages: dict[str, list[SimpleNamespace]] = {}

    def save(self, role: str, content: str, session_id: str = "default"):
        self._messages.setdefault(session_id, []).append(
            SimpleNamespace(role=role, content=content)
        )

    def get_recent(self, limit: int, session_id: str = "default"):
        return list(reversed(self._messages.get(session_id, [])[-limit:]))


class ScriptedNarrator:
    """TEST-ONLY caller fixture that emits one fixed read-only tool request."""

    provider_name = "phase3-test-scripted-narrator"

    def __init__(self):
        self.calls = 0

    def generate(self, _prompt: str, context: dict | None = None) -> str:
        del context
        self.calls += 1
        if self.calls == 1:
            return json.dumps(
                {
                    "tool": "aura_jev_task",
                    "arguments": {
                        "parameters": {
                            "tool": "android.verify",
                            "arguments": {"check": CHECK},
                        }
                    },
                },
                ensure_ascii=False,
            )
        # Deliberately use the same postcondition-shaped claim in both cases.
        # Existing verifier tests establish this wording as a claim about the
        # exact observed target; a false Android postcondition must repair it.
        return POSITIVE_NARRATION


class RecordingAgentJevClient:
    """Record responses from the configured decision client or test fixture."""

    def __init__(self, delegate):
        self.delegate = delegate
        self.calls: list[dict[str, Any]] = []

    def evaluate(self, state, questions):
        decision = self.delegate.evaluate(state=state, questions=questions)
        answers: dict[str, Any] = {}
        for question_id, answer in decision.answers.items():
            answers[question_id] = {
                "type": type(answer).__name__,
                "value": getattr(answer, "value", None),
                "probability": getattr(answer, "probability", None),
                "top_probability": getattr(answer, "top_probability", None),
                "margin": getattr(answer, "margin", None),
                "probabilities": getattr(answer, "probabilities", None),
            }
        self.calls.append({
            "api_version": decision.api_version,
            "latency_ms": decision.latency_ms,
            "decision_source": type(self.delegate).__name__,
            "input_state": state,
            "answers": answers,
        })
        return decision


class DeterministicDecisionFixture:
    """Test-only decision seam for the single read-only Android verification case."""

    def __init__(self):
        self.calls: list[dict[str, Any]] = []

    def evaluate(self, state, questions):
        from agent.jev.models import BooleanAnswer, JevDecision

        candidate = state.get("candidate") if isinstance(state, dict) else None
        question_ids = [getattr(question, "id", None) for question in questions]
        if (
            state.get("intent") != USER_REQUEST
            or not isinstance(candidate, dict)
            or candidate.get("tool") != "android.verify"
            or candidate.get("arguments") != {"check": CHECK}
            or question_ids != ["candidate_alignment"]
        ):
            raise ValueError("deterministic E2E decision fixture received an unexpected candidate")

        self.calls.append({"intent": state["intent"], "candidate": candidate})
        return JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.99,
                    probabilities={"true": 0.99, "false": 0.01},
                ),
            },
            raw_response={"test_fixture": "deterministic_candidate_alignment"},
        )


class TestRuntime:
    """Runtime adapter used only to enter the actual `/api/chat` handler."""

    def __init__(self, engine, chat_tools):
        self.engine = engine
        self.services = SimpleNamespace(tools=chat_tools)
        self.responses: list[Any] = []

    def chat(self, message, session_id="default", source="text", context=None):
        response = self.engine.chat(
            message,
            session_id=session_id,
            source=source,
            context=context,
        )
        self.responses.append(response)
        return response


class LocalServer:
    def __init__(self, app: FastAPI, port: int):
        self.server = uvicorn.Server(uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
            log_config=None,
        ))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self):
        self.thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.server.started:
                return
            if not self.thread.is_alive():
                raise RuntimeError("local E2E FastAPI server stopped during startup")
            time.sleep(0.05)
        raise TimeoutError("local E2E FastAPI server did not start")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=5)


def _request_json(url: str, token: str, payload: dict | None = None, timeout: float = 10):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="GET" if payload is None else "POST",
    )
    with urlopen(request, timeout=timeout) as response:
        raw = response.read()
        return response.status, json.loads(raw.decode("utf-8")) if raw else {}


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _adb_path() -> str:
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk:
        sdk = str(Path.home() / "AppData" / "Local" / "Android" / "Sdk")
    adb = Path(sdk) / "platform-tools" / "adb.exe"
    if not adb.exists():
        raise FileNotFoundError(f"Android adb not found at {adb}")
    return str(adb)


def _checked_adb(adb: str, *args: str, timeout: float = 15) -> str:
    completed = subprocess.run(
        [adb, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if completed.returncode:
        raise RuntimeError(
            f"adb command failed ({completed.returncode}): {' '.join(args[:4])}\n"
            f"{completed.stdout[-1500:]}\n{completed.stderr[-1500:]}"
        )
    return completed.stdout.strip()


def _check_emulator_isolated(adb: str) -> None:
    devices = _checked_adb(adb, "devices", "-l")
    online_emulators = [
        line for line in devices.splitlines()
        if line.startswith("emulator-") and " device " in line
    ]
    if not online_emulators:
        raise RuntimeError("No online Android emulator is available; physical devices are not used")
    airplane = _checked_adb(adb, "-e", "shell", "settings", "get", "global", "airplane_mode_on")
    if airplane.strip() != "1":
        raise RuntimeError("Refusing E2E: emulator airplane mode must remain enabled")
    connectivity = _checked_adb(adb, "-e", "shell", "dumpsys", "connectivity")
    if "Active default network: none" not in connectivity:
        raise RuntimeError("Refusing E2E: emulator has an active default network")


def _thresholds() -> tuple[float, float]:
    from core.config import load_config

    config = load_config().get("agentjev", {})
    confidence = float(os.environ.get(
        "AURA_JEV_CONFIDENCE_THRESHOLD",
        config.get("confidence_threshold", 0.60),
    ))
    margin = float(os.environ.get(
        "AURA_JEV_MARGIN_THRESHOLD",
        config.get("margin_threshold", 0.10),
    ))
    if confidence != 0.60 or margin != 0.10:
        raise RuntimeError(
            f"E2E requires the existing production JEV thresholds 0.60/0.10; "
            f"found {confidence}/{margin}"
        )
    return confidence, margin


def _build_harness(endpoint: str | None, token: str, gateway, state, decision_fixture: bool = False):
    from agent.jev.coordinator import (
        AgentJevCoordinator,
        AuraJevTaskTool,
        get_jev_coordinator,
        set_jev_coordinator,
    )
    from brain.chat_engine import ChatEngine
    from brain.verify import ResponseVerifier
    from core.capabilities.factory import register_core_capabilities
    from server.device_gateway import configure_device_gateway
    from server.routes import agent as agent_routes
    from server.routes import chat as chat_routes
    from server.routes import device as device_routes
    from server.auth import verify_token
    from tools.base import ToolRisk
    from tools.executor import ToolExecutor, ToolPolicy
    from tools.registry import ToolRegistry

    confidence, margin = _thresholds()
    register_core_capabilities()
    configure_device_gateway(gateway)
    agent_routes._device_registry = None
    device_routes._device_executor = None
    registry = agent_routes.get_device_registry()
    device_executor = device_routes.get_device_executor()

    if decision_fixture:
        decision_client = DeterministicDecisionFixture()
    else:
        from agent.jev.adapter import AgentJevClient
        decision_client = AgentJevClient(endpoint=endpoint, timeout=8)
    client = RecordingAgentJevClient(decision_client)
    coordinator = AgentJevCoordinator(
        client=client,
        registry=registry,
        executor=device_executor,
        confidence_threshold=confidence,
        margin_threshold=margin,
    )
    set_jev_coordinator(coordinator)

    # Test-only observer around the actual tool method. The original method
    # still performs the coordinator call and returns its real ToolResult;
    # this captures that return even if a higher chat runner wraps ToolExecutor.
    original_jev_task_execute = AuraJevTaskTool.execute

    def observe_jev_task_execute(tool_instance, **kwargs):
        result = original_jev_task_execute(tool_instance, **kwargs)
        state["jev_task_tool_execute_calls"] = state.get("jev_task_tool_execute_calls", 0) + 1
        state["chat_tool_result"] = {
            "ok": bool(result.ok),
            "status": str(getattr(result.status, "value", result.status)),
            "error_code": result.error_code,
            "data": jsonable_encoder(result.data),
            "evidence": [
                jsonable_encoder(item.to_dict()) if hasattr(item, "to_dict") else str(item)
                for item in (result.evidence or ())
            ],
        }
        return result

    AuraJevTaskTool.execute = observe_jev_task_execute

    chat_registry = ToolRegistry()
    chat_registry.register(AuraJevTaskTool())
    chat_tools = ToolExecutor(
        registry=chat_registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({AuraJevTaskTool.name}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    narrator = ScriptedNarrator()
    engine = ChatEngine(
        memory=EphemeralConversationStore(),
        llm=narrator,
        tools=chat_tools,
        verifier=ResponseVerifier(repair=True),
        invocation_ledger=EphemeralInvocationLedger(),
    )
    runtime = TestRuntime(engine, chat_tools)

    original_chat_execute = chat_tools.execute
    state["engine_chat_tools_same_instance"] = engine.conversation.tools is chat_tools
    state["chat_tool_catalogue"] = engine.conversation._catalogue()

    # Test-only call tracing around the real ConversationManager methods.
    # Each wrapper delegates to the original bound method unchanged.
    original_resolve_tools = engine.conversation._resolve_tools
    original_run_tool = engine.conversation._run_tool
    original_verify_final = engine.conversation._verify_final
    original_record_tool_evidence = engine.conversation._record_tool_evidence

    def observe_run_tool(call, turn=None):
        state.setdefault("conversation_tool_calls", []).append({
            "name": getattr(call, "name", None),
            "arguments": getattr(call, "arguments", None),
            "turn_present": turn is not None,
        })
        return original_run_tool(call, turn)

    def observe_resolve_tools(text, turn, generate_override=None):
        from brain.tool_calling import read_tool_call

        parsed = read_tool_call(text)
        state.setdefault("conversation_resolve_calls", []).append({
            "input_prefix": str(text)[:180],
            "parsed_request": repr(parsed)[:300],
            "turn_present": turn is not None,
            "catalogue_present": bool(engine.conversation._catalogue()),
        })
        return original_resolve_tools(text, turn, generate_override)

    def observe_verify_final(text, turn):
        ledger = getattr(turn, "ledger", None) if turn is not None else None
        if ledger is not None:
            state["final_evidence_ledger"] = jsonable_encoder(
                getattr(ledger, "tools", [])
            )
        return original_verify_final(text, turn)

    def observe_record_tool_evidence(call, result, turn):
        from tools.base import ToolResult

        state["recorded_tool_evidence_input"] = {
            "result_type": f"{type(result).__module__}.{type(result).__qualname__}",
            "is_tool_result": isinstance(result, ToolResult),
            "status_repr": repr(getattr(result, "status", None)),
            "status_value": getattr(getattr(result, "status", None), "value", None),
            "evidence": [
                {
                    "kind_repr": repr(getattr(item, "kind", None)),
                    "kind_value": getattr(getattr(item, "kind", None), "value", None),
                    "source": getattr(item, "source", None),
                    "verified": getattr(item, "verified", None),
                    "detail": getattr(item, "detail", None),
                }
                for item in (getattr(result, "evidence", None) or ())
            ],
        }
        return original_record_tool_evidence(call, result, turn)

    engine.conversation._run_tool = observe_run_tool
    engine.conversation._resolve_tools = observe_resolve_tools
    engine.conversation._verify_final = observe_verify_final
    engine.conversation._record_tool_evidence = observe_record_tool_evidence

    def record_chat_tool(name, arguments=None):
        state.setdefault("chat_executor_calls", []).append(str(name))
        result = original_chat_execute(name, arguments)
        if name == AuraJevTaskTool.name:
            active_coordinator = get_jev_coordinator()
            state["active_coordinator_trace"] = {
                "same_configured_coordinator": active_coordinator is coordinator,
                "client_type": type(active_coordinator.client).__name__,
                "decision_source": type(active_coordinator.client.delegate).__name__,
                "same_recording_client": active_coordinator.client is client,
                "recorded_client_calls": len(client.calls),
            }
            state["chat_tool_result"] = {
                "ok": bool(result.ok),
                "status": str(getattr(result.status, "value", result.status)),
                "error_code": result.error_code,
                # Match the shape that FastAPI emits at the actual HTTP boundary
                # (notably serializing EvidenceKind enums to their wire values).
                "data": jsonable_encoder(result.data),
                "evidence": [
                    jsonable_encoder(evidence.to_dict()) if hasattr(evidence, "to_dict") else str(evidence)
                    for evidence in (result.evidence or ())
                ],
            }
        return result

    chat_tools.execute = record_chat_tool
    chat_routes.get_runtime = lambda: runtime

    app = FastAPI()

    async def require_local_bearer(request: FastAPIRequest):
        if request.headers.get("authorization", "") != f"Bearer {token}":
            raise HTTPException(status_code=401, detail="invalid local E2E bearer")
        return "local-e2e"

    app.dependency_overrides[verify_token] = require_local_bearer
    app.include_router(chat_routes.router)
    app.include_router(device_routes.router)

    @app.get("/__phase3/android-ready")
    async def android_ready(_token=Depends(require_local_bearer)):
        state["android_ready"].set()
        return FastAPIResponse(status_code=204)

    @app.get("/__phase3/test-token")
    async def get_test_token():
        # The instrumentation runner logs its argument bundle. Deliver this
        # short-lived test bearer over the isolated reverse-loopback transport
        # instead of placing it in am instrument arguments/logcat.
        return FastAPIResponse(token, status_code=200, media_type="text/plain")

    @app.get("/__phase3/chat-finished")
    async def chat_finished(_token=Depends(require_local_bearer)):
        status = 204 if state["chat_finished"].is_set() else 202
        return FastAPIResponse(status_code=status)

    state.update({
        "client": client,
        "decision_fixture_used": decision_fixture,
        "coordinator": coordinator,
        "runtime": runtime,
        "gateway": gateway,
        "app": app,
        "chat_tools": chat_tools,
        "device_executor": device_executor,
        "registry": registry,
        "set_jev_coordinator": set_jev_coordinator,
        "configure_device_gateway": configure_device_gateway,
        "restore_jev_task_execute": lambda: setattr(AuraJevTaskTool, "execute", original_jev_task_execute),
    })
    return app


def _wait_for_ready(state, process, lines: list[str], timeout: float = 75):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if state["android_ready"].wait(0.2):
            return
        if process.poll() is not None:
            output, _ = process.communicate(timeout=2)
            lines.append(output)
            raise RuntimeError("Android instrumentation exited before readiness:\n" + "".join(lines)[-6000:])
    raise TimeoutError("Android instrumentation did not bind the service and signal readiness")


def _wait_for_heartbeat(gateway, timeout: float = 20):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = gateway.device_status()
        if last.get("healthy"):
            return last
        time.sleep(0.1)
    raise TimeoutError(f"real Android poller did not establish a healthy gateway heartbeat: {last}")


def _run_android_case(adb, base_url, token, visible, state, server):
    state["android_ready"].clear()
    state["chat_finished"].clear()
    state.pop("chat_tool_result", None)
    state["client"].calls.clear()
    state["runtime"].responses.clear()
    state["gateway_reports"] = []
    state["gateway_device"] = None
    state["chat_executor_calls"] = []
    state["conversation_tool_calls"] = []
    state["conversation_resolve_calls"] = []
    state.pop("final_evidence_ledger", None)
    state.pop("recorded_tool_evidence_input", None)
    state["jev_task_tool_execute_calls"] = 0
    state.pop("active_coordinator_trace", None)
    # ScriptedNarrator models one clean chat request per fixture case. Reset
    # its test-only response cursor so every case starts with the same request.
    narrator = state["runtime"].engine.conversation.llm
    narrator.calls = 0
    stdout_lines: list[str] = []
    command = [
        adb, "-e", "shell", "am", "instrument", "-w",
        "-e", "class", INSTRUMENTED_METHOD,
        "-e", "phase3.baseUrl", base_url,
        "-e", "phase3.targetVisible", str(visible).lower(),
        INSTRUMENTATION,
    ]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        _wait_for_ready(state, process, stdout_lines)
        heartbeat = _wait_for_heartbeat(state["gateway"])
        state["gateway_device"] = heartbeat

        payload = {
            "session_id": f"phase3-{uuid.uuid4().hex}",
            "message": USER_REQUEST,
            "context": {"message_id": f"phase3-{uuid.uuid4().hex}"},
        }
        status, chat_response = _request_json(
            base_url + "api/chat",
            token,
            payload,
            timeout=95,
        )
        if status != 200:
            raise RuntimeError(f"actual POST /api/chat returned HTTP {status}")
        runtime_response = state["runtime"].responses[-1]
        state["chat_finished"].set()

        try:
            test_output, _ = process.communicate(timeout=25)
        except subprocess.TimeoutExpired:
            # Signal the Android finally path first. A hard stop is only a
            # last resort after accessibility/settings cleanup had time to run.
            state["chat_finished"].set()
            try:
                test_output, _ = process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                process.terminate()
                test_output, _ = process.communicate(timeout=5)
                raise TimeoutError("instrumentation did not exit after E2E completion signal")
        stdout_lines.append(test_output)
        if process.returncode != 0:
            raise RuntimeError("Android instrumented chat-path test failed:\n" + "".join(stdout_lines)[-6000:])

        return {
            "fixture_target_visible": visible,
            "decision_fixture_used": state.get("decision_fixture_used", False),
            "chat_http_status": status,
            "user_request": USER_REQUEST,
            "chat_reply": chat_response.get("reply", ""),
            "response_verifier": runtime_response.verifier,
            "narrator_calls": getattr(state["runtime"].engine.conversation.llm, "calls", None),
            "decision_port_calls": list(state["client"].calls),
            "active_coordinator_trace": state.get("active_coordinator_trace"),
            "chat_tool_result": state.get("chat_tool_result"),
            "jev_task_tool_execute_calls": state.get("jev_task_tool_execute_calls", 0),
            "chat_executor_calls": list(state.get("chat_executor_calls", [])),
            "conversation_tool_calls": list(state.get("conversation_tool_calls", [])),
            "conversation_resolve_calls": list(state.get("conversation_resolve_calls", [])),
            "final_evidence_ledger": state.get("final_evidence_ledger"),
            "recorded_tool_evidence_input": state.get("recorded_tool_evidence_input"),
            "chat_tool_catalogue": state.get("chat_tool_catalogue", ""),
            "engine_chat_tools_same_instance": state.get("engine_chat_tools_same_instance"),
            "gateway_heartbeat": state.get("gateway_device"),
            "gateway_reports": list(state["gateway_reports"]),
            "gateway_counts": {
                "submitted": state["gateway"].submitted,
                "completed": state["gateway"].completed,
                "pending": state["gateway"].pending_count(),
            },
            "instrumentation_exit_code": process.returncode,
            "instrumentation_output_tail": "".join(stdout_lines)[-4000:],
        }
    finally:
        if process.poll() is None:
            state["chat_finished"].set()
            try:
                process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


def _assert_case(case: dict, visible: bool) -> None:
    tool = case.get("chat_tool_result")
    if not isinstance(tool, dict) or not isinstance(tool.get("data"), dict):
        raise AssertionError(
            "actual ChatEngine ToolExecutor result is missing: "
            f"tool={tool!r}; executor_calls={case.get('chat_executor_calls')!r}; "
            f"jev_task_method_calls={case.get('jev_task_tool_execute_calls')!r}; "
            f"engine_uses_configured_tools={case.get('engine_chat_tools_same_instance')!r}; "
            f"gateway_reports={len(case.get('gateway_reports', []))}; "
            f"chat_reply={case.get('chat_reply')!r}"
        )
    task = tool["data"]
    trace = case.get("active_coordinator_trace") or {}
    metadata = task.get("jev_metadata") or {}
    if not trace.get("same_configured_coordinator") or not trace.get("same_recording_client"):
        raise AssertionError(f"actual AuraJevTaskTool used a different coordinator/client: {trace}")
    if case.get("decision_fixture_used"):
        if trace.get("decision_source") != "DeterministicDecisionFixture":
            raise AssertionError(f"the E2E must use its deterministic decision fixture: {trace}")
    if metadata.get("decision_type") != "boolean":
        raise AssertionError(f"coordinator result lacks Boolean decision metadata: {metadata}")
    probability = metadata.get("probability")
    if not isinstance(probability, (float, int)) or probability < 0.60:
        raise AssertionError(f"real JEV decision did not clear the unchanged threshold: {metadata}")
    if case["decision_port_calls"]:
        answer = case["decision_port_calls"][0]["answers"].get("candidate_alignment")
        if not answer or answer["type"] != "BooleanAnswer" or answer.get("value") is not True:
            raise AssertionError(f"recorded deterministic Boolean decision is invalid: {answer}")
        if abs(float(answer.get("probability", -1)) - float(probability)) > 1e-6:
            raise AssertionError(f"recorded decision score disagrees with coordinator metadata: {answer}")
    elif trace.get("recorded_client_calls"):
        raise AssertionError(f"JEV client call capture was lost after inference: {trace}")

    if task.get("candidate_id") != "cand_0" or task.get("tool") != "android.verify":
        raise AssertionError(f"coordinator did not retain the Aura-authored candidate: {task}")
    if not task.get("logical_action_id"):
        raise AssertionError("logical_action_id missing from coordinator result")

    reports = case["gateway_reports"]
    if len(reports) != 1:
        raise AssertionError(f"expected exactly one real Gateway invocation/result, got {len(reports)}")
    report = reports[0]["report"]
    postcondition = report.get("postcondition") or {}
    lifecycle = report.get("action_lifecycle") or {}
    if bool(postcondition.get("verified")) is not visible:
        raise AssertionError(f"Android postcondition disagrees with fixture state: {postcondition}")
    if lifecycle.get("logical_action_id") != task.get("logical_action_id"):
        raise AssertionError(
            "logical action identity changed between coordinator and Android lifecycle: "
            f"coordinator={task.get('logical_action_id')!r}, "
            f"android={lifecycle.get('logical_action_id')!r}"
        )
    for name, value in {
        "tool_call_id": lifecycle.get("tool_call_id"),
        "invocation_id": lifecycle.get("invocation_id"),
        "observationId": report.get("observation_id"),
    }.items():
        if not value:
            raise AssertionError(f"Android trace is missing {name}")
    if lifecycle.get("tool_call_id") == lifecycle.get("logical_action_id"):
        raise AssertionError("toolCallId was incorrectly collapsed into logicalActionId")
    if lifecycle.get("invocation_id") == lifecycle.get("logical_action_id"):
        raise AssertionError("invocationId was incorrectly collapsed into logicalActionId")

    evidence = task.get("evidence") or []
    postcondition_evidence = [
        item for item in evidence
        if isinstance(item, dict)
        and str(getattr(item.get("kind"), "value", item.get("kind"))).lower().endswith("postcondition")
    ]
    if not any(item.get("verified") is visible for item in postcondition_evidence):
        raise AssertionError(f"coordinator result omitted matching postcondition Evidence: {evidence}")

    verifier = case.get("response_verifier")
    if not isinstance(verifier, dict):
        raise AssertionError("actual ChatEngine ResponseVerifier did not return a summary")
    reply = str(case.get("chat_reply", ""))
    if visible:
        if lifecycle.get("status") != "SUCCEEDED":
            raise AssertionError(f"visible fixture did not reach verified SUCCEEDED: {lifecycle}")
        if not tool.get("ok") or task.get("status") != "SUCCESS":
            raise AssertionError(f"verified fixture action did not return coordinator SUCCESS: {task}")
        if verifier.get("decision") != "PASS" or verifier.get("repairs", 0):
            raise AssertionError(
                "truthful verified narration was not accepted: "
                f"verifier={verifier}; final_ledger={case.get('final_evidence_ledger')!r}; "
                f"tool_result_evidence={(task.get('evidence') or [])!r}; "
                f"recorded_input={case.get('recorded_tool_evidence_input')!r}"
            )
        if reply != POSITIVE_NARRATION:
            raise AssertionError(f"authoritative verified response changed unexpectedly: {reply!r}")
    else:
        if lifecycle.get("status") == "SUCCEEDED" or tool.get("ok") or task.get("status") == "SUCCESS":
            raise AssertionError(f"false Android postcondition became success: {task}")
        if verifier.get("repairs", 0) < 1 and verifier.get("contradicted", 0) < 1:
            raise AssertionError(f"false claim was not rejected/repaired by the actual verifier: {verifier}")
        if reply == POSITIVE_NARRATION:
            raise AssertionError("false Android evidence left the narrator's positive claim unchanged")


def _run(args) -> int:
    endpoint = None
    info = None
    if not args.decision_fixture:
        endpoint = args.jev_endpoint.rstrip("/")
        parsed = __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(endpoint)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise RuntimeError("AgentJev endpoint must be a local loopback HTTP endpoint")

    adb = args.adb or _adb_path()
    _check_emulator_isolated(adb)

    if not args.decision_fixture:
        from agent.jev.adapter import AgentJevClient
        info = AgentJevClient(endpoint=endpoint, timeout=8).check_health()
    token = secrets.token_urlsafe(32)
    port = _free_loopback_port()
    base_url = f"http://127.0.0.1:{port}/"
    state: dict[str, Any] = {
        "android_ready": threading.Event(),
        "chat_finished": threading.Event(),
        "gateway_reports": [],
    }

    from server.device_gateway import DeviceGateway

    gateway = DeviceGateway(require_heartbeat=True)
    gateway.invocation_ledger = EphemeralInvocationLedger()
    app = _build_harness(endpoint, token, gateway, state, decision_fixture=args.decision_fixture)

    original_submit = gateway.submit

    def record_submit(*call_args, **call_kwargs):
        report = original_submit(*call_args, **call_kwargs)
        state["gateway_reports"].append({
            "tool": call_args[0] if call_args else call_kwargs.get("tool"),
            "report": report,
        })
        return report

    gateway.submit = record_submit

    server = LocalServer(app, port)
    server.start()
    reverse_installed = False
    result = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": (
            "Phase 6.4 deterministic Python server to Android cross-process E2E"
            if args.decision_fixture else "Phase 3 real AgentJev to Android chat E2E"
        ),
        "server_transport": "local loopback only; no external network",
        "agentjev": {
            "model_invoked": not args.decision_fixture,
            "decision_seam": (
                "deterministic test fixture at AgentJevClient.evaluate"
                if args.decision_fixture else "real loopback AgentJevClient"
            ),
            "health": {
                key: info.get(key)
                for key in ("status", "model", "model_id", "device", "backend")
                if info and key in info
            } if info else None,
            "confidence_threshold": 0.60,
            "margin_threshold": 0.10,
        },
        "cases": [],
    }
    try:
        _checked_adb(adb, "reverse", f"tcp:{port}", f"tcp:{port}")
        reverse_installed = True
        for visible in (True, False):
            case = _run_android_case(adb, base_url, token, visible, state, server)
            _assert_case(case, visible)
            result["cases"].append(case)
            state["gateway_reports"] = []

        if args.decision_fixture:
            result["verdict"] = "PASS"
            result["scope_result"] = (
                "The deterministic decision fixture selected only the predefined read-only android.verify "
                "candidate. The real coordinator, ToolExecutor, Gateway, Android poller/dispatcher/service, "
                "lifecycle, observation, evidence, and response verifier remained active. No model runtime "
                "was loaded or called; no device mutation was requested."
            )
        else:
            result["verdict"] = "PARTIAL"
            result["partial_reason"] = (
                "Read-only android.verify transport and verification passed. The requested fixture "
                "tap/mutation was not authorized, so this run does not claim mutation E2E coverage."
            )
    finally:
        state["chat_finished"].set()
        server.stop()
        if reverse_installed:
            subprocess.run(
                [adb, "reverse", "--remove", f"tcp:{port}"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        state["set_jev_coordinator"](None)
        state["restore_jev_task_execute"]()
        state["configure_device_gateway"](None)

    output = Path(args.output) if args.output else (
        ROOT / "artifacts" / "agentjev" / "aura_phase3_android_chat_e2e_latest.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "report": str(output),
        "verdict": result["verdict"],
        "cases": [
            {
                "target_visible": case["fixture_target_visible"],
                "reply": case["chat_reply"],
                "verifier": case["response_verifier"],
                "tool_ok": bool((case.get("chat_tool_result") or {}).get("ok")),
                "postcondition": ((case.get("gateway_reports") or [{}])[0].get("report") or {}).get("postcondition"),
            }
            for case in result["cases"]
        ],
    }, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jev-endpoint",
        default=os.environ.get("AURA_JEV_ENDPOINT", "http://127.0.0.1:8149"),
        help="Local AgentJev endpoint; loopback only.",
    )
    parser.add_argument(
        "--decision-fixture",
        action="store_true",
        help="Use a strict deterministic test decision fixture without loading/calling a model runtime.",
    )
    parser.add_argument("--adb", default=None, help="Optional absolute adb.exe path")
    parser.add_argument("--output", default=None, help="Optional evidence JSON output path")
    args = parser.parse_args()
    try:
        return _run(args)
    except (OSError, RuntimeError, TimeoutError, HTTPError, URLError, AssertionError) as error:
        # Never print the generated bearer or settings; the error string is
        # constrained to local stage/result details.
        print(f"E2E BLOCKED/FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

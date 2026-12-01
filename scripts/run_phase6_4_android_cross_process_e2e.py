#!/usr/bin/env python3
"""Run a model-free Python-server → Android poller E2E on the API 35 AVD.

The deterministic input is a fixed structured request to the existing
``POST /api/device/invoke`` route. The real device ToolExecutor, Gateway,
HTTP poll/results transport, Android service/poller/dispatcher, lifecycle,
foreground observation, and postcondition verifier remain active. The only
device action is launching Aura itself, which is reversible and contains no
personal data.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request as FastAPIRequest
from fastapi.responses import Response


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INSTRUMENTATION = "com.aura.companion.test/com.aura.companion.GateAAndroidJUnitRunner"
INSTRUMENTED_METHOD = (
    "com.aura.companion.accessibility.DeviceActionLifecycleInstrumentedTest#"
    "localAndroidRequestUsesRealPollerAndAccessibilityObservation"
)
TARGET_PACKAGE = "com.aura.companion"
TOOL = "android.launch_app"
ARGUMENTS = {"package": TARGET_PACKAGE}
SEMANTIC_REQUEST = "Chỉ xem danh sách ứng dụng đã cài trên thiết bị."


class FixtureSemanticLLM:
    """Deterministic provider contract for the existing semantic boundary."""

    def __init__(self):
        self.calls = 0

    def generate(self, _prompt: str) -> str:
        self.calls += 1
        return json.dumps({
            "steps": [{
                "intent": {
                    "domain": "app",
                    "operation": "read",
                    "target": "installed_apps",
                    "requested_arguments": {},
                    "execution_required": True,
                    "ambiguous": False,
                    "missing_information": [],
                },
            }],
            "references": [],
            "clarification": None,
        })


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

    def start(self) -> None:
        self.thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.server.started:
                return
            if not self.thread.is_alive():
                raise RuntimeError("local Phase 6.4 server stopped during startup")
            time.sleep(0.05)
        raise TimeoutError("local Phase 6.4 server did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def _adb_path() -> str:
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk:
        sdk = str(Path.home() / "AppData" / "Local" / "Android" / "Sdk")
    adb = Path(sdk) / "platform-tools" / "adb.exe"
    if not adb.exists():
        raise FileNotFoundError(f"adb not found at {adb}")
    return str(adb)


def _adb(adb: str, *args: str, timeout: float = 20) -> str:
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
            f"adb command failed ({completed.returncode}): {' '.join(args[:5])}\n"
            f"{completed.stdout[-1200:]}\n{completed.stderr[-1200:]}"
        )
    return completed.stdout.strip()


def _wifi_enabled(adb: str) -> bool:
    status = _adb(adb, "-e", "shell", "cmd", "wifi", "status")
    first_line = status.splitlines()[0].strip().lower() if status else ""
    if first_line not in {"wifi is enabled", "wifi is disabled"}:
        raise RuntimeError(f"Could not determine emulator Wi-Fi state: {first_line!r}")
    return first_line.endswith("enabled")


def _wait_for_no_default_network(adb: str, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        last = _adb(adb, "-e", "shell", "dumpsys", "connectivity")
        if "Active default network: none" in last:
            return
        time.sleep(0.2)
    raise RuntimeError("emulator still has a default network after Wi-Fi isolation")


def _assert_isolated_emulator(adb: str) -> None:
    devices = _adb(adb, "devices", "-l")
    if not any(
        line.startswith("emulator-") and " device " in line
        for line in devices.splitlines()
    ):
        raise RuntimeError("an online emulator is required; physical devices are not used")
    airplane = _adb(adb, "-e", "shell", "settings", "get", "global", "airplane_mode_on")
    if airplane.strip() != "1":
        raise RuntimeError("refusing E2E: emulator airplane mode must remain enabled")
    connectivity = _adb(adb, "-e", "shell", "dumpsys", "connectivity")
    if "Active default network: none" not in connectivity:
        raise RuntimeError("refusing E2E: emulator has an active default network")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request_json(url: str, token: str, payload: dict | None = None, timeout: float = 10):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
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


def _build_app(
    token: str,
    gateway,
    state: dict[str, Any],
    *,
    semantic_llm: FixtureSemanticLLM | None = None,
    task_runtime=None,
) -> FastAPI:
    from core.capabilities.factory import register_core_capabilities
    from server.auth import verify_token
    from server.device_gateway import configure_device_gateway
    from server.routes import agent as agent_routes
    from server.routes import device as device_routes

    state["configure_device_gateway"] = configure_device_gateway
    if semantic_llm is not None:
        state["agent_routes"] = agent_routes
        state["agent_route_originals"] = {
            "agent_runtime": agent_routes._agent_runtime,
            "intent_runtime": agent_routes._intent_runtime,
            "intent_executor": agent_routes._intent_executor,
            "device_registry": agent_routes._device_registry,
            "task_runtime": agent_routes._task_runtime_instance,
            "resolve_llm": agent_routes._resolve_llm,
        }
        state["device_routes"] = device_routes
        state["device_executor_original"] = device_routes._device_executor

    register_core_capabilities()
    configure_device_gateway(gateway)
    agent_routes._device_registry = None
    device_routes._device_executor = None
    registry = agent_routes.get_device_registry()
    executor = device_routes.get_device_executor()
    if not registry.has(TOOL):
        raise RuntimeError(f"{TOOL} is not present in Aura's device registry")

    app = FastAPI()

    async def require_local_bearer(request: FastAPIRequest):
        if request.headers.get("authorization", "") != f"Bearer {token}":
            raise HTTPException(status_code=401, detail="invalid local Phase 6.4 bearer")
        return "local-phase6-test"

    app.dependency_overrides[verify_token] = require_local_bearer
    app.include_router(device_routes.router)

    @app.get("/__phase6/test-token")
    async def test_token():
        # The instrumentation argument bundle is logged by Android. Return
        # the ephemeral token only over adb-reverse loopback instead.
        return Response(token, status_code=200, media_type="text/plain")

    @app.get("/__phase6/android-ready")
    async def android_ready(_token=Depends(require_local_bearer)):
        state["android_ready"].set()
        return Response(status_code=204)

    @app.get("/__phase6/e2e-finished")
    async def e2e_finished(_token=Depends(require_local_bearer)):
        return Response(status_code=204 if state["e2e_finished"].is_set() else 202)

    state["registry"] = registry
    state["executor"] = executor

    if semantic_llm is not None:
        if task_runtime is None:
            raise ValueError("semantic E2E requires an isolated TaskRuntime")
        agent_routes.configure_agent_runtime(None)
        agent_routes._device_registry = registry
        agent_routes._resolve_llm = lambda: semantic_llm
        agent_routes.configure_task_runtime(task_runtime)
        intent_runtime = agent_routes.get_intent_runtime()
        if intent_runtime.executor.registry is not registry:
            raise RuntimeError("semantic route did not reuse Aura's device registry")
        if not registry.has("android.list_apps"):
            raise RuntimeError("android.list_apps is not present in Aura's device registry")
        app.include_router(agent_routes.router)
        state["agent_routes"] = agent_routes
        state["agent_runtime"] = intent_runtime
        state["semantic_llm"] = semantic_llm
        state["task_runtime"] = task_runtime

    return app


def _create_temporary_task_runtime():
    """Keep semantic E2E task persistence out of the user's Aura database."""
    from sqlalchemy import URL, create_engine
    from sqlalchemy.orm import sessionmaker

    from agent import task_runtime as task_runtime_module
    from agent.task_runtime import TaskRuntime
    from memory.sqlite import init_task_tables

    temporary_directory = tempfile.TemporaryDirectory(prefix="aura-phase7-task-")
    database_path = Path(temporary_directory.name) / "tasks.db"
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        connect_args={"check_same_thread": False},
    )
    init_task_tables(bind=engine)

    original_initializer = task_runtime_module.init_task_tables
    task_runtime_module.init_task_tables = lambda: init_task_tables(bind=engine)
    try:
        runtime = TaskRuntime(
            session_factory=sessionmaker(bind=engine, expire_on_commit=False),
        )
    except Exception:
        engine.dispose()
        temporary_directory.cleanup()
        raise
    finally:
        task_runtime_module.init_task_tables = original_initializer
    return temporary_directory, engine, runtime


def _restore_agent_routes(state: dict[str, Any]) -> None:
    originals = state.get("agent_route_originals")
    routes = state.get("agent_routes")
    if originals is None or routes is None:
        return
    routes._agent_runtime = originals["agent_runtime"]
    routes._intent_runtime = originals["intent_runtime"]
    routes._intent_executor = originals["intent_executor"]
    routes._device_registry = originals["device_registry"]
    routes._task_runtime_instance = originals["task_runtime"]
    routes._resolve_llm = originals["resolve_llm"]
    device_routes = state.get("device_routes")
    if device_routes is not None:
        device_routes._device_executor = state.get("device_executor_original")


def _create_temporary_durable_ledger():
    """Use Aura's real ledger class in a per-run SQLite database."""
    from sqlalchemy import URL, create_engine
    from sqlalchemy.orm import sessionmaker

    from core.sync import invocation_ledger
    from memory.models import Base, ToolInvocationRecord

    temporary_directory = tempfile.TemporaryDirectory(prefix="aura-phase64-ledger-")
    database_path = Path(temporary_directory.name) / "invocations.db"
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(
        engine,
        tables=[ToolInvocationRecord.__table__],
    )

    # DurableInvocationLedger currently initializes its default Aura database
    # in __init__. Its production methods below still use the real class and
    # schema; redirect only that initializer because this harness must not
    # create or write the user's normal application database.
    initialize_default_store = invocation_ledger.init_tool_invocation_tables
    invocation_ledger.init_tool_invocation_tables = lambda: None
    try:
        ledger = invocation_ledger.DurableInvocationLedger(
            session_factory=sessionmaker(bind=engine, expire_on_commit=False),
        )
    except Exception:
        engine.dispose()
        temporary_directory.cleanup()
        raise
    finally:
        invocation_ledger.init_tool_invocation_tables = initialize_default_store
    return temporary_directory, engine, ledger


def _wait_for_android_ready(state, process, output: list[str], timeout: float = 75) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if state["android_ready"].wait(0.2):
            return
        if process.poll() is not None:
            stdout, _ = process.communicate(timeout=2)
            output.append(stdout)
            raise RuntimeError("Android instrumentation exited before readiness:\n" + "".join(output)[-5000:])
    raise TimeoutError("Android service did not bind and signal local readiness")


def _wait_for_heartbeat(gateway, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = gateway.device_status()
        if last.get("healthy"):
            return last
        time.sleep(0.1)
    raise TimeoutError(f"Android poller heartbeat did not become healthy: {last}")


def _structured_action_context(run_id: str, logical_action_id: str, tool_call_id: str):
    # Reuse the existing candidate-set canonicalizer that the coordinator
    # uses to author the exact wire contract. No AgentJev client is created
    # or called; this is a fixed structured caller request for this E2E.
    from agent.jev.coordinator import _device_candidate_set, _sha256_json
    from agent.jev.models import ActionCandidate

    candidate_id = f"cand_phase64_{uuid.uuid4().hex}"
    candidate = ActionCandidate(
        candidate_id=candidate_id,
        tool=TOOL,
        arguments=ARGUMENTS,
        description="Launch Aura itself for the Phase 6.4 transport verification.",
    )
    candidate_set_hash, candidate_wire = _device_candidate_set([candidate])
    return candidate_id, {
        "logical_run_id": run_id,
        "logical_action_id": logical_action_id,
        "recovery_step_id": None,
        "kind": "ACTION",
        "candidate_set_hash": candidate_set_hash,
        "candidate_id": candidate_id,
        "expected_state_version": 0,
        "canonical_args_sha256": _sha256_json(ARGUMENTS),
        "candidates": candidate_wire,
        "counts_as_observation": False,
    }


def _assert_report(body: dict, ids: dict[str, str]) -> dict:
    if not body.get("ok"):
        raise AssertionError(f"existing device invoke route returned failure: {body}")
    if body.get("tool") != TOOL or body.get("tool_call_id") != ids["tool_call_id"]:
        raise AssertionError(f"request correlation changed at the Python HTTP boundary: {body}")

    lifecycle = body.get("action_lifecycle") or {}
    observation = body.get("observation") or {}
    postcondition = body.get("postcondition") or {}
    if lifecycle.get("logical_action_id") != ids["logical_action_id"]:
        raise AssertionError(f"logical action ID did not survive Python→Android: {lifecycle}")
    if lifecycle.get("logical_run_id") != ids["run_id"]:
        raise AssertionError(f"logical run ID changed across the bridge: {lifecycle}")
    if lifecycle.get("tool_call_id") != ids["tool_call_id"]:
        raise AssertionError(f"toolCallId changed across the bridge: {lifecycle}")
    invocation_id = lifecycle.get("invocation_id")
    if not invocation_id or invocation_id == ids["logical_action_id"]:
        raise AssertionError(f"Android did not preserve a distinct invocationId: {lifecycle}")
    if lifecycle.get("status") != "SUCCEEDED" or lifecycle.get("verification_status") != "VERIFIED":
        raise AssertionError(f"Android lifecycle/verifier did not establish success: {lifecycle}")
    if lifecycle.get("recovery_step_id") is not None:
        raise AssertionError(f"initial launch unexpectedly carried recovery identity: {lifecycle}")
    if postcondition.get("verified") is not True or postcondition.get("package") != TARGET_PACKAGE:
        raise AssertionError(f"fresh Android foreground postcondition is not verified: {postcondition}")
    observation_id = body.get("observation_id")
    if not observation_id or observation.get("observation_id") != observation_id:
        raise AssertionError(f"observation identity was lost at the result boundary: {body}")
    if observation.get("kind") != "post_action" or observation.get("source") != "android_device":
        raise AssertionError(f"result did not carry the real Android observation: {observation}")
    if (observation.get("data") or {}).get("package") != TARGET_PACKAGE:
        raise AssertionError(f"observation does not identify the launched package: {observation}")
    if lifecycle.get("invocation_id") != invocation_id:
        raise AssertionError("Android lifecycle invocation identity is inconsistent")
    if invocation_id == ids["tool_call_id"]:
        raise AssertionError("transport invocationId was collapsed into toolCallId")
    result = body.get("result") or {}
    if result.get("package") != TARGET_PACKAGE or result.get("action") != "launch_app":
        raise AssertionError(f"Android dispatcher result did not report its real launch: {result}")
    return {
        "logical_run_id": lifecycle.get("logical_run_id"),
        "logical_action_id": lifecycle.get("logical_action_id"),
        "candidate_id": lifecycle.get("candidate_id"),
        "tool_call_id": lifecycle.get("tool_call_id"),
        "invocation_id": invocation_id,
        "recovery_step_id": lifecycle.get("recovery_step_id"),
        "observation_id": observation_id,
        "lifecycle_status": lifecycle.get("status"),
        "verification_status": lifecycle.get("verification_status"),
        "postcondition": postcondition,
        "observation": observation,
        "result": result,
    }


def run() -> dict:
    adb = _adb_path()
    wifi_was_enabled = _wifi_enabled(adb)
    if _adb(adb, "-e", "shell", "settings", "get", "global", "airplane_mode_on") != "1":
        raise RuntimeError("refusing cross-process test unless airplane mode remains enabled")
    if wifi_was_enabled:
        _adb(adb, "-e", "shell", "svc", "wifi", "disable")
    try:
        _wait_for_no_default_network(adb)
        _assert_isolated_emulator(adb)

        token = secrets.token_urlsafe(32)
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}/"
        state: dict[str, Any] = {
            "android_ready": threading.Event(),
            "e2e_finished": threading.Event(),
            "gateway_reports": [],
        }

        from core.ids import new_id
        from server.device_gateway import DeviceGateway

        gateway = DeviceGateway(require_heartbeat=True)
        ledger_tempdir, ledger_engine, ledger = _create_temporary_durable_ledger()
        gateway.invocation_ledger = ledger
        app = _build_app(token, gateway, state)
        original_submit = gateway.submit

        def record_submit(*args, **kwargs):
            report = original_submit(*args, **kwargs)
            state["gateway_reports"].append({"report": report})
            return report

        gateway.submit = record_submit
        server = LocalServer(app, port)
        server.start()
        adb_reverse_installed = False
        instrumentation_process = None
        instrumentation_output: list[str] = []
        try:
            _adb(adb, "reverse", f"tcp:{port}", f"tcp:{port}")
            adb_reverse_installed = True
            instrumentation_process = subprocess.Popen(
                [
                    adb, "-e", "shell", "am", "instrument", "-w",
                    "-e", "class", INSTRUMENTED_METHOD,
                    "-e", "phase6.baseUrl", base_url,
                    "-e", "phase6.foregroundMode", "launch",
                    INSTRUMENTATION,
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            _wait_for_android_ready(state, instrumentation_process, instrumentation_output)
            heartbeat = _wait_for_heartbeat(gateway)

            run_id = new_id("run")
            logical_action_id = new_id("action")
            tool_call_id = new_id("call")
            candidate_id, action_context = _structured_action_context(
                run_id, logical_action_id, tool_call_id,
            )
            ids = {
                "run_id": run_id,
                "logical_action_id": logical_action_id,
                "tool_call_id": tool_call_id,
                "candidate_id": candidate_id,
            }
            payload = {
                "run_id": run_id,
                "tool_call_id": tool_call_id,
                "tool": TOOL,
                "arguments": ARGUMENTS,
                "action_context": action_context,
                "timeout_s": 90,
            }
            http_status, body = _request_json(
                base_url + "api/device/invoke",
                token,
                payload,
                timeout=100,
            )
            if http_status != 200:
                raise RuntimeError(f"existing POST /api/device/invoke returned HTTP {http_status}")
            identities = _assert_report(body, ids)
            state["e2e_finished"].set()
            try:
                instrumentation_text, _ = instrumentation_process.communicate(timeout=25)
            except subprocess.TimeoutExpired as error:
                raise TimeoutError("instrumented Android service did not complete after host result") from error
            instrumentation_output.append(instrumentation_text)
            if instrumentation_process.returncode != 0:
                raise RuntimeError(
                    "Android cross-process instrumentation failed:\n" +
                    "".join(instrumentation_output)[-6000:]
                )

            reports = state["gateway_reports"]
            if len(reports) != 1:
                raise AssertionError(f"expected one real gateway invocation, got {len(reports)}")
            ledger_record = ledger.get_invocation(tool_call_id)
            if (
                ledger_record is None
                or ledger_record.lifecycle_state != "COMPLETED"
                or ledger_record.invocation_id != identities["invocation_id"]
            ):
                raise AssertionError(
                    "real durable gateway ledger did not complete the correlated invocation"
                )
            return {
                "phase": "6.4 genuine Python-server-to-Android cross-process E2E",
                "verdict": "PASS",
                "transport": "host FastAPI 127.0.0.1 + adb reverse loopback",
                "android_device": _adb(adb, "-e", "get-serialno"),
                "android_isolation": {
                    "airplane_mode": "enabled",
                    "active_default_network": "none during the run",
                    "wifi_restored_after_run": wifi_was_enabled,
                },
                "decision_boundary": "fixed caller-authored structured invocation; AgentJev and all model runtimes were not invoked",
                "invocation_ledger": {
                    "implementation": "Aura DurableInvocationLedger",
                    "storage": "per-run temporary SQLite file, removed after the test",
                    "lifecycle_state": ledger_record.lifecycle_state,
                    "tool_call_id": ledger_record.tool_call_id,
                    "invocation_id": ledger_record.invocation_id,
                },
                "existing_path": [
                    "POST /api/device/invoke",
                    "shared ToolExecutor and AndroidProvider",
                    "GatewayDeviceBridge and DeviceGateway",
                    "authenticated /api/device/poll and /api/device/results",
                    "real system-bound AuraAccessibilityService and DeviceInvocationPoller",
                    "real AccessibilityToolDispatcher and DeviceActionLifecycle admission",
                    "PackageManager launcher intent for com.aura.companion",
                    "fresh Android post_action foreground observation",
                    "DeviceActionLifecycle postcondition verification",
                    "structured result returned to the Python HTTP caller",
                ],
                "http_status": http_status,
                "python_result_ok": body.get("ok"),
                "gateway_counts": {
                    "submitted": gateway.submitted,
                    "completed": gateway.completed,
                    "pending": gateway.pending_count(),
                },
                "poller_heartbeat": heartbeat,
                "identities": identities,
                "android_instrumentation_output": "".join(instrumentation_output)[-5000:],
                "python_result": body,
            }
        finally:
            state["e2e_finished"].set()
            if instrumentation_process is not None and instrumentation_process.poll() is None:
                try:
                    instrumentation_process.communicate(timeout=20)
                except subprocess.TimeoutExpired:
                    instrumentation_process.terminate()
                    try:
                        instrumentation_process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        instrumentation_process.kill()
            server.stop()
            if adb_reverse_installed:
                subprocess.run(
                    [adb, "reverse", "--remove", f"tcp:{port}"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            state.get("configure_device_gateway", lambda _gateway: None)(None)
            ledger_engine.dispose()
            ledger_tempdir.cleanup()
    finally:
        if wifi_was_enabled:
            _adb(adb, "-e", "shell", "svc", "wifi", "enable")


def run_semantic_to_device() -> dict:
    """Exercise the canonical semantic route through the existing Android poller."""
    adb = _adb_path()
    wifi_was_enabled = _wifi_enabled(adb)
    if _adb(adb, "-e", "shell", "settings", "get", "global", "airplane_mode_on") != "1":
        raise RuntimeError("refusing semantic E2E unless airplane mode remains enabled")
    if wifi_was_enabled:
        _adb(adb, "-e", "shell", "svc", "wifi", "disable")

    task_tempdir = None
    task_engine = None
    ledger_tempdir = None
    ledger_engine = None
    instrumentation_process = None
    adb_reverse_installed = False
    server = None
    state: dict[str, Any] = {
        "android_ready": threading.Event(),
        "e2e_finished": threading.Event(),
        "gateway_reports": [],
    }
    instrumentation_output: list[str] = []
    try:
        _wait_for_no_default_network(adb)
        _assert_isolated_emulator(adb)

        token = secrets.token_urlsafe(32)
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}/"
        fixture_llm = FixtureSemanticLLM()

        from server.device_gateway import DeviceGateway

        task_tempdir, task_engine, task_runtime = _create_temporary_task_runtime()
        gateway = DeviceGateway(require_heartbeat=True)
        ledger_tempdir, ledger_engine, ledger = _create_temporary_durable_ledger()
        gateway.invocation_ledger = ledger
        app = _build_app(
            token,
            gateway,
            state,
            semantic_llm=fixture_llm,
            task_runtime=task_runtime,
        )
        original_submit = gateway.submit

        def record_submit(*args, **kwargs):
            report = original_submit(*args, **kwargs)
            device_report = report if isinstance(report, dict) else {}
            observation = device_report.get("observation") or {}
            result = device_report.get("result") or {}
            state["gateway_reports"].append({
                "tool": args[0] if args else kwargs.get("tool", ""),
                "ok": device_report.get("ok") is True,
                "observation_id": observation.get("observation_id"),
                "observation_kind": observation.get("kind"),
                "package_count": result.get("count"),
            })
            return report

        gateway.submit = record_submit
        server = LocalServer(app, port)
        server.start()
        try:
            _adb(adb, "reverse", f"tcp:{port}", f"tcp:{port}")
            adb_reverse_installed = True
            instrumentation_process = subprocess.Popen(
                [
                    adb, "-e", "shell", "am", "instrument", "-w",
                    "-e", "class", INSTRUMENTED_METHOD,
                    "-e", "phase6.baseUrl", base_url,
                    "-e", "phase6.foregroundMode", "unchanged",
                    INSTRUMENTATION,
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            _wait_for_android_ready(state, instrumentation_process, instrumentation_output)
            heartbeat = _wait_for_heartbeat(gateway)

            try:
                http_status, body = _request_json(
                    base_url + "api/agent/tasks",
                    token,
                    {"goal": SEMANTIC_REQUEST, "run_async": False},
                    timeout=100,
                )
            except HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")[-1800:]
                raise RuntimeError(
                    f"canonical semantic task route returned HTTP {error.code}: {detail}"
                ) from error
            finally:
                state["e2e_finished"].set()

            if http_status != 200:
                raise RuntimeError(f"POST /api/agent/tasks returned HTTP {http_status}")
            if body.get("status") != "COMPLETED":
                raise AssertionError(
                    "TaskRuntime did not report a completed semantic observation: "
                    f"status={body.get('status')} recovery={body.get('recovery_state')}"
                )
            if fixture_llm.calls != 1:
                raise AssertionError(f"expected one deterministic semantic call, got {fixture_llm.calls}")

            metadata = body.get("metadata") or {}
            typed_plan = metadata.get("typed_task_plan") or {}
            constraints = typed_plan.get("constraints") or {}
            typed_steps = typed_plan.get("steps") or []
            if metadata.get("task_plan_kind") != "typed_semantic":
                raise AssertionError("natural-language request did not persist as a typed semantic task")
            if constraints.get("read_only_required") is not True:
                raise AssertionError("Vietnamese observe-only constraint did not reach the typed plan")
            if len(typed_steps) != 1 or (
                typed_steps[0].get("typed_action") or {}
            ).get("capability_id") != "android.list_apps":
                raise AssertionError("deterministic capability resolution did not select android.list_apps")

            steps = body.get("steps") or []
            if len(steps) != 1 or steps[0].get("tool") != "android.list_apps":
                raise AssertionError("TaskRuntime did not execute the resolved Android inventory step")
            step = steps[0]
            if step.get("status") != "COMPLETED":
                raise AssertionError(f"Android observation step did not complete: {step.get('status')}")
            execution_report = ((step.get("result") or {}).get("data") or {})
            observation = execution_report.get("observation") or {}
            inventory = execution_report.get("result") or {}
            if execution_report.get("ok") is not True:
                raise AssertionError("Android dispatcher did not return a successful inventory report")
            if (
                observation.get("kind") != "app_inventory"
                or observation.get("source") != "android_device"
                or not observation.get("observation_id")
                or not observation.get("content_hash")
                or not isinstance(observation.get("observed_at"), (int, float))
            ):
                raise AssertionError("Android PackageManager observation contract was incomplete")
            if (
                inventory.get("source") != "android.package_manager"
                or not isinstance(inventory.get("packages"), list)
                or inventory.get("count") != len(inventory["packages"])
            ):
                raise AssertionError("Android did not return a well-formed PackageManager inventory")
            evidence = step.get("evidence") or []
            if not any(
                item.get("kind") == "OBSERVATION"
                and item.get("verified") is True
                and item.get("reference") == "android.list_apps"
                for item in evidence
            ):
                raise AssertionError("TaskRuntime did not preserve verified Android observation evidence")

            instrumentation_text, _ = instrumentation_process.communicate(timeout=25)
            if instrumentation_text:
                instrumentation_output.append(instrumentation_text)
            if instrumentation_process.returncode != 0:
                raise RuntimeError(
                    "read-only Android cross-process instrumentation failed:\n" +
                    "".join(instrumentation_output)[-6000:]
                )
            if len(state["gateway_reports"]) != 1 or gateway.submitted != 1 or gateway.completed != 1:
                raise AssertionError(
                    "expected one semantic read through Aura's real DeviceGateway"
                )
            if state["gateway_reports"][0].get("tool") != "android.list_apps":
                raise AssertionError("real gateway did not receive the resolved Android inventory tool")

            return {
                "phase": "7 semantic-to-Android read-only observation",
                "verdict": "PASS",
                "evidence_labels": ["fixture-tested", "emulator-tested", "cross-process-tested"],
                "real_provider_tested": False,
                "physically_tested": False,
                "transport": "host FastAPI + adb reverse loopback + Android DeviceInvocationPoller",
                "android_device": _adb(adb, "-e", "get-serialno"),
                "android_isolation": {
                    "airplane_mode": "enabled",
                    "active_default_network": "none during the run",
                    "wifi_restored_after_run": wifi_was_enabled,
                },
                "semantic_input": {
                    "source": "deterministic provider fixture through Main Brain semantic contract",
                    "request": SEMANTIC_REQUEST,
                    "provider_calls": fixture_llm.calls,
                    "constraint_read_only_required": constraints["read_only_required"],
                },
                "android_mutation_dispatched": False,
                "task_runtime": {
                    "task_id": body.get("task_id"),
                    "plan_kind": metadata.get("task_plan_kind"),
                    "status": body.get("status"),
                    "step_tool": step.get("tool"),
                    "step_status": step.get("status"),
                    "observation_evidence": [
                        {key: item.get(key) for key in ("kind", "verified", "reference")}
                        for item in evidence
                    ],
                    "user_response_status": body.get("user_response", {}).get("status")
                    if isinstance(body.get("user_response"), dict) else None,
                },
                "android_observation": {
                    "observation_id": observation.get("observation_id"),
                    "kind": observation.get("kind"),
                    "source": observation.get("source"),
                    "observed_at": observation.get("observed_at"),
                    "content_hash": observation.get("content_hash"),
                    "package_count": inventory.get("count"),
                    "package_details_written": False,
                },
                "gateway": {
                    "submitted": gateway.submitted,
                    "completed": gateway.completed,
                    "pending": gateway.pending_count(),
                    "poller_heartbeat_healthy": heartbeat.get("healthy"),
                },
                "instrumentation": {
                    "returncode": instrumentation_process.returncode,
                    "output": "".join(instrumentation_output)[-5000:],
                    "foreground_mode": "unchanged; asserted through UiAutomation and AuraAccessibilityService",
                },
            }
        finally:
            state["e2e_finished"].set()
    finally:
        state["e2e_finished"].set()
        if instrumentation_process is not None:
            try:
                output, _ = instrumentation_process.communicate(timeout=25)
                if output:
                    instrumentation_output.append(output)
            except subprocess.TimeoutExpired:
                instrumentation_process.terminate()
                try:
                    output, _ = instrumentation_process.communicate(timeout=5)
                    if output:
                        instrumentation_output.append(output)
                except subprocess.TimeoutExpired:
                    instrumentation_process.kill()
                    output, _ = instrumentation_process.communicate(timeout=5)
                    if output:
                        instrumentation_output.append(output)
            if instrumentation_process.returncode not in (None, 0):
                print(
                    "ANDROID INSTRUMENTATION DIAGNOSTICS "
                    f"(exit={instrumentation_process.returncode}):\n" +
                    "".join(instrumentation_output)[-8000:],
                    file=sys.stderr,
                )
        if server is not None and server.thread.ident is not None:
            server.stop()
        if adb_reverse_installed:
            subprocess.run(
                [adb, "reverse", "--remove", f"tcp:{port}"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        state.get("configure_device_gateway", lambda _gateway: None)(None)
        _restore_agent_routes(state)
        if ledger_engine is not None:
            ledger_engine.dispose()
        if ledger_tempdir is not None:
            ledger_tempdir.cleanup()
        if task_engine is not None:
            task_engine.dispose()
        if task_tempdir is not None:
            task_tempdir.cleanup()
        if wifi_was_enabled:
            _adb(adb, "-e", "shell", "svc", "wifi", "enable")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--phase7-semantic",
        action="store_true",
        help="run the deterministic semantic-to-Android read-only observation",
    )
    args = parser.parse_args()
    output_path = ROOT / "artifacts" / (
        "phase7_semantic_android_e2e.json"
        if args.phase7_semantic else "phase6_4_android_cross_process_e2e.json"
    )
    try:
        result = run_semantic_to_device() if args.phase7_semantic else run()
    except (AssertionError, HTTPError, OSError, RuntimeError, TimeoutError, URLError) as error:
        phase = "PHASE 7 SEMANTIC E2E" if args.phase7_semantic else "PHASE 6.4 E2E"
        print(f"{phase} BLOCKED/FAILED: {type(error).__name__}: {error}")
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "verdict": result["verdict"],
        "report": str(output_path),
        "identities": result.get("identities"),
        "task_status": (result.get("task_runtime") or {}).get("status"),
        "python_result_ok": result.get("python_result_ok"),
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

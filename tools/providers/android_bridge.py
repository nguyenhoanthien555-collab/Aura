"""
The device bridge - how Android tools reach a phone.

A bridge is the entire surface the AndroidProvider knows about the
device: one method, `invoke(tool, arguments)`, taking a fully-named tool
and plain-data arguments, returning a structured report. Everything else
- accessibility trees, gestures, intents, settle waits - lives behind it.

The protocol is deliberately the shape of the wire message the Android
app will answer, because in this deployment the server has no push
channel to the phone: the app polls. The bridge is what makes that a
transport detail instead of an architecture constraint. A bridge can be:

    * the step-endpoint relay (the device executes on its next poll)
    * an adb-backed direct harness (CLI validation, no LLM involved)
    * the LoopbackDeviceBridge below (deterministic, in-process)
    * a mock in tests

All four satisfy one Protocol, so the provider, the agent loop and the
CLI cannot tell them apart - which is exactly what lets Android execution
be debugged without the model in the loop.

Report shape (both directions of failure are structured, never prose):

    {"ok": True,
     "tool": "android.launch_app",
     "result": {...},
     "postcondition": {...} | None,
     "observation": {...} | None}

    {"ok": False,
     "tool": "android.tap",
     "error": {"code": "NODE_NOT_FOUND", "message": "..."}}
"""

import hashlib
import json
import math
import time
import uuid
from contextvars import ContextVar
from typing import Protocol


class DeviceBridge(Protocol):
    """What any Android backend must provide. Nothing more."""

    def invoke(self, tool: str, arguments: dict) -> dict:
        """Run one named tool; return a structured report."""
        ...

    def status(self) -> dict:
        """Return live availability, health, and permission facts."""
        ...


class BridgeError(Exception):
    """Raised when the bridge itself fails, as opposed to the tool."""


class LoopbackMiss(TypeError):
    """
    A lookup that found nothing, raised so `invoke` can map it to the
    stable NODE_NOT_FOUND code instead of the generic invalid-arguments
    one - the distinction between 'the screen has no such node' and
    'the call was malformed' matters to the next reasoning round.
    """


def failure(tool: str, code: str, message: str) -> dict:
    """A structured failure report, with stable machine-readable codes."""

    return {
        "ok": False,
        "tool": tool,
        "error": {"code": code, "message": message},
    }


class DeclaredOnlyBridge:
    """
    A bridge that declares capabilities but cannot execute them.

    Exists for deferred (device-polling) mode on the server: the android.*
    schemas must be advertised to the model there even though this
    process holds no device - execution happens on the phone, which
    receives the directives. If such a tool somehow runs here anyway, the
    structured BRIDGE_UNAVAILABLE failure says exactly what happened,
    which is far more diagnosable than the tool being mysteriously
    absent from the catalogue.
    """

    def invoke(self, tool: str, arguments: dict) -> dict:
        return failure(
            tool,
            "BRIDGE_UNAVAILABLE",
            "android tools execute on the device in deferred mode; "
            "this process only advertises them",
        )

    def status(self) -> dict:
        return {
            "state": "AVAILABLE",
            "healthy": True,
            "reason": "declared-only test bridge",
            "permissions": {
                "android.accessibility": True,
                "android.screen_capture": True,
            },
        }


class LoopbackDeviceBridge:
    """
    A deterministic fake Android device, good enough to reason about.

    It exists for three users, and all three matter:

        * tests, which need tap/type/launch behaviour that never flakes
        * the CLI harness, where a loopback bridge gives a developer a
          runnable end-to-end check without a phone
        * the agent benchmarks, whose conversational cases must not
          depend on hardware

    State it models: the foreground package and one screen of nodes keyed
    by id. Mutations follow the real settle semantics - `launch_app`
    changes the foreground only after its settle delay, `tap` requires
    the node to be present and clickable - because a simulation that
    always succeeded would verify nothing.
    """

    # Short enough that tests stay fast, long enough that anything which
    # forgot to wait would observe the pre-settle state.
    SETTLE_S = 0.05

    # The inventory reported when no caller overrides `installed_apps`.
    DEFAULT_APPS = (
        {"package": "com.aura.companion", "label": "Aura",
         "launchable": True, "enabled": True, "system_app": False},
        {"package": "com.android.chrome", "label": "Chrome",
         "launchable": True, "enabled": True, "system_app": False},
    )

    def __init__(self, clock=time.time):
        self._clock = clock
        self._pending_launch: tuple[str, float] | None = None
        self.foreground_package = "com.aura.companion"
        self.nodes: dict[str, dict] = {}
        self.invocations: list[tuple[str, dict]] = []
        self.installed_apps: list[dict] | None = None
        self.sms_messages: list[dict] = [
            {"recipient": "+1234567890", "message": "Initial test SMS", "status": "received", "timestamp": "1700000000"},
        ]
        self.calendar_events: list[dict] = [
            {"id": "evt_1", "title": "Team Standup", "start_time": "2026-10-02T10:00:00", "end_time": "2026-10-02T10:30:00", "description": "Daily sync"},
        ]
        self.contacts: list[dict] = [
            {"name": "Alice Smith", "phone": "+1234567890", "email": "alice@example.com"},
            {"name": "Bob Jones", "phone": "+0987654321", "email": "bob@example.com"},
        ]
        self.alarms: list[dict] = [
            {
                "id": "alarm_1",
                "hour": 7,
                "minute": 0,
                "label": "Báo thức sáng",
                "repeat_days": [1, 2, 3, 4, 5],
                "is_enabled": True,
            },
        ]
        self.clipboard: str = ""
        self.flashlight_enabled: bool = False


    def status(self) -> dict:
        return {
            "state": "AVAILABLE",
            "healthy": True,
            "reason": "loopback bridge is active",
            "permissions": {
                "android.accessibility": True,
                "android.screen_capture": True,
                "android.permission.SEND_SMS": True,
                "android.permission.READ_SMS": True,
                "android.permission.READ_CALENDAR": True,
                "android.permission.WRITE_CALENDAR": True,
                "android.permission.READ_CONTACTS": True,
            },
        }

    def install_screen(self, package: str, nodes: dict[str, dict]) -> None:
        """Replace the whole visible screen."""

        self.foreground_package = package
        self.nodes = {
            node_id: dict(node, node_id=node_id)
            for node_id, node in nodes.items()
        }

    def _settle_launches(self) -> None:

        if (
            self._pending_launch
            and self._clock() >= self._pending_launch[1]
        ):
            self.foreground_package = self._pending_launch[0]
            self._pending_launch = None

    @staticmethod
    def _find_by_text(nodes: dict, needle: str) -> str | None:

        lowered = (needle or "").strip().lower()

        for node_id, node in nodes.items():
            texts = (
                str(node.get("text", "")),
                str(node.get("content_description", "")),
            )

            if lowered and any(lowered in text.lower() for text in texts):
                return node_id

        return None

    # ------------------------------------------------------------------
    # The protocol
    # ------------------------------------------------------------------

    def invoke(self, tool: str, arguments: dict) -> dict:

        self._settle_launches()
        self.invocations.append((tool, dict(arguments)))

        handler = getattr(self, f"_do_{tool.split('.', 1)[-1]}", None)

        if handler is None:
            return failure(tool, "UNSUPPORTED_TOOL", f"loopback has no {tool}")

        try:
            result, postcondition = handler(**(arguments or {}))
        except TypeError as error:
            return failure(
                tool,
                getattr(error, "code", "INVALID_ARGUMENTS"),
                str(error),
            )

        if tool == "android.list_apps":
            apps = (result or {}).get("packages", [])
            observed_at = (result or {}).get("observed_at", 0.0)
            observation = {
                "observation_id": f"loopback-{uuid.uuid4()}",
                "kind": "app_inventory",
                "source": "android_device",
                "observed_at": observed_at,
                "content_hash": hashlib.sha256(
                    json.dumps(apps, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest(),
                "data": {
                    "count": len(apps),
                    "launchable_count": sum(
                        1 for app in apps
                        if isinstance(app, dict) and app.get("launchable") is True
                    ),
                    "package_visibility_scope": "current_user_visible_to_aura",
                    "package_visibility_complete": True,
                },
            }
        elif tool in {"android.read_sms", "android.list_calendar_events", "android.search_contacts", "android.list_alarms", "android.get_device_health", "android.get_clipboard"}:
            observation = {
                "kind": tool.split(".", 1)[-1],
                "data": result or {},
            }
        else:
            observation = {
                "kind": "foreground_app",
                "data": {
                    "package": self.foreground_package,
                    "node_count": len(self.nodes),
                },
            }

        report = {
            "ok": True,
            "tool": tool,
            "result": result,
            "postcondition": postcondition,
            "observation": observation,
        }

        if postcondition is not None:
            report["verified"] = postcondition.get("verified", False)

        return report

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def _do_get_foreground_app(self):

        return (
            {"package": self.foreground_package},
            None,
        )

    def _do_get_ui_tree(self):

        return ({"nodes": list(self.nodes.values())}, None)

    def _do_list_apps(self):

        apps = self.installed_apps if self.installed_apps is not None \
            else list(self.DEFAULT_APPS)

        return (
            {
                "packages": [dict(app) for app in apps],
                "count": len(apps),
                "observed_at": float(self._clock()),
                "device_id": "loopback-device",
                "source": "android.package_manager",
                "package_visibility_scope": "current_user_visible_to_aura",
                "package_visibility_complete": True,
            },
            None,
        )

    def _do_find_node(self, text: str = "", **_):

        node_id = self._find_by_text(self.nodes, text)

        if node_id is None:
            miss = LoopbackMiss(f"no node matching text {text!r}")
            miss.code = "NODE_NOT_FOUND"
            raise miss

        return (self.nodes[node_id], None)

    def _do_verify(self, check: str = "", **_):
        """
        The same check vocabulary the real device tool accepts:
        package_is=, text_visible=, node_exists=.
        """

        kind, _, value = (check or "").partition("=")
        value = value.strip()

        if kind == "package_is":
            met = self.foreground_package == value
        elif kind == "text_visible":
            met = self._find_by_text(self.nodes, value) is not None
        elif kind == "node_exists":
            met = value in self.nodes
        else:
            miss = LoopbackMiss(
                f"unknown verify check {check!r} "
                "(use package_is=, text_visible= or node_exists=)"
            )
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        return (
            {"check": check, "met": met},
            {"verified": met, "check": check},
        )

    def _do_screenshot(self):

        return (
            {"format": "png", "size_bytes": 0, "reference": "loopback-frame"},
            None,
        )

    def _do_wait_for(self, condition: str = "", **_):

        self._settle_launches()

        if condition.startswith("foreground="):
            target = condition.split("=", 1)[1]
            met = self.foreground_package == target

            return (
                {"condition": condition, "met": met},
                {"verified": met, "expected_package": target},
            )

        return ({"condition": condition, "met": True}, {"verified": True})

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def _do_tap(self, node_id: str = "", text: str = "", **_):

        target = node_id or self._find_by_text(self.nodes, text) or ""
        node = self.nodes.get(target)

        if node is None:
            miss = LoopbackMiss(f"no visible node matching "
                                f"{node_id or text!r}")
            miss.code = "NODE_NOT_FOUND"
            raise miss

        if not node.get("clickable", False):
            raise TypeError(f"node {target} is not clickable")

        return ({"tapped": target}, {"verified": True})

    _do_long_press = _do_tap

    def _do_type_text(self, text: str = "", **_):

        return (
            {"typed": len(text or ""), "field_text": text or ""},
            {"verified": True, "expected_text": text or ""},
        )

    def _do_press_key(self, key: str = "", **_):

        if key == "enter":
            # A submit moves to results: same fingerprint-change rule the
            # device uses.
            self.nodes = {
                node_id: dict(node, text=f"result-{node_id}")
                for node_id, node in self.nodes.items()
            }

        return ({"pressed": key}, {"verified": True})

    def _do_back(self):

        return ({"navigated": "back"}, {"verified": True})

    def _do_home(self):

        self.foreground_package = "com.android.launcher"

        return (
            {"screen": "home"},
            {"verified": True, "foreground_package": self.foreground_package},
        )

    def _do_launch_app(self, package: str = "", **_):

        if not (package or "").strip():
            raise TypeError("launch_app needs a package")

        self._pending_launch = (package, self._clock() + self.SETTLE_S)

        return (
            {"launched": package},
            {
                "verified": False,
                "expected_package": package,
                "note": "settles asynchronously; use android.wait_for",
            },
        )

    # ------------------------------------------------------------------
    # Personal Tasks (Phase 5: SMS, Calendar, Contacts)
    # ------------------------------------------------------------------

    def _do_send_sms(self, recipient: str = "", message: str = "", **_):
        if not (recipient or "").strip() or not (message or "").strip():
            miss = LoopbackMiss("recipient and message are required to send SMS")
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        sent_msg = {
            "recipient": recipient.strip(),
            "message": message.strip(),
            "status": "sent",
            "sent_at": str(self._clock()),
        }
        self.sms_messages.append(sent_msg)
        return (
            sent_msg,
            {
                "verified": True,
                "action": "send_sms",
                "recipient": recipient.strip(),
            },
        )

    def _do_read_sms(self, limit: int = 10, query: str = "", **_):
        msgs = self.sms_messages
        if (query or "").strip():
            q = query.strip().lower()
            msgs = [
                m for m in msgs
                if q in m.get("recipient", "").lower() or q in m.get("message", "").lower()
            ]
        lim = max(1, int(limit or 10))
        return ({"messages": msgs[:lim], "count": len(msgs[:lim])}, None)

    def _do_create_calendar_event(
        self,
        title: str = "",
        start_time: str = "",
        end_time: str = "",
        description: str = "",
        **_,
    ):
        if not (title or "").strip() or not (start_time or "").strip():
            miss = LoopbackMiss("title and start_time are required to create a calendar event")
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        event_id = f"evt_{len(self.calendar_events) + 1}"
        event = {
            "id": event_id,
            "title": title.strip(),
            "start_time": start_time.strip(),
            "end_time": (end_time or "").strip(),
            "description": (description or "").strip(),
        }
        self.calendar_events.append(event)
        return (
            {"event": event, "status": "created"},
            {
                "verified": True,
                "action": "create_calendar_event",
                "title": title.strip(),
            },
        )

    def _do_list_calendar_events(self, start_date: str = "", limit: int = 10, **_):
        events = self.calendar_events
        if (start_date or "").strip():
            sd = start_date.strip()
            events = [e for e in events if e.get("start_time", "") >= sd]
        lim = max(1, int(limit or 10))
        return ({"events": events[:lim], "count": len(events[:lim])}, None)

    def _do_search_contacts(self, query: str = "", limit: int = 10, **_):
        contacts = self.contacts
        if (query or "").strip():
            q = query.strip().lower()
            contacts = [
                c for c in contacts
                if q in c.get("name", "").lower()
                or q in c.get("phone", "").lower()
                or q in c.get("email", "").lower()
            ]
        lim = max(1, int(limit or 10))
        return ({"contacts": contacts[:lim], "count": len(contacts[:lim])}, None)

    # ------------------------------------------------------------------
    # Cyber Alarm Tools
    # ------------------------------------------------------------------

    def _do_set_alarm(
        self,
        hour: int = 0,
        minute: int = 0,
        label: str = "Báo thức Aura",
        repeat_days: list[int] | None = None,
        **_,
    ):
        try:
            h = int(hour)
            m = int(minute)
        except (TypeError, ValueError):
            miss = LoopbackMiss("hour and minute must be integers")
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        if not (0 <= h <= 23) or not (0 <= m <= 59):
            miss = LoopbackMiss("hour must be 0-23 and minute must be 0-59")
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        alarm_id = f"alarm_{int(self._clock())}_{h}_{m}"
        record = {
            "id": alarm_id,
            "hour": h,
            "minute": m,
            "label": str(label or "Báo thức Aura"),
            "repeat_days": list(repeat_days or []),
            "is_enabled": True,
        }
        self.alarms.append(record)
        return (
            record,
            {
                "verified": True,
                "action": "set_alarm",
                "alarm_id": alarm_id,
                "hour": h,
                "minute": m,
            },
        )

    def _do_list_alarms(self, **_):
        return ({"alarms": list(self.alarms), "count": len(self.alarms)}, None)

    def _do_cancel_alarm(self, alarm_id: str = "", **_):
        if not (alarm_id or "").strip():
            miss = LoopbackMiss("alarm_id is required to cancel an alarm")
            miss.code = "INVALID_ARGUMENTS"
            raise miss

        target_id = alarm_id.strip()
        before_len = len(self.alarms)
        self.alarms = [a for a in self.alarms if a.get("id") != target_id]
        cancelled = len(self.alarms) < before_len

        return (
            {"alarm_id": target_id, "cancelled": cancelled},
            {
                "verified": cancelled,
                "action": "cancel_alarm",
                "alarm_id": target_id,
            },
        )

    # ------------------------------------------------------------------
    # Clipboard Sync Tools
    # ------------------------------------------------------------------

    def _do_set_clipboard(self, text: str = "", **_):
        self.clipboard = str(text or "")
        return (
            {"text": self.clipboard, "length": len(self.clipboard), "action": "set_clipboard"},
            {
                "verified": True,
                "action": "set_clipboard",
                "length": len(self.clipboard),
            },
        )

    def _do_get_clipboard(self, **_):
        text = getattr(self, "clipboard", "")
        return (
            {"text": text, "length": len(text)},
            None,
        )

    def _do_toggle_flashlight(self, enabled: bool = True, **_):
        self.flashlight_enabled = bool(enabled)
        return (
            {
                "enabled": self.flashlight_enabled,
                "status": "torch_on" if self.flashlight_enabled else "torch_off",
                "action": "toggle_flashlight",
            },
            {
                "verified": True,
                "action": "toggle_flashlight",
                "enabled": self.flashlight_enabled,
            },
        )

    def _do_get_device_health(self, **_):
        return (
            {
                "battery_level": 85,
                "is_charging": False,
                "temperature_c": 32.5,
                "memory_available_mb": 4096,
                "memory_total_mb": 8192,
                "storage_free_gb": 45.2,
                "storage_total_gb": 128.0,
            },
            None,
        )


# ---------------------------------------------------------------------------

# The real device bridge
# ---------------------------------------------------------------------------

# The run/tool-call scope of the invocation currently being executed.
#
# `AndroidTool.execute(**arguments)` deliberately carries no run identity -
# a tool's signature is its declared parameters and nothing else - but the
# gateway needs one, because cancelling a run must resolve exactly that
# run's pending work (PART 11/TEST I) and a report must never be folded
# into a different run (TEST J). A ContextVar carries it without widening
# every tool signature, and `starlette.concurrency.run_in_threadpool`
# copies the context into the worker thread, so a scope set by the route
# is visible to the blocking submit underneath it.
# (run_id, tool_call_id, timeout_s | None). The deadline rides along
# because it belongs to the *caller* - `/api/device/invoke` accepts one
# per request - and a bridge default silently overriding it would make a
# 0.3s request wait 30s, which is how this was first caught.
device_call_scope: ContextVar[tuple[str, str, "float | None", dict | None]] = ContextVar(
    "device_call_scope", default=("", "", None, None),
)


class GatewayDeviceBridge:
    """
    The bridge to a real phone, over the polling gateway.

    This is the production `DeviceBridge`: the same object the CLI's
    `--bridge http` path and the server's AgentRuntime both execute
    through, which is what makes "it worked from the CLI" evidence about
    the agent path rather than about a parallel implementation.

    It owns no Android logic and no transport of its own. `invoke` queues
    the named tool on `server.device_gateway.DeviceGateway` and blocks
    until the handset's structured report comes back, or the bounded wait
    produces the gateway's own TIMEOUT report. Failure is always a report;
    nothing raises across this boundary.
    """

    def __init__(self, gateway=None, timeout_s: float = 30.0):
        self._gateway = gateway
        self.timeout_s = float(timeout_s)

    @property
    def gateway(self):
        """Resolved lazily so importing this module needs no server."""

        if self._gateway is not None:
            return self._gateway

        from server.device_gateway import get_device_gateway

        return get_device_gateway()

    def invoke(self, tool: str, arguments: dict) -> dict:

        scope = device_call_scope.get()
        run_id, tool_call_id, requested = scope[:3]
        action_context = scope[3] if len(scope) > 3 else None

        # `wait_for` owns its own deadline, so the transport must outlive
        # it or a legitimate wait would be reported as a device timeout.
        timeout_s = self.timeout_s if requested is None else float(requested)

        if tool.endswith(".wait_for"):
            requested_ms = arguments.get("timeout_ms") or 3000

            try:
                timeout_s = max(timeout_s, float(requested_ms) / 1000.0 + 5.0)
            except (TypeError, ValueError):
                pass

        report = self.gateway.submit(
            tool,
            arguments,
            run_id=run_id,
            tool_call_id=tool_call_id,
            timeout_s=timeout_s,
            action_context=action_context,
        )

        return normalise_device_report(report, tool)

    def status(self) -> dict:
        return self.gateway.device_status()


def normalise_device_report(report: dict, tool: str) -> dict:
    """
    A device report in the bridge's report shape.

    The handset answers `/api/device/results` with the envelope it filled
    in; the gateway adds nothing but its own TIMEOUT/CANCELLED failures.
    This function is the one place that guarantees the provider sees the
    keys it documents - notably `tool`, which the device omits because the
    invocation id already identifies the call.

    A report that is neither ok nor carrying an error is a malformed
    answer, not a success: it becomes EXECUTION_FAILED rather than being
    handed upward as an empty result the model would read as "done".
    """

    if not isinstance(report, dict):
        return failure(
            tool, "EXECUTION_FAILED",
            f"device returned {type(report).__name__}, not a report",
        )

    normalised = dict(report)
    normalised["tool"] = normalised.get("tool") or tool

    if normalised.get("ok"):
        normalised.setdefault("result", {})
        normalised.setdefault("postcondition", None)

        postcondition = normalised.get("postcondition")

        if isinstance(postcondition, dict):
            normalised["verified"] = bool(postcondition.get("verified", False))

        if tool == "android.list_apps":
            # An inventory report must carry the shape the tool declares -
            # a packages list and an observation timestamp. Malformed
            # inventory is never success: it becomes EXECUTION_FAILED so
            # the failure class propagates instead of an empty-ish result
            # the model would read as "done". UNKNOWN stays UNKNOWN.
            if (
                normalised.get("ok") is not True
                or normalised.get("tool") != tool
                or not _valid_inventory(normalised)
            ):
                return failure(
                    tool, "EXECUTION_FAILED",
                    "inventory report is malformed or missing its "
                    "PackageManager result/observation contract",
                )

        elif tool in {"android.app_resolve", "android.app_info"}:
            expected_kind = "app_resolution" if tool == "android.app_resolve" else "app_info"
            if (
                normalised.get("ok") is not True
                or normalised.get("tool") != tool
                or not _valid_app_reference_report(normalised, expected_kind)
            ):
                return failure(
                    tool, "EXECUTION_FAILED",
                    "app reference report is malformed or missing its "
                    "PackageManager observation contract",
                )

        return normalised

    error = normalised.get("error")

    if not isinstance(error, dict) or not error.get("code"):
        return failure(
            tool, "EXECUTION_FAILED",
            "device reported failure without an error code",
        )

    normalised["error"] = {
        "code": str(error.get("code")),
        "message": str(error.get("message", "")),
    }

    return normalised


def _valid_inventory(report: dict) -> bool:
    """Whether a PackageManager inventory has its declared result/evidence shape.

    This validates structure, identity and observation metadata. It cannot
    establish that PackageManager exposed every installed package; that
    limitation is carried explicitly by ``package_visibility_complete``.
    """

    result = report.get("result")

    if not isinstance(result, dict):
        return False

    packages = result.get("packages")
    if not isinstance(packages, list):
        return False

    count = result.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count != len(packages):
        return False

    observed_at = result.get("observed_at")
    if isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)):
        return False
    if not math.isfinite(float(observed_at)) or observed_at <= 0:
        return False

    if result.get("source") != "android.package_manager":
        return False
    if result.get("package_visibility_scope") != "current_user_visible_to_aura":
        return False
    if not isinstance(result.get("package_visibility_complete"), bool):
        return False
    if "device_id" in result and not isinstance(result.get("device_id"), str):
        return False

    for package in packages:
        if not isinstance(package, dict):
            return False
        package_name = package.get("package")
        if not isinstance(package_name, str) or not package_name.strip():
            return False
        if not isinstance(package.get("launchable"), bool):
            return False
        for field, expected_type in (
            ("label", str), ("enabled", bool),
            ("version_name", str), ("system_app", bool),
        ):
            if field in package and not isinstance(package[field], expected_type):
                return False
        if any(
            field in package and isinstance(package[field], str) and not package[field].strip()
            for field in ("label", "version_name")
        ):
            return False

    observation = report.get("observation")
    if not isinstance(observation, dict):
        return False
    if observation.get("kind") != "app_inventory":
        return False
    if observation.get("source") != "android_device":
        return False
    observation_id = observation.get("observation_id")
    if not isinstance(observation_id, str) or not observation_id.strip():
        return False
    observation_time = observation.get("observed_at")
    if (
        isinstance(observation_time, bool)
        or not isinstance(observation_time, (int, float))
        or not math.isfinite(float(observation_time))
        or observation_time <= 0
    ):
        return False
    content_hash = observation.get("content_hash")
    if not isinstance(content_hash, str) or not content_hash.strip():
        return False

    observation_data = observation.get("data")
    if not isinstance(observation_data, dict):
        return False
    launchable_count = observation_data.get("launchable_count")
    if (
        isinstance(observation_data.get("count"), bool)
        or observation_data.get("count") != len(packages)
        or isinstance(launchable_count, bool)
        or not isinstance(launchable_count, int)
        or launchable_count != sum(item["launchable"] for item in packages)
        or observation_data.get("package_visibility_scope")
        != result["package_visibility_scope"]
        or observation_data.get("package_visibility_complete")
        != result["package_visibility_complete"]
    ):
        return False

    return True


def _valid_app_reference_report(report: dict, expected_kind: str) -> bool:
    """Validate an inventory-backed app lookup without claiming completeness."""

    result = report.get("result")
    if not isinstance(result, dict):
        return False
    reference = result.get("reference")
    if not isinstance(reference, str) or not reference.strip():
        return False

    status = result.get("resolution_status")
    matches = result.get("matches")
    if not isinstance(status, str) or status not in {
        "RESOLVED", "AMBIGUOUS", "NOT_FOUND",
        "NOT_FOUND_WITHIN_VISIBLE_INVENTORY",
    } or not isinstance(matches, list):
        return False
    count = result.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count != len(matches):
        return False
    if status == "RESOLVED" and count != 1:
        return False
    if status == "AMBIGUOUS" and count < 2:
        return False
    if status in {"NOT_FOUND", "NOT_FOUND_WITHIN_VISIBLE_INVENTORY"} and count != 0:
        return False
    complete = result.get("package_visibility_complete")
    if status == "NOT_FOUND" and complete is False:
        return False
    if status == "NOT_FOUND_WITHIN_VISIBLE_INVENTORY" and complete is True:
        return False

    packages: set[str] = set()
    for app in matches:
        if not isinstance(app, dict):
            return False
        package = app.get("package")
        if not isinstance(package, str) or not package.strip() or package in packages:
            return False
        packages.add(package)
        if not isinstance(app.get("launchable"), bool):
            return False
        for field, expected_type in (
            ("label", str), ("enabled", bool),
            ("version_name", str), ("system_app", bool),
        ):
            if field in app and not isinstance(app[field], expected_type):
                return False

    observed_at = result.get("observed_at")
    if (
        isinstance(observed_at, bool)
        or not isinstance(observed_at, (int, float))
        or not math.isfinite(float(observed_at))
        or observed_at <= 0
    ):
        return False
    if result.get("source") != "android.package_manager":
        return False
    if result.get("package_visibility_scope") != "current_user_visible_to_aura":
        return False
    if not isinstance(result.get("package_visibility_complete"), bool):
        return False
    if "device_id" in result and not isinstance(result.get("device_id"), str):
        return False

    observation = report.get("observation")
    if not isinstance(observation, dict) or observation.get("kind") != expected_kind:
        return False
    if observation.get("source") != "android_device":
        return False
    if not isinstance(observation.get("observation_id"), str) or not observation["observation_id"].strip():
        return False
    observation_time = observation.get("observed_at")
    if (
        isinstance(observation_time, bool)
        or not isinstance(observation_time, (int, float))
        or not math.isfinite(float(observation_time))
        or observation_time <= 0
    ):
        return False
    if not isinstance(observation.get("content_hash"), str) or not observation["content_hash"].strip():
        return False
    data = observation.get("data")
    return (
        isinstance(data, dict)
        and data.get("count") == count
        and data.get("package_visibility_scope") == result["package_visibility_scope"]
        and data.get("package_visibility_complete") == result["package_visibility_complete"]
    )

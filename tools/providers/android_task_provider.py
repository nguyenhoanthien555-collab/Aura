"""
Android Personal Task Tools Provider (Phase 5).

Provides high-level personal task management tools over the Android DeviceBridge:
    * SMS: android.send_sms (DANGEROUS, requires confirmation), android.read_sms (SAFE, READ_ONLY)
    * Calendar: android.create_calendar_event (DANGEROUS, requires confirmation), android.list_calendar_events (SAFE, READ_ONLY)
    * Contacts: android.search_contacts (SAFE, READ_ONLY)

All mutating tools produce verified postcondition evidence upon successful execution.
All read tools produce observation evidence.
Gated behind permission checks (SEND_SMS, READ_SMS, READ_CALENDAR, WRITE_CALENDAR, READ_CONTACTS).
"""

from core.logger import logger
from core.action_intent import ActionEffect, CapabilitySemantics, IntentDomain, IntentOperation
from core.capabilities import health, permissions, registry as capability_registry
from core.capabilities.models import Capability
from core.capabilities.readiness import (
    CapabilityDependency,
    CapabilityExecutionMode,
    DependencyKind,
)
from tools.base import Parameter, ToolResult, ToolRisk
from tools.outcome import SideEffect, ToolStatus
from tools.providers.android_bridge import DeviceBridge
from tools.providers.android_provider import _Read, _Mutation, tool_result_from_report
from tools.providers.base import CapabilityProvider
from tools.registry import ToolRegistry


class SendSMS(_Mutation):
    name = "android.send_sms"
    confirm_each_call = True
    capability = "android.sms"
    action_semantics = CapabilitySemantics(
        IntentDomain.MESSAGING, IntentOperation.SEND, ActionEffect.COMMUNICATION,
        target="recipient", argument_bindings=(("recipient", "recipient"), ("message", "message")),
        confirmation_required=True, verification_required=True,
    )
    description = (
        "Send an SMS text message to a specified recipient phone number. "
        "Mutating action requiring explicit operator confirmation."
    )
    parameters = (
        Parameter(
            name="recipient",
            type="string",
            description="Recipient phone number or contact identifier.",
        ),
        Parameter(
            name="message",
            type="string",
            description="Text body of the SMS message to send.",
        ),
    )


class ReadSMS(_Read):
    name = "android.read_sms"
    capability = "android.sms"
    action_semantics = CapabilitySemantics(
        IntentDomain.MESSAGING, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="messages", argument_bindings=(("limit", "limit"), ("query", "query")),
    )
    description = (
        "Read recent SMS text messages from the device inbox, "
        "optionally filtered by a search query or sender number."
    )
    parameters = (
        Parameter(
            name="limit",
            type="integer",
            required=False,
            description="Maximum number of messages to retrieve.",
        ),
        Parameter(
            name="query",
            type="string",
            required=False,
            description="Optional search query to filter messages by text or sender.",
        ),
    )


class CreateCalendarEvent(_Mutation):
    name = "android.create_calendar_event"
    capability = "android.calendar"
    action_semantics = CapabilitySemantics(
        IntentDomain.CALENDAR, IntentOperation.CREATE, ActionEffect.MUTATION,
        target="event",
        argument_bindings=(("title", "title"), ("start_time", "start_time"),
                           ("end_time", "end_time"), ("description", "description")),
        confirmation_required=True, verification_required=True,
    )
    description = (
        "Schedule and create a new event in the device calendar. "
        "Mutating action requiring explicit operator confirmation."
    )
    parameters = (
        Parameter(
            name="title",
            type="string",
            description="Title or summary of the calendar event.",
        ),
        Parameter(
            name="start_time",
            type="string",
            description="Start time of the event (ISO 8601 string or YYYY-MM-DDTHH:MM:SS).",
        ),
        Parameter(
            name="end_time",
            type="string",
            required=False,
            description="Optional end time of the event.",
        ),
        Parameter(
            name="description",
            type="string",
            required=False,
            description="Optional detailed description or location notes for the event.",
        ),
    )


class ListCalendarEvents(_Read):
    name = "android.list_calendar_events"
    capability = "android.calendar"
    action_semantics = CapabilitySemantics(
        IntentDomain.CALENDAR, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="events", argument_bindings=(("start_date", "start_date"), ("limit", "limit")),
    )
    description = (
        "List scheduled calendar events from the device, "
        "optionally starting from a specified date."
    )
    parameters = (
        Parameter(
            name="start_date",
            type="string",
            required=False,
            description="Optional start date/time filter (ISO 8601 string or YYYY-MM-DD).",
        ),
        Parameter(
            name="limit",
            type="integer",
            required=False,
            description="Maximum number of events to list.",
        ),
    )


class SearchContacts(_Read):
    name = "android.search_contacts"
    capability = "android.contacts"
    action_semantics = CapabilitySemantics(
        IntentDomain.CONTACT, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="contacts", argument_bindings=(("query", "query"), ("limit", "limit")),
    )
    description = (
        "Search device contacts and address book by name, phone number, or email address."
    )
    parameters = (
        Parameter(
            name="query",
            type="string",
            description="Contact name, phone number, or email query string.",
        ),
        Parameter(
            name="limit",
            type="integer",
            required=False,
            description="Maximum number of matching contacts to return.",
        ),
    )


class ResolveContact(_Read):
    name = "android.resolve_contact"
    capability = "android.contact_resolve"
    action_semantics = CapabilitySemantics(
        IntentDomain.CONTACT, IntentOperation.RESOLVE, ActionEffect.READ_ONLY,
        target="contact", argument_bindings=(("reference", "reference"),),
    )
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.PERMISSION, "android.permission.READ_CONTACTS"),
    )
    description = (
        "Resolve an exact normalized contact display name to an observed device contact. "
        "Ambiguous names or multiple phone numbers are returned as ambiguous; no number is guessed."
    )
    parameters = (Parameter(name="reference", description="Exact human contact display name."),)


class GetNetworkState(_Read):
    name = "android.get_network_state"
    capability = "android.network_state"
    action_semantics = CapabilitySemantics(
        IntentDomain.NETWORK, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="connectivity",
    )
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.PERMISSION, "android.permission.ACCESS_NETWORK_STATE"),
        CapabilityDependency(DependencyKind.SERVICE, "connectivity"),
    )
    description = "Observe current network connectivity and validated internet availability without exposing network identifiers."
    parameters = ()


class GetWifiState(_Read):
    name = "android.get_wifi_state"
    capability = "android.wifi_state"
    action_semantics = CapabilitySemantics(
        IntentDomain.WIFI, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="wifi_state",
    )
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.PERMISSION, "android.permission.ACCESS_WIFI_STATE"),
        CapabilityDependency(DependencyKind.FEATURE, "android.hardware.wifi"),
        CapabilityDependency(DependencyKind.SERVICE, "wifi"),
    )
    description = "Observe whether Wi-Fi is enabled using Android system state; does not change Wi-Fi settings."
    parameters = ()


class GetBluetoothState(_Read):
    name = "android.get_bluetooth_state"
    capability = "android.bluetooth_state"
    action_semantics = CapabilitySemantics(
        IntentDomain.BLUETOOTH, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="bluetooth_state",
    )
    readiness_dependencies = (
        CapabilityDependency(DependencyKind.FEATURE, "android.hardware.bluetooth"),
        CapabilityDependency(DependencyKind.SERVICE, "bluetooth"),
        CapabilityDependency(
            DependencyKind.PERMISSION,
            "android.permission.BLUETOOTH_CONNECT",
            minimum_api_level=31,
        ),
    )
    description = "Observe Bluetooth adapter state when supported and authorized; does not change Bluetooth settings."
    parameters = ()


class GetAudioState(_Read):
    name = "android.get_audio_state"
    capability = "android.audio_state"
    action_semantics = CapabilitySemantics(
        IntentDomain.AUDIO, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="audio_state",
    )
    readiness_dependencies = (CapabilityDependency(DependencyKind.SERVICE, "audio"),)
    description = "Observe audio volume and ringer state without changing device audio settings."
    parameters = ()


class SetAlarm(_Mutation):
    name = "android.set_alarm"
    capability = "android.alarm"
    action_semantics = CapabilitySemantics(
        IntentDomain.ALARM, IntentOperation.CREATE, ActionEffect.MUTATION,
        target="alarm",
        argument_bindings=(("hour", "hour"), ("minute", "minute"),
                           ("label", "label"), ("repeat_days", "repeat_days")),
        verification_required=True,
    )
    risk = ToolRisk.SAFE
    description = (
        "Set or schedule an alarm on the user's Android phone with hour, minute, and optional label. "
        "Supports optional repeat days of the week."
    )
    parameters = (
        Parameter(
            name="hour",
            type="integer",
            description="Hour of the day to trigger alarm (0-23 in 24-hour format).",
        ),
        Parameter(
            name="minute",
            type="integer",
            description="Minute of the hour to trigger alarm (0-59).",
        ),
        Parameter(
            name="label",
            type="string",
            required=False,
            description="Optional label or purpose of the alarm (e.g. 'Dậy đi làm', 'Tập thể dục').",
        ),
        Parameter(
            name="repeat_days",
            type="array",
            required=False,
            description="Optional list of integers representing days of week (1=Mon .. 7=Sun). Empty for one-shot alarm.",
        ),
    )


class ListAlarms(_Read):
    name = "android.list_alarms"
    capability = "android.alarm"
    action_semantics = CapabilitySemantics(
        IntentDomain.ALARM, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="alarm",
    )
    description = (
        "List all alarms currently configured on the user's Android phone."
    )
    parameters = ()


class CancelAlarm(_Mutation):
    name = "android.cancel_alarm"
    capability = "android.alarm"
    action_semantics = CapabilitySemantics(
        IntentDomain.ALARM, IntentOperation.DELETE, ActionEffect.MUTATION,
        target="alarm", argument_bindings=(("alarm_id", "alarm_id"),),
        verification_required=True,
    )
    risk = ToolRisk.SAFE
    description = (
        "Cancel or remove a scheduled alarm by its unique alarm ID."
    )
    parameters = (
        Parameter(
            name="alarm_id",
            type="string",
            description="Unique identifier of the alarm to cancel.",
        ),
    )


class AndroidSetClipboard(_Mutation):
    name = "android.set_clipboard"
    capability = "android.clipboard"
    action_semantics = CapabilitySemantics(
        IntentDomain.DEVICE, IntentOperation.CHANGE, ActionEffect.MUTATION,
        target="clipboard", argument_bindings=(("text", "text"),),
    )
    risk = ToolRisk.SAFE
    side_effect = SideEffect.IDEMPOTENT
    description = (
        "Set text content into the Android device clipboard. "
        "Allows copying links, code, notes, or messages to the phone."
    )
    parameters = (
        Parameter(
            name="text",
            type="string",
            description="The text content to copy into the Android clipboard.",
        ),
    )


class AndroidGetClipboard(_Read):
    name = "android.get_clipboard"
    capability = "android.clipboard"
    action_semantics = CapabilitySemantics(
        IntentDomain.DEVICE, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="clipboard",
    )
    description = (
        "Read the current text content from the Android device clipboard."
    )
    parameters = ()


class ToggleFlashlight(_Mutation):
    name = "android.toggle_flashlight"
    capability = "android.flashlight"
    action_semantics = CapabilitySemantics(
        IntentDomain.FLASHLIGHT, IntentOperation.ENABLE, ActionEffect.MUTATION,
        target="flashlight",
        operation_aliases=(IntentOperation.DISABLE,),
        operation_argument_values=(
            (IntentOperation.ENABLE, "enabled", True),
            (IntentOperation.DISABLE, "enabled", False),
        ),
    )
    risk = ToolRisk.SAFE
    side_effect = SideEffect.IDEMPOTENT
    description = (
        "Turn on or off the device camera flashlight / torch."
    )
    parameters = (
        Parameter(
            name="enabled",
            type="boolean",
            required=False,
            description="True to turn flashlight on, False to turn off. Defaults to True.",
        ),
    )


class GetDeviceHealth(_Read):
    name = "android.get_device_health"
    capability = "android.device_health"
    action_semantics = CapabilitySemantics(
        IntentDomain.DEVICE, IntentOperation.READ, ActionEffect.READ_ONLY,
        target="device_health",
    )
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    description = (
        "Retrieve real-time hardware health telemetry from the Android device "
        "(battery %, charging state, temperature, RAM usage, and storage free/total)."
    )
    parameters = ()


class PrepareNotificationReply(_Mutation):
    name = "android.notification.prepare_reply"
    capability = "android.notification_reply_prepare"
    risk = ToolRisk.SENSITIVE
    action_semantics = CapabilitySemantics(
        IntentDomain.MESSAGING, IntentOperation.CREATE, ActionEffect.MUTATION,
        target="notification_reply_draft",
        argument_bindings=(("notification_id", "notification_id"), ("message", "message")),
    )
    description = (
        "Prepare an in-memory reply draft for an observed Zalo/Messenger/SMS notification. "
        "Use the exact notification_id from android.notification.observe. Returns the exact "
        "recipient, package, body, draft_id and fingerprint for review; sends nothing. "
        "Requires explicitly enabled notification content access on the phone."
    )
    parameters = (Parameter(name="notification_id", description="Exact observed notification ID."),
                  Parameter(name="message", description="Exact reply body to review, at most 4000 characters."))


class SendNotificationReply(_Mutation):
    name = "android.notification.send_reply"
    capability = "android.notification_reply_send"
    confirm_each_call = True
    action_semantics = CapabilitySemantics(
        IntentDomain.MESSAGING, IntentOperation.SEND, ActionEffect.COMMUNICATION,
        target="notification_reply_draft",
        argument_bindings=tuple((key, key) for key in ("draft_id", "fingerprint", "package_name", "recipient", "message")),
        confirmation_required=True, verification_required=True,
    )
    description = (
        "Submit a prepared Zalo/Messenger/SMS notification reply only after a fresh explicit Send decision. "
        "Pass all exact fields from prepare_reply unchanged. Expired, replaced or consumed drafts are refused. "
        "Submission through Android RemoteInput is not a delivery receipt. Never automatically retry an unknown result."
    )
    parameters = tuple(Parameter(name=key, description="Exact reviewed draft field: " + key)
                       for key in ("draft_id", "fingerprint", "package_name", "recipient", "message"))


class AndroidTaskProvider(CapabilityProvider):
    """
    Capability provider for Android personal task management tools
    (SMS, Calendar, Contacts, Alarms, Clipboard, Flashlight, Device Health).
    """

    namespace = "android"

    TOOLS = (
        SendSMS,
        ReadSMS,
        CreateCalendarEvent,
        ListCalendarEvents,
        SearchContacts,
        ResolveContact,
        GetNetworkState,
        GetWifiState,
        GetBluetoothState,
        GetAudioState,
        SetAlarm,
        ListAlarms,
        CancelAlarm,
        AndroidSetClipboard,
        AndroidGetClipboard,
        ToggleFlashlight,
        GetDeviceHealth,
        PrepareNotificationReply,
        SendNotificationReply,
    )

    _CAPABILITY_NAMES = {
        "android.sms": "Android SMS Messaging",
        "android.calendar": "Android Calendar Management",
        "android.contacts": "Android Contacts Search",
        "android.contact_resolve": "Android Exact Contact Resolution",
        "android.network_state": "Android Network State",
        "android.wifi_state": "Android Wi-Fi State",
        "android.bluetooth_state": "Android Bluetooth State",
        "android.audio_state": "Android Audio State",
        "android.alarm": "Android Cyber Alarm System",
        "android.clipboard": "Android Clipboard Sync",
        "android.flashlight": "Android Flashlight Control",
        "android.device_health": "Android Device Health & Diagnostics",
    }

    _CAPABILITY_KEYWORDS = {
        "android.sms": ["sms", "text", "message", "send", "inbox", "tin nhắn"],
        "android.calendar": ["calendar", "event", "schedule", "meeting", "reminder", "lịch", "cuộc hẹn"],
        "android.contacts": ["contact", "person", "phone", "number", "email", "address", "danh bạ"],
        "android.contact_resolve": ["resolve contact", "exact contact", "contact identity", "find contact", "liên hệ", "danh bạ"],
        "android.network_state": ["network", "connectivity", "internet", "mạng", "kết nối"],
        "android.wifi_state": ["wifi", "wi-fi", "wireless network", "wifi state", "trạng thái wifi"],
        "android.bluetooth_state": ["bluetooth", "bluetooth state", "trạng thái bluetooth"],
        "android.audio_state": ["volume", "audio", "ringer", "âm lượng", "chuông"],
        "android.alarm": ["alarm", "wake", "wake up", "timer", "báo thức", "đánh thức", "gọi dậy", "hẹn giờ"],
        "android.clipboard": ["clipboard", "copy", "paste", "clip", "khay nhớ tạm", "sao chép", "dán"],
        "android.flashlight": ["flashlight", "torch", "light", "flash", "đèn pin", "soi đèn", "đèn"],
        "android.device_health": ["health", "battery", "temp", "temperature", "memory", "ram", "storage", "pin", "nhiệt độ", "dung lượng", "bộ nhớ"],
    }

    _CAPABILITY_PERMISSIONS = {
        "android.notification_reply_prepare": ["aura.permission.NOTIFICATION_ACCESS"],
        "android.notification_reply_send": ["aura.permission.NOTIFICATION_ACCESS"],
        "android.sms": ["android.permission.SEND_SMS", "android.permission.READ_SMS"],
        "android.calendar": ["android.permission.READ_CALENDAR", "android.permission.WRITE_CALENDAR"],
        "android.contacts": ["android.permission.READ_CONTACTS"],
        "android.contact_resolve": ["android.permission.READ_CONTACTS"],
        "android.network_state": ["android.permission.ACCESS_NETWORK_STATE"],
        "android.wifi_state": ["android.permission.ACCESS_WIFI_STATE"],
        "android.alarm": [],
        "android.clipboard": [],
        "android.flashlight": [],
        "android.device_health": [],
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
            "state": "UNKNOWN",
            "healthy": False,
            "reason": "Android bridge returned malformed runtime status",
            "permissions": {},
        }

    def _permission_check(self, permission: str) -> dict:
        status = self._status()
        if status.get("state") in {"UNAVAILABLE", "UNKNOWN", "UNHEALTHY"}:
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
                status.get("reason", f"{permission} was not granted on device"),
            )),
        }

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
        return {
            "healthy": bool(status.get("healthy", False)),
            "state": status.get("state", "UNKNOWN"),
            "reason": status.get("reason", "Android runtime did not report a reason"),
        }

    def _register_capabilities(self) -> None:
        """Mirror task capabilities into the authoritative capability registry."""
        for tool_cls in self.TOOLS:
            cap_id = tool_cls.capability
            required = self._CAPABILITY_PERMISSIONS.get(cap_id, [])
            semantics = getattr(tool_cls, "action_semantics", None)
            effect = getattr(semantics, "effect", None)
            cap = Capability(
                capability_id=cap_id,
                name=self._CAPABILITY_NAMES.get(cap_id, cap_id),
                description=tool_cls.description,
                category="android",
                required_permissions=required,
                required_dependencies=["android.companion"],
                availability_state="UNKNOWN",
                readiness_dependencies=list(getattr(tool_cls, "readiness_dependencies", ())),
                execution_mode=(
                    getattr(tool_cls, "capability_execution_mode", None)
                    or (
                        CapabilityExecutionMode.READ_ONLY
                        if semantics is None or getattr(effect, "value", None) == "read_only"
                        else CapabilityExecutionMode.DIRECT
                    )
                ),
                discovery_metadata={
                    "implemented": True,
                    "source": "AndroidTaskProvider",
                    "tool": tool_cls.name,
                    "keywords": self._CAPABILITY_KEYWORDS.get(cap_id, []),
                    "readiness_managed": bool(
                        getattr(tool_cls, "readiness_dependencies", ())
                        or getattr(tool_cls, "readiness_managed", False)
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

    def available(self) -> bool:
        return self.bridge is not None

    def capabilities(self) -> list:
        if self.bridge is None:
            return []

        self._register_capabilities()
        return [tool_cls(self.bridge) for tool_cls in self.TOOLS]

    def register_into(self, registry: ToolRegistry) -> int:
        if not self.available():
            logger.info("AndroidTaskProvider has no device bridge; registering nothing")
            return 0

        return super().register_into(registry)


__all__ = [
    "AndroidTaskProvider",
    "SendSMS",
    "ReadSMS",
    "CreateCalendarEvent",
    "ListCalendarEvents",
    "SearchContacts",
    "SetAlarm",
    "ListAlarms",
    "CancelAlarm",
    "AndroidSetClipboard",
    "AndroidGetClipboard",
    "ToggleFlashlight",
    "GetDeviceHealth",
]

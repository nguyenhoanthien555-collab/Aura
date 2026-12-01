from core.capabilities.readiness import (
    CapabilityExecutionMode,
    CapabilityReadinessState,
    DeviceCapabilityContext,
    evaluate_readiness,
)
from tools.providers.android_provider import (
    AndroidBluetoothRequestEnable,
    AndroidObserveNotifications,
    AndroidPostNotification,
    AndroidSelectResource,
    AndroidWifiRequestEnable,
)
from tools.providers.android_task_provider import (
    GetAudioState,
    GetBluetoothState,
    GetNetworkState,
    GetWifiState,
    ResolveContact,
)


def test_device_observations_and_exact_contact_are_typed_read_only_capabilities():
    tools = (
        ResolveContact,
        GetNetworkState,
        GetWifiState,
        GetBluetoothState,
        GetAudioState,
    )
    assert all(tool.action_semantics.effect.value == "read_only" for tool in tools)
    assert all(tool.risk.value == "safe" for tool in tools)
    assert ResolveContact.parameters[0].name == "reference"


def test_wifi_enable_is_explicitly_user_mediated():
    context = DeviceCapabilityContext(
        api_level=35,
        permissions={"android.permission.ACCESS_WIFI_STATE": True},
        features={"android.hardware.wifi": True},
        services={"wifi": True},
    )
    readiness = evaluate_readiness(
        AndroidWifiRequestEnable.readiness_dependencies,
        context,
        execution_mode=AndroidWifiRequestEnable.capability_execution_mode,
    )
    assert readiness.state is CapabilityReadinessState.USER_MEDIATED
    assert readiness.execution_mode is CapabilityExecutionMode.USER_MEDIATED
    assert AndroidWifiRequestEnable.action_semantics.effect.value == "ui_interaction"


def test_bluetooth_api_conditional_permission_is_not_guessed():
    dependencies = AndroidBluetoothRequestEnable.readiness_dependencies
    api30 = DeviceCapabilityContext(
        api_level=30,
        features={"android.hardware.bluetooth": True},
        services={"bluetooth": True},
    )
    api31_without_permission = DeviceCapabilityContext(
        api_level=31,
        permissions={"android.permission.BLUETOOTH_CONNECT": False},
        features={"android.hardware.bluetooth": True},
        services={"bluetooth": True},
    )
    assert evaluate_readiness(
        dependencies,
        api30,
        execution_mode=CapabilityExecutionMode.USER_MEDIATED,
    ).state is CapabilityReadinessState.USER_MEDIATED
    assert evaluate_readiness(
        dependencies,
        api31_without_permission,
        execution_mode=CapabilityExecutionMode.USER_MEDIATED,
    ).state is CapabilityReadinessState.MISSING_PERMISSION


def test_contact_and_outbound_notification_permissions_are_precise():
    contact = evaluate_readiness(
        ResolveContact.readiness_dependencies,
        DeviceCapabilityContext(api_level=35, permissions={"android.permission.READ_CONTACTS": False}),
        execution_mode=CapabilityExecutionMode.READ_ONLY,
    )
    notification = evaluate_readiness(
        AndroidPostNotification.readiness_dependencies,
        DeviceCapabilityContext(
            api_level=35,
            permissions={"android.permission.POST_NOTIFICATIONS": True},
            special_access={"android.app_notifications": False},
        ),
    )
    assert contact.state is CapabilityReadinessState.MISSING_PERMISSION
    assert notification.state is CapabilityReadinessState.MISSING_SPECIAL_ACCESS


def test_notification_observation_reports_real_device_permission_refusal():
    class Bridge:
        calls = 0

        def invoke(self, *_args, **_kwargs):
            self.calls += 1
            return {"ok": False, "error": {"code": "BLOCKED_PERMISSION", "message": "Content sharing disabled"}}

    bridge = Bridge()
    result = AndroidObserveNotifications(bridge).execute()
    assert not result.ok
    assert result.error_code == "BLOCKED_PERMISSION"
    assert bridge.calls == 1
    assert AndroidObserveNotifications.implemented is True
    readiness = evaluate_readiness(AndroidObserveNotifications.readiness_dependencies,
        DeviceCapabilityContext(api_level=35, special_access={"android.notification_listener": False}))
    assert readiness.state is CapabilityReadinessState.MISSING_SPECIAL_ACCESS
    assert AndroidSelectResource.name == "android.resource.select"
    assert AndroidSelectResource.capability_execution_mode is CapabilityExecutionMode.USER_MEDIATED
    assert AndroidSelectResource.action_semantics.effect.value == "ui_interaction"

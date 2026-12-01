package com.aura.companion.accessibility

import android.graphics.BitmapFactory
import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import android.view.accessibility.AccessibilityNodeInfo
import com.aura.companion.screen.AccessibilityScreenshotCapture
import com.aura.companion.data.remote.DeviceActionCandidateDto
import com.aura.companion.data.remote.DeviceCapabilityStatusDto
import com.aura.companion.data.remote.DeviceCapabilityReadinessDto
import com.aura.companion.data.remote.DeviceActionStepKind
import kotlinx.serialization.json.booleanOrNull
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.put
import java.util.UUID

/**
 * The device half of the tool protocol (PARTS 4-12).
 *
 * One dispatcher, one implementation, two transports: the polling
 * gateway hands it invocations from `/api/device/poll`, and the
 * [AgentRunDriver] hands it directives from `/api/agent/step`. Both
 * arrive as [ToolCallDirective]; both leave as [ToolResultReport].
 *
 * Execution stands on primitives the old loop already proved on
 * hardware - `executeActionWithRecovery` (SafetyGuard included),
 * the settle verifications in the service companion, and
 * [AccessibilityNodeSerializer] for fresh trees. Nothing here
 * re-implements a gesture.
 *
 * It implements [DeviceToolExecutor] rather than defining its own entry
 * point, because that interface is the seam JVM tests substitute: an
 * executor tests can script and the phone can satisfy is what makes the
 * driver testable without hardware.
 */
/**
 * Contract for persisting tool execution reports to ensure idempotency and replay protection.
 */
interface InvocationLedger {
    fun get(toolCallId: String): ToolResultReport?
    fun record(toolCallId: String, report: ToolResultReport)
    fun clear()
}

class InMemoryInvocationLedger(private val maxEntries: Int = 256) : InvocationLedger {
    private val cache = LinkedHashMap<String, ToolResultReport>()
    private val lock = Any()

    override fun get(toolCallId: String): ToolResultReport? {
        synchronized(lock) {
            return cache[toolCallId]
        }
    }

    override fun record(toolCallId: String, report: ToolResultReport) {
        synchronized(lock) {
            if (cache.size >= maxEntries) {
                val eldest = cache.keys.firstOrNull()
                if (eldest != null) cache.remove(eldest)
            }
            cache[toolCallId] = report
        }
    }

    override fun clear() {
        synchronized(lock) {
            cache.clear()
        }
    }
}

class FileInvocationLedger(
    private val storageFile: java.io.File,
    private val maxEntries: Int = 256,
) : InvocationLedger {
    private val memoryMirror = LinkedHashMap<String, ToolResultReport>()
    private val lock = Any()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    init {
        loadFromDisk()
    }

    private fun loadFromDisk() {
        synchronized(lock) {
            try {
                if (storageFile.exists()) {
                    val lines = storageFile.readLines()
                    for (line in lines) {
                        if (line.isBlank()) continue
                        val parts = line.split("|||", limit = 2)
                        if (parts.size == 2) {
                            val id = parts[0].trim()
                            val jsonStr = parts[1].trim()
                            val report = json.decodeFromString(ToolResultReport.serializer(), jsonStr)
                            memoryMirror[id] = report
                        }
                    }
                }
            } catch (e: Exception) {
                // Non-fatal, start fresh
            }
        }
    }

    private fun persistToDisk() {
        try {
            val parent = storageFile.parentFile
            if (parent != null && !parent.exists()) {
                parent.mkdirs()
            }
            val tempFile = java.io.File(storageFile.parentFile, "${storageFile.name}.tmp")
            tempFile.bufferedWriter().use { writer ->
                for ((id, report) in memoryMirror) {
                    val jsonStr = json.encodeToString(ToolResultReport.serializer(), report)
                    writer.write("$id|||$jsonStr\n")
                }
            }
            if (!tempFile.renameTo(storageFile)) {
                storageFile.delete()
                tempFile.renameTo(storageFile)
            }
        } catch (e: Exception) {
            // Non-fatal
        }
    }

    override fun get(toolCallId: String): ToolResultReport? {
        synchronized(lock) {
            return memoryMirror[toolCallId]
        }
    }

    override fun record(toolCallId: String, report: ToolResultReport) {
        synchronized(lock) {
            if (memoryMirror.size >= maxEntries) {
                val eldest = memoryMirror.keys.firstOrNull()
                if (eldest != null) memoryMirror.remove(eldest)
            }
            memoryMirror[toolCallId] = report
            persistToDisk()
        }
    }

    override fun clear() {
        synchronized(lock) {
            memoryMirror.clear()
            try {
                storageFile.delete()
            } catch (e: Exception) {
            }
        }
    }
}

class AccessibilityToolDispatcher(
    private val service: AuraAccessibilityService,
    private val invocationLedger: InvocationLedger = InMemoryInvocationLedger(),
    private val taskDispatcher: DeviceTaskDispatcher = DeviceTaskDispatcher(AndroidDeviceTaskHandler(service)),
    private val actionLifecycle: DeviceActionLifecycle? = null,
    private val requireActionLifecycleContext: Boolean = false,
) : DeviceToolExecutor, DeviceCapabilityReporter {

    fun getCachedReport(toolCallId: String): ToolResultReport? {
        return invocationLedger.get(toolCallId)
    }

    fun clearExecutionCache() {
        invocationLedger.clear()
    }

    override fun capabilityStatus(): Map<String, DeviceCapabilityStatusDto> {
        val basePermissions = mapOf("android.accessibility" to true)
        val statuses = ACCESSIBILITY_CAPABILITIES.associateWith {
            DeviceCapabilityStatusDto(
                state = "AVAILABLE",
                healthy = true,
                reason = "Aura accessibility service is connected",
                permissions = basePermissions,
            )
        }.toMutableMap()

        val captureSupported = AccessibilityScreenshotCapture(service).isSupported
        val captureAllowed = service.screenshotToolAllowed()
        statuses["android.screen_capture"] = DeviceCapabilityStatusDto(
            state = when {
                !captureSupported -> "UNAVAILABLE"
                !captureAllowed -> "BLOCKED_PERMISSION"
                else -> "AVAILABLE"
            },
            healthy = captureSupported,
            reason = when {
                !captureSupported -> "this Android version cannot take screenshots"
                !captureAllowed -> "screen observation and screenshot upload are switched off in Aura"
                else -> "accessibility screenshot capture is available"
            },
            permissions = basePermissions + ("android.screen_capture" to captureAllowed),
        )

        // Phase 5 Task Capabilities
        val canSendSms = service.checkSelfPermission(android.Manifest.permission.SEND_SMS) == android.content.pm.PackageManager.PERMISSION_GRANTED
        val canReadSms = service.checkSelfPermission(android.Manifest.permission.READ_SMS) == android.content.pm.PackageManager.PERMISSION_GRANTED
        statuses["android.sms"] = DeviceCapabilityStatusDto(
            state = if (canSendSms && canReadSms) "AVAILABLE" else "BLOCKED_PERMISSION",
            healthy = true,
            reason = if (canSendSms && canReadSms) "SMS permissions granted" else "SMS permissions not granted",
            permissions = mapOf(
                "android.permission.SEND_SMS" to canSendSms,
                "android.permission.READ_SMS" to canReadSms,
            ),
        )

        val canReadCal = service.checkSelfPermission(android.Manifest.permission.READ_CALENDAR) == android.content.pm.PackageManager.PERMISSION_GRANTED
        val canWriteCal = service.checkSelfPermission(android.Manifest.permission.WRITE_CALENDAR) == android.content.pm.PackageManager.PERMISSION_GRANTED
        statuses["android.calendar"] = DeviceCapabilityStatusDto(
            state = if (canReadCal && canWriteCal) "AVAILABLE" else "BLOCKED_PERMISSION",
            healthy = true,
            reason = if (canReadCal && canWriteCal) "Calendar permissions granted" else "Calendar permissions not granted",
            permissions = mapOf(
                "android.permission.READ_CALENDAR" to canReadCal,
                "android.permission.WRITE_CALENDAR" to canWriteCal,
            ),
        )

        val canContacts = service.checkSelfPermission(android.Manifest.permission.READ_CONTACTS) == android.content.pm.PackageManager.PERMISSION_GRANTED
        statuses["android.contacts"] = DeviceCapabilityStatusDto(
            state = if (canContacts) "AVAILABLE" else "BLOCKED_PERMISSION",
            healthy = true,
            reason = if (canContacts) "Contacts permission granted" else "Contacts permission not granted",
            permissions = mapOf(
                "android.permission.READ_CONTACTS" to canContacts,
            ),
        )

        statuses["android.alarm"] = DeviceCapabilityStatusDto(
            state = "AVAILABLE",
            healthy = true,
            reason = "Aura offline cyber alarm scheduler is active",
            permissions = emptyMap(),
        )

        statuses["android.flashlight"] = DeviceCapabilityStatusDto(
            state = "AVAILABLE",
            healthy = true,
            reason = "CameraManager torch mode hardware control is available",
            permissions = emptyMap(),
        )

        statuses["android.device_health"] = DeviceCapabilityStatusDto(
            state = "AVAILABLE",
            healthy = true,
            reason = "On-device battery, RAM, and storage telemetry is available",
            permissions = emptyMap(),
        )

        val packageManager = service.packageManager
        val wifiFeature = packageManager.hasSystemFeature(PackageManager.FEATURE_WIFI)
        val wifiManager = service.getSystemService(android.net.wifi.WifiManager::class.java)
        val canReadWifi = service.checkSelfPermission(Manifest.permission.ACCESS_WIFI_STATE) ==
            PackageManager.PERMISSION_GRANTED
        val wifiState = when {
            !wifiFeature -> "HARDWARE_UNAVAILABLE"
            !canReadWifi -> "MISSING_PERMISSION"
            wifiManager == null -> "TEMPORARILY_UNAVAILABLE"
            else -> "AVAILABLE"
        }
        val wifiReason = when (wifiState) {
            "HARDWARE_UNAVAILABLE" -> "this device reports no Wi-Fi feature"
            "MISSING_PERMISSION" -> "ACCESS_WIFI_STATE is not granted"
            "TEMPORARILY_UNAVAILABLE" -> "WifiManager is unavailable"
            else -> "Wi-Fi state can be observed"
        }
        statuses["android.wifi_state"] = DeviceCapabilityStatusDto(
            state = wifiState,
            healthy = wifiState == "AVAILABLE",
            reason = wifiReason,
            permissions = mapOf(Manifest.permission.ACCESS_WIFI_STATE to canReadWifi),
        )
        statuses["android.wifi_request_enable"] = DeviceCapabilityStatusDto(
            state = if (wifiState == "AVAILABLE") "USER_MEDIATED" else wifiState,
            healthy = wifiState == "AVAILABLE",
            reason = if (wifiState == "AVAILABLE") {
                "Wi-Fi can only be enabled through Android's user-controlled system panel"
            } else wifiReason,
            permissions = mapOf(Manifest.permission.ACCESS_WIFI_STATE to canReadWifi),
            readiness = DeviceCapabilityReadinessDto(
                state = if (wifiState == "AVAILABLE") "USER_MEDIATED" else wifiState,
                reason = if (wifiState == "AVAILABLE") {
                    "the user must confirm the requested Wi-Fi change in Android system UI"
                } else wifiReason,
                executionMode = "USER_MEDIATED",
            ),
        )

        val bluetoothFeature = packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH)
        val bluetoothAdapter = service.getSystemService(BluetoothManager::class.java)?.adapter
        val canConnectBluetooth = Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
            service.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) ==
            PackageManager.PERMISSION_GRANTED
        val bluetoothState = when {
            !bluetoothFeature -> "HARDWARE_UNAVAILABLE"
            !canConnectBluetooth -> "MISSING_PERMISSION"
            bluetoothAdapter == null -> "TEMPORARILY_UNAVAILABLE"
            else -> "AVAILABLE"
        }
        val bluetoothReason = when (bluetoothState) {
            "HARDWARE_UNAVAILABLE" -> "this device reports no Bluetooth feature"
            "MISSING_PERMISSION" -> "BLUETOOTH_CONNECT is not granted"
            "TEMPORARILY_UNAVAILABLE" -> "BluetoothAdapter is unavailable"
            else -> "Bluetooth state can be observed"
        }
        val bluetoothPermissions = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            mapOf(Manifest.permission.BLUETOOTH_CONNECT to canConnectBluetooth)
        } else emptyMap()
        statuses["android.bluetooth_state"] = DeviceCapabilityStatusDto(
            state = bluetoothState,
            healthy = bluetoothState == "AVAILABLE",
            reason = bluetoothReason,
            permissions = bluetoothPermissions,
        )
        statuses["android.bluetooth_request_enable"] = DeviceCapabilityStatusDto(
            state = if (bluetoothState == "AVAILABLE") "USER_MEDIATED" else bluetoothState,
            healthy = bluetoothState == "AVAILABLE",
            reason = if (bluetoothState == "AVAILABLE") {
                "Android requires a user-controlled Bluetooth enable dialog"
            } else bluetoothReason,
            permissions = bluetoothPermissions,
            readiness = DeviceCapabilityReadinessDto(
                state = if (bluetoothState == "AVAILABLE") "USER_MEDIATED" else bluetoothState,
                reason = if (bluetoothState == "AVAILABLE") {
                    "the user must confirm the requested Bluetooth change in Android system UI"
                } else bluetoothReason,
                executionMode = "USER_MEDIATED",
            ),
        )

        val notificationManager = service.getSystemService(NotificationManager::class.java)
        val canPostNotifications = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            service.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        val notificationsEnabled = notificationManager?.areNotificationsEnabled()
        val notificationState = when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !canPostNotifications ->
                "MISSING_PERMISSION"
            notificationsEnabled == false -> "MISSING_SPECIAL_ACCESS"
            notificationsEnabled == null -> "TEMPORARILY_UNAVAILABLE"
            else -> "AVAILABLE"
        }
        statuses["android.notification_post"] = DeviceCapabilityStatusDto(
            state = notificationState,
            healthy = notificationState == "AVAILABLE",
            reason = when (notificationState) {
                "MISSING_PERMISSION" -> "POST_NOTIFICATIONS permission is not granted"
                "MISSING_SPECIAL_ACCESS" -> "Aura notifications are disabled in Android settings"
                "TEMPORARILY_UNAVAILABLE" -> "NotificationManager is unavailable"
                else -> "Aura notifications are available"
            },
            permissions = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                mapOf(Manifest.permission.POST_NOTIFICATIONS to canPostNotifications)
            } else emptyMap(),
        )
        val notificationAccess = com.aura.companion.notifications.NotificationReplyBridge.allowed(service)
        val listenerStatus = DeviceCapabilityStatusDto(
            state = if (notificationAccess) "AVAILABLE" else "BLOCKED_PERMISSION",
            healthy = true,
            reason = if (notificationAccess) "Notification content access explicitly enabled" else "Enable OS notification access and content sharing in Aura",
            permissions = mapOf("aura.permission.NOTIFICATION_ACCESS" to notificationAccess),
            readiness = DeviceCapabilityReadinessDto(
                state = if (notificationAccess) "AVAILABLE" else "MISSING_SPECIAL_ACCESS",
                reason = if (notificationAccess) "Notification listener connected" else "Notification content sharing is disabled or listener disconnected",
            ),
        )
        statuses["android.notification_observe"] = listenerStatus
        statuses["android.notification_reply_prepare"] = listenerStatus
        statuses["android.notification_reply_send"] = listenerStatus
        val documentPickerIntent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            type = "*/*"
            addCategory(Intent.CATEGORY_OPENABLE)
        }
        val canSelectResource = Build.VERSION.SDK_INT >= Build.VERSION_CODES.KITKAT &&
            documentPickerIntent.resolveActivity(service.packageManager) != null
        statuses["android.resource_select"] = DeviceCapabilityStatusDto(
            state = if (canSelectResource) "USER_MEDIATED" else "UNSUPPORTED_PLATFORM",
            healthy = canSelectResource,
            reason = if (canSelectResource) {
                "Android's Storage Access Framework requires an explicit user selection"
            } else "Android's Storage Access Framework is unavailable on this device",
            readiness = DeviceCapabilityReadinessDto(
                state = if (canSelectResource) "USER_MEDIATED" else "UNSUPPORTED_PLATFORM",
                reason = "only a user-selected content URI and its returned grant are available",
                executionMode = "USER_MEDIATED",
            ),
        )
        statuses["android.resource_selection"] = DeviceCapabilityStatusDto(
            state = "AVAILABLE",
            healthy = true,
            reason = "Aura can observe the latest user-selected content URI and grant metadata",
        )
        val canReadNetwork = service.checkSelfPermission(Manifest.permission.ACCESS_NETWORK_STATE) ==
            PackageManager.PERMISSION_GRANTED
        val connectivity = service.getSystemService(android.net.ConnectivityManager::class.java)
        statuses["android.network_state"] = DeviceCapabilityStatusDto(
            state = when {
                !canReadNetwork -> "MISSING_PERMISSION"
                connectivity == null -> "TEMPORARILY_UNAVAILABLE"
                else -> "AVAILABLE"
            },
            healthy = canReadNetwork && connectivity != null,
            reason = when {
                !canReadNetwork -> "ACCESS_NETWORK_STATE is not granted"
                connectivity == null -> "ConnectivityManager is unavailable"
                else -> "network connectivity can be observed"
            },
            permissions = mapOf(Manifest.permission.ACCESS_NETWORK_STATE to canReadNetwork),
        )
        val audioAvailable = service.getSystemService(android.media.AudioManager::class.java) != null
        statuses["android.audio_state"] = DeviceCapabilityStatusDto(
            state = if (audioAvailable) "AVAILABLE" else "TEMPORARILY_UNAVAILABLE",
            healthy = audioAvailable,
            reason = if (audioAvailable) "audio state is observed through AudioManager" else "AudioManager is unavailable",
        )

        return statuses
    }

    override fun deviceContext(): com.aura.companion.data.remote.DeviceCapabilityContextDto =
        DeviceCapabilityContextProbe.collect(
            service,
            accessibilityServiceConnected = AuraAccessibilityService.getInstance() === service,
        )

    companion object {
        const val TOOL_NOT_FOUND = "TOOL_NOT_FOUND"
        const val INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
        const val BLOCKED_PERMISSION = "BLOCKED_PERMISSION"
        const val CAPABILITY_UNHEALTHY = "CAPABILITY_UNHEALTHY"
        const val CAPABILITY_UNKNOWN = "CAPABILITY_UNKNOWN"
        const val CAPABILITY_UNAVAILABLE = "CAPABILITY_UNAVAILABLE"
        const val EXECUTION_FAILED = "EXECUTION_FAILED"
        const val ROOT_UNAVAILABLE = "ACCESSIBILITY_ROOT_UNAVAILABLE"
        const val NODE_NOT_FOUND = "NODE_NOT_FOUND"
        const val CAPTURE_UNAVAILABLE = "SCREEN_CAPTURE_UNAVAILABLE"
        const val BLOCKED = "BLOCKED_BY_SAFETY_GUARD"
        const val TIMEOUT = "TIMEOUT"

        /**
         * The capabilities a connected accessibility service reports
         * AVAILABLE unconditionally - everything whose only requirement
         * is a bound service. `android.screen_capture` is deliberately
         * absent: it is computed below from live support and the owner's
         * switch, not declared.
         *
         * Named rather than inlined so a JVM test can pin the invariant
         * that every capability [CAPABILITY_BY_TOOL] gates on is one this
         * device actually reports. A capability named in the gate but
         * missing here reads as "UNKNOWN" and refuses every call - a
         * silent, device-only failure this test catches offline.
         */
        internal val ACCESSIBILITY_CAPABILITIES = listOf(
            "android.foreground_app", "android.ui_tree", "android.ui_search",
            "android.tap", "android.long_press", "android.swipe",
            "android.text_input", "android.key_input", "android.back",
            "android.home", "android.app_launch", "android.wait_for",
            "android.verification", "android.app_inventory",
            "android.app_resolve", "android.app_info",
        )

        /** Capability IDs reported through runtime/API/permission-specific probes. */
        internal val DEVICE_READINESS_CAPABILITIES = listOf(
            "android.network_state", "android.wifi_state", "android.bluetooth_state",
            "android.audio_state", "android.wifi_request_enable",
            "android.bluetooth_request_enable", "android.notification_post",
            "android.notification_observe", "android.resource_select",
            "android.notification_reply_prepare", "android.notification_reply_send",
            "android.resource_selection",
        )

        internal val CAPABILITY_BY_TOOL = mapOf(
            "android.get_foreground_app" to "android.foreground_app",
            "android.get_ui_tree" to "android.ui_tree",
            "android.find_node" to "android.ui_search",
            "android.screenshot" to "android.screen_capture",
            "android.tap" to "android.tap",
            "android.long_press" to "android.long_press",
            "android.swipe" to "android.swipe",
            "android.type_text" to "android.text_input",
            "android.press_key" to "android.key_input",
            "android.back" to "android.back",
            "android.home" to "android.home",
            "android.launch_app" to "android.app_launch",
            "android.wait_for" to "android.wait_for",
            "android.verify" to "android.verification",
            "android.list_apps" to "android.app_inventory",
            "android.app_resolve" to "android.app_resolve",
            "android.app_info" to "android.app_info",
            "android.get_network_state" to "android.network_state",
            "android.get_wifi_state" to "android.wifi_state",
            "android.get_bluetooth_state" to "android.bluetooth_state",
            "android.get_audio_state" to "android.audio_state",
            "android.wifi.request_enable" to "android.wifi_request_enable",
            "android.bluetooth.request_enable" to "android.bluetooth_request_enable",
            "android.notification.post" to "android.notification_post",
            "android.notification.observe" to "android.notification_observe",
            "android.notification.prepare_reply" to "android.notification_reply_prepare",
            "android.notification.send_reply" to "android.notification_reply_send",
            "android.resource.select" to "android.resource_select",
            "android.resource.get_selected" to "android.resource_selection",
        )
    }

    /**
     * Validate, execute, observe. Never throws at the transport: every
     * failure - including a malformed directive - comes back as a
     * structured report so the reasoning layer can correct itself.
     *
     * The one exception is [CancellationException], which is rethrown:
     * swallowing it into a report would leave a cancelled run's coroutine
     * alive and answering, which is the orphaned-operation failure the
     * cancellation contract exists to prevent.
     */
    override suspend fun execute(
        directive: ToolCallDirective,
    ): ToolResultReport {
        if (directive.toolCallId.isNotEmpty()) {
            val cached = invocationLedger.get(directive.toolCallId)
            if (cached != null) {
                return cached
            }
        }

        // Phase 5: Personal Task Tools
        if (DeviceTaskToolCatalog.isTaskTool(directive.tool)) {
            val report = when (val validation = DeviceTaskToolCatalog.validate(directive)) {
                is DeviceToolCatalog.Validation.UnknownTool ->
                    failure(directive, TOOL_NOT_FOUND, "this device has no tool ${directive.tool}")
                is DeviceToolCatalog.Validation.BadArguments ->
                    failure(directive, INVALID_ARGUMENTS, validation.reason)
                is DeviceToolCatalog.Validation.Ok ->
                    taskDispatcher.execute(directive)
            }
            if (directive.toolCallId.isNotEmpty()) {
                invocationLedger.record(directive.toolCallId, report)
            }
            return report
        }

        val isContextFreeRead = directive.tool in setOf(
            "android.list_apps", "android.app_resolve", "android.app_info",
            "android.notification.observe", "android.resource.get_selected",
        )
        if (isContextFreeRead && directive.actionContext != null) {
            return failure(
                directive,
                INVALID_ARGUMENTS,
                "this observation or unavailable operation does not accept a device-action lifecycle context",
            )
        }

        if (requireActionLifecycleContext && directive.actionContext == null && !isContextFreeRead) {
            return failure(
                directive,
                "ACTION_LIFECYCLE_REQUIRED",
                "Android work requires a JEV-governed Device Action Lifecycle context",
            )
        }

        val capabilityId = CAPABILITY_BY_TOOL[directive.tool]
        if (capabilityId != null) {
            val status = capabilityStatus()[capabilityId]
            val state = status?.state ?: "UNKNOWN"
            val userMediatedAllowed = state == "USER_MEDIATED" && directive.tool in setOf(
                "android.wifi.request_enable",
                "android.bluetooth.request_enable",
                "android.resource.select",
            )
            if (state != "AVAILABLE" && !userMediatedAllowed) {
                val code = when (state) {
                    "BLOCKED_PERMISSION" -> BLOCKED_PERMISSION
                    "UNHEALTHY" -> CAPABILITY_UNHEALTHY
                    "UNKNOWN" -> CAPABILITY_UNKNOWN
                    else -> CAPABILITY_UNAVAILABLE
                }
                return failure(
                    directive,
                    code,
                    status?.reason
                        ?: "capability $capabilityId is not available",
                )
            }
        }

        val report = when (val validation = DeviceToolCatalog.validate(directive)) {
            is DeviceToolCatalog.Validation.UnknownTool ->
                failure(directive, TOOL_NOT_FOUND,
                    "this device has no tool ${directive.tool}")

            is DeviceToolCatalog.Validation.BadArguments ->
                failure(directive, INVALID_ARGUMENTS, validation.reason)

            is DeviceToolCatalog.Validation.Ok -> try {
                val admitted = admitLifecycle(directive)
                val executed = dispatch(directive)
                if (admitted == null) executed else recordLifecycleResult(directive, executed)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (rejected: DeviceActionRejectedException) {
                val snapshot = directive.actionContext?.logicalActionId
                    ?.let { actionLifecycle?.state(it)?.toSnapshot() }
                failure(directive, rejected.reason, rejected.message ?: rejected.reason)
                    .copy(actionLifecycle = snapshot)
            } catch (stale: StaleDeviceActionStateException) {
                val snapshot = directive.actionContext?.logicalActionId
                    ?.let { actionLifecycle?.state(it)?.toSnapshot() }
                failure(directive, "STALE_ACTION_STATE", stale.message ?: "action state is stale")
                    .copy(actionLifecycle = snapshot)
            } catch (missing: DeviceActionNotFoundException) {
                failure(directive, "ACTION_STATE_NOT_FOUND", missing.message ?: "action state is missing")
            } catch (error: Exception) {
                val snapshot = directive.actionContext?.logicalActionId
                    ?.let { actionLifecycle?.state(it)?.toSnapshot() }
                failure(directive, EXECUTION_FAILED,
                    error.message ?: "${directive.tool} failed")
                    .copy(actionLifecycle = snapshot)
            }
        }

        if (directive.toolCallId.isNotEmpty()) {
            invocationLedger.record(directive.toolCallId, report)
        }

        return report
    }

    /** Persist lifecycle admission and candidate identity before dispatch. */
    private fun admitLifecycle(directive: ToolCallDirective): DeviceActionState? {
        val context = directive.actionContext ?: return null
        val lifecycle = actionLifecycle
            ?: throw DeviceActionRejectedException("ACTION_LIFECYCLE_UNAVAILABLE")
        val logicalRunId = context.logicalRunId?.takeIf { it.isNotBlank() }
            ?: throw DeviceActionRejectedException("LOGICAL_RUN_ID_REQUIRED")
        val logicalActionId = context.logicalActionId?.takeIf { it.isNotBlank() }
            ?: throw DeviceActionRejectedException("LOGICAL_ACTION_ID_REQUIRED")
        if (directive.toolCallId.isBlank()) {
            throw DeviceActionRejectedException("TOOL_CALL_ID_REQUIRED")
        }
        if (context.candidates.isEmpty()) {
            throw DeviceActionRejectedException("CANDIDATE_SET_REQUIRED")
        }

        val candidates = context.candidates.map { candidate ->
            DeviceActionCandidate(
                candidateId = candidate.candidateId,
                tool = candidate.tool,
                canonicalArgs = candidate.canonicalArgs,
            )
        }
        val candidateSet = DeviceActionCandidateSet(context.candidateSetHash, candidates)
        if (candidateSet.computedHash() != context.candidateSetHash) {
            throw DeviceActionRejectedException("CANDIDATE_SET_HASH_MISMATCH")
        }

        var current = lifecycle.state(logicalActionId)
        if (current == null) {
            if (context.expectedStateVersion != 0L) {
                throw DeviceActionRejectedException("STALE_ACTION_STATE")
            }
            current = lifecycle.startAction(
                logicalRunId = logicalRunId,
                logicalActionId = logicalActionId,
                limits = DeviceActionLimits(
                    maxLogicalActionAttempts = 2,
                    maxRecoverySteps = 2,
                    maxObservations = 3,
                    maxToolInvocations = 8,
                ),
            )
        }
        if (current.logicalRunId != logicalRunId) {
            throw DeviceActionRejectedException("LOGICAL_ACTION_IDENTITY_MISMATCH")
        }

        val binding = lifecycle.registerCandidateSet(
            logicalActionId = logicalActionId,
            expectedStateVersion = context.expectedStateVersion,
            stepKind = context.kind,
            recoveryStepId = context.recoveryStepId,
            countsAsObservation = context.countsAsObservation,
            candidateSet = candidateSet,
        )
        val invocationId = directive.invocationId.ifBlank { UUID.randomUUID().toString() }
        return lifecycle.beginInvocation(
            DeviceActionDispatch(
                logicalRunId = logicalRunId,
                logicalActionId = logicalActionId,
                kind = context.kind,
                toolCallId = directive.toolCallId,
                invocationId = invocationId,
                recoveryStepId = context.recoveryStepId,
                candidateSetHash = binding.candidateSetHash,
                candidateId = context.candidateId,
                tool = directive.tool,
                expectedStateVersion = binding.preparedStateVersion,
                canonicalArgs = directive.arguments,
                countsAsObservation = context.countsAsObservation,
            ),
        )
    }

    /** Record the device report, then persist only the verifier's explicit verdict. */
    private fun recordLifecycleResult(
        directive: ToolCallDirective,
        report: ToolResultReport,
    ): ToolResultReport {
        val context = directive.actionContext ?: return report
        val lifecycle = actionLifecycle
            ?: throw DeviceActionRejectedException("ACTION_LIFECYCLE_UNAVAILABLE")
        val logicalActionId = context.logicalActionId
            ?: throw DeviceActionRejectedException("LOGICAL_ACTION_ID_REQUIRED")
        val logicalRunId = context.logicalRunId
            ?: throw DeviceActionRejectedException("LOGICAL_RUN_ID_REQUIRED")
        val invocationId = directive.invocationId.ifBlank {
            throw DeviceActionRejectedException("INVOCATION_ID_REQUIRED")
        }
        val code = report.error?.code.orEmpty()
        val prior = lifecycle.state(logicalActionId)
            ?: throw DeviceActionNotFoundException(logicalActionId)
        val outcome = when {
            context.kind == DeviceActionStepKind.OBSERVATION && report.ok &&
                !report.observationId.isNullOrBlank() -> DeviceActionOutcome.OBSERVATION_COMPLETED
            context.kind == DeviceActionStepKind.OBSERVATION && prior.outcomeReconciliationRequired ->
                DeviceActionOutcome.OUTCOME_UNKNOWN
            report.ok -> DeviceActionOutcome.EXECUTION_SUCCEEDED
            code == "NODE_NOT_FOUND" -> DeviceActionOutcome.NODE_NOT_FOUND
            else -> DeviceActionOutcome.OUTCOME_UNKNOWN
        }
        var state = lifecycle.recordResult(
            DeviceActionResult(
                logicalRunId = logicalRunId,
                logicalActionId = logicalActionId,
                recoveryStepId = context.recoveryStepId,
                toolCallId = directive.toolCallId,
                invocationId = invocationId,
                candidateSetHash = context.candidateSetHash,
                candidateId = context.candidateId,
                canonicalArgsSha256 = context.canonicalArgsSha256,
                outcome = outcome,
                observationId = report.observationId,
            ),
        )

        val verified = report.postcondition?.get("verified")?.let { (it as? JsonPrimitive)?.booleanOrNull }
        val observationId = report.observationId?.takeIf { it.isNotBlank() }
        if (context.kind == DeviceActionStepKind.ACTION && outcome == DeviceActionOutcome.EXECUTION_SUCCEEDED &&
            verified != null && observationId != null
        ) {
            state = lifecycle.recordVerification(
                logicalActionId,
                invocationId,
                if (verified) DeviceActionVerification.VERIFIED else DeviceActionVerification.NOT_VERIFIED,
                observationId,
            )
        } else if (context.kind == DeviceActionStepKind.OBSERVATION && state.outcomeReconciliationRequired &&
            verified != null && observationId != null
        ) {
            val unresolved = state.invocations.lastOrNull {
                it.kind == DeviceActionStepKind.ACTION &&
                    it.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN
            }
            if (unresolved != null) {
                state = lifecycle.recordVerification(
                    logicalActionId,
                    unresolved.invocationId,
                    if (verified) DeviceActionVerification.VERIFIED else DeviceActionVerification.NOT_VERIFIED,
                    observationId,
                )
            }
        }
        return report.copy(actionLifecycle = state.toSnapshot())
    }

    // ------------------------------------------------------------------
    // Dispatch table
    // ------------------------------------------------------------------

    private suspend fun dispatch(
        directive: ToolCallDirective,
    ): ToolResultReport = when (directive.tool) {
        "android.get_foreground_app" -> getForegroundApp(directive)
        "android.get_ui_tree" -> getUITree(directive)
        "android.find_node" -> findNode(directive)
        "android.screenshot" -> screenshot(directive)
        "android.tap", "android.long_press",
        "android.swipe", "android.type_text",
        "android.press_key", "android.back", "android.home",
        "android.launch_app" -> mutate(directive)
        "android.wait_for" -> waitFor(directive)
        "android.verify" -> verify(directive)
        "android.list_apps" -> listApps(directive)
        "android.app_resolve" -> appReference(directive, "app_resolution")
        "android.app_info" -> appReference(directive, "app_info")
        "android.wifi.request_enable" -> requestWifiEnable(directive)
        "android.bluetooth.request_enable" -> requestBluetoothEnable(directive)
        "android.notification.post" -> postNotification(directive)
        "android.notification.observe" -> observeMessageNotifications(directive)
        "android.resource.select" -> requestResourceSelect(directive)
        "android.resource.get_selected" -> selectedResource(directive)
        else -> failure(directive, TOOL_NOT_FOUND,
            "declared but not executable: ${directive.tool}")
    }

    // ------------------------------------------------------------------
    // Report builders
    // ------------------------------------------------------------------

    /**
     * One observation, identified and timestamped at capture.
     *
     * `contentHash` defaults to a hash of the payload so that every
     * observation carries one: a caller comparing two reports can always
     * decide whether the device looked at the same thing twice, even for
     * kinds with no natural fingerprint of their own.
     */
    private fun observation(
        kind: String,
        data: JsonObject,
        contentHash: String = "",
    ): ObservationPayload = ObservationPayload(
        observationId = ObservationIds.newObservationId(),
        kind = kind,
        source = "android_device",
        observedAt = ObservationIds.nowEpochSeconds(),
        contentHash = contentHash.ifEmpty {
            ObservationIds.hashOf(data.toString())
        },
        data = data,
    )

    private fun success(
        directive: ToolCallDirective,
        result: JsonObject,
        observation: ObservationPayload,
        postcondition: JsonObject? = null,
    ): ToolResultReport = ToolResultReport(
        toolCallId = directive.toolCallId,
        tool = directive.tool,
        arguments = directive.arguments,
        ok = true,
        result = result,
        postcondition = postcondition,
        observationId = observation.observationId,
        observation = observation,
    )

    private fun failure(
        directive: ToolCallDirective,
        code: String,
        message: String,
        observation: ObservationPayload? = null,
    ): ToolResultReport = ToolResultReport(
        toolCallId = directive.toolCallId,
        tool = directive.tool,
        arguments = directive.arguments,
        ok = false,
        error = ToolError(code = code, message = message),
        observationId = observation?.observationId,
        observation = observation,
    )

    // ------------------------------------------------------------------
    // Reads
    // ------------------------------------------------------------------

    /** PART 6: metadata only, never pixels, never cached. */
    private fun getForegroundApp(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val app = AuraAccessibilityService.currentForegroundApp()
            ?: return failure(directive, CAPABILITY_UNAVAILABLE,
                "no active window; accessibility state unavailable")

        val data = buildJsonObject {
            put("package", app.packageName)
            put("label", app.label)
            put("activity", app.activity ?: "")
        }

        return success(
            directive,
            result = data,
            observation = observation("foreground_app", data),
        )
    }

    /**
     * A fresh serialization of the live tree, or null with the honest
     * ROOT_UNAVAILABLE failure. Shared by tree/find/wait/verify so all
     * four read exactly the same current state.
     */
    private data class FreshTree(
        val nodes: Map<String, AccessibilityNode>,
        val nodeCount: Int,
        val contentHash: String,
    )

    private fun freshTree(): FreshTree? {
        val root = service.rootInActiveWindow ?: return null

        val nodeMap = mutableMapOf<String, AccessibilityNodeInfo>()
        val nodes = AccessibilityNodeSerializer.serialize(root, nodeMap)

        nodeMap.values.forEach { it.recycle() }
        root.recycle()

        return FreshTree(
            nodes = nodes,
            nodeCount = nodes.size,
            contentHash = ObservationIds.hashOf(
                nodes.entries.sortedBy { it.key }
                    .joinToString("|") { (id, node) ->
                        "$id:${node.text}:${node.contentDescription}:" +
                            "${node.bounds}"
                    }
            ),
        )
    }

    /** The observation metadata a tree read carries (PART 7). */
    private fun treeObservation(tree: FreshTree): ObservationPayload =
        observation(
            kind = "accessibility_tree",
            data = buildJsonObject {
                put("node_count", tree.nodeCount)
                put("content_hash", tree.contentHash)
                put("package",
                    AuraAccessibilityService.currentForegroundApp()
                        ?.packageName ?: "")
            },
            contentHash = tree.contentHash,
        )

    private fun textsOf(nodes: Map<String, AccessibilityNode>): Set<String> =
        nodes.values.flatMap { listOfNotNull(it.text, it.contentDescription) }
            .filter { it.isNotBlank() }.toSet()

    /** PART 7: a real hierarchy, or an honest root-unavailable. */
    private fun getUITree(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val tree = freshTree()
            ?: return failure(directive, ROOT_UNAVAILABLE,
                "no active accessibility root right now")

        val observed = treeObservation(tree)

        return success(
            directive,
            result = buildJsonObject {
                put("node_count", tree.nodeCount)
                put("content_hash", tree.contentHash)
                put("nodes", Json.encodeToJsonElement(tree.nodes))
            },
            observation = observed,
        )
    }

    /**
     * PART 8: matched against one FRESH serialization, never an old one.
     *
     * Text, content description, class name and the stable node id are
     * all matched, because the reasoning layer names a target however it
     * saw it in the last tree - and a find that understood only one of
     * those would fail on a perfectly good reference.
     */
    private fun findNode(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val needle = directive.arguments.stringArg("text")
            ?: return failure(directive, INVALID_ARGUMENTS,
                "find_node needs text")

        val tree = freshTree()
            ?: return failure(directive, ROOT_UNAVAILABLE,
                "no active accessibility root right now")

        val observed = treeObservation(tree)

        val match = tree.nodes.entries.firstOrNull { (id, node) ->
            id.equals(needle, ignoreCase = true) ||
                node.text?.contains(needle, ignoreCase = true) == true ||
                node.contentDescription?.contains(
                    needle, ignoreCase = true
                ) == true ||
                node.className?.contains(needle, ignoreCase = true) == true
        }

        if (match == null) {
            // The observation rides along on the failure too: "searched
            // this exact tree and it was not there" is a different claim
            // from "could not look", and only the payload can tell them
            // apart afterwards.
            return failure(directive, NODE_NOT_FOUND,
                "no visible node matching '$needle'",
                observation = observed)
        }

        val node = match.value

        return success(
            directive,
            result = buildJsonObject {
                // A node reference is only meaningful together with the
                // observation that produced it - ids are per-serialization,
                // so a caller holding one from an older tree has to be
                // able to notice that.
                put("node_id", match.key)
                put("observation_id", observed.observationId)
                put("text", node.text ?: "")
                put("content_description", node.contentDescription ?: "")
                put("class_name", node.className ?: "")
                put("clickable", node.clickable)
                put("editable", node.editable)
                put("scrollable", node.scrollable)
                put("bounds", node.bounds.joinToString(","))
            },
            observation = observed,
        )
    }

    /**
     * PART 12: pixels behind the existing capture infrastructure and its
     * gates; an explicit structured error rather than a fabricated frame
     * when capture is switched off, unsupported or fails.
     */
    private suspend fun screenshot(
        directive: ToolCallDirective,
    ): ToolResultReport {

        // The owner's switch is checked first and separately from the
        // capability: "you turned this off" and "this phone cannot" are
        // different answers, and the switch stays authoritative over any
        // tool call.
        if (!service.screenshotToolAllowed()) {
            return failure(directive, CAPTURE_UNAVAILABLE,
                "screenshots are switched off in Aura's settings")
        }

        val capture = AccessibilityScreenshotCapture(service)

        if (!capture.isSupported) {
            return failure(directive, CAPABILITY_UNAVAILABLE,
                "this Android version cannot take screenshots")
        }

        val bytes = capture.capture()
            ?: return failure(directive, CAPTURE_UNAVAILABLE,
                "the framework refused or failed the capture")

        if (bytes.isEmpty()) {
            return failure(directive, CAPTURE_UNAVAILABLE,
                "the capture produced no pixels")
        }

        // Bounds only: decoding the whole frame to read two integers
        // would allocate a full-screen bitmap for nothing.
        val bounds = BitmapFactory.Options().apply {
            inJustDecodeBounds = true
        }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)

        // Hashed over every byte, not a prefix: two JPEGs of different
        // screens share their header, so a prefix hash would call two
        // different frames identical - the precise mistake a freshness
        // check exists to catch.
        val contentHash = ObservationIds.hashOfBytes(bytes)

        val data = buildJsonObject {
            put("format", "jpeg")
            put("size_bytes", bytes.size)
            put("width", bounds.outWidth)
            put("height", bounds.outHeight)
            put("content_hash", contentHash)
        }

        return success(
            directive,
            result = buildJsonObject {
                put("captured", true)
                put("format", "jpeg")
                put("size_bytes", bytes.size)
                put("width", bounds.outWidth)
                put("height", bounds.outHeight)
                put("content_hash", contentHash)
            },
            observation = observation("screenshot", data, contentHash),
        )
    }

    // ------------------------------------------------------------------
    // Mutations - through the service's proven execution primitive, so
    // SafetyGuard and settle verification behave exactly as before.
    // ------------------------------------------------------------------

    private suspend fun mutate(
        directive: ToolCallDirective,
    ): ToolResultReport {
        if (directive.tool == "android.launch_app") {
            val packageName = directive.arguments.stringArg("package")?.trim()
                ?.takeIf { it.isNotEmpty() }
                ?: return failure(directive, INVALID_ARGUMENTS,
                    "android.launch_app requires a stable package identity")
            val entries = AppInventory.collect(PlatformPackageSource(service.packageManager))
            val target = entries.firstOrNull { it.packageName == packageName }
                ?: return failure(
                    directive,
                    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) "APP_NOT_FOUND"
                    else "APP_NOT_FOUND_IN_VISIBLE_INVENTORY",
                    "the package is not present in the current PackageManager-visible inventory",
                )
            if (target.enabled == false) {
                return failure(directive, "APP_DISABLED", "the target application is disabled")
            }
            if (target.enabled == null) {
                return failure(directive, "APP_METADATA_UNAVAILABLE",
                    "PackageManager did not provide enabled state for the target application")
            }
            if (!target.launchable) {
                return failure(directive, "APP_NOT_LAUNCHABLE",
                    "the target application has no visible launcher entry point")
            }
        }

        val action = directive.toAgentAction()
            ?: return failure(directive, CAPABILITY_UNAVAILABLE,
                "${directive.tool} is not executable on this device")

        val before = freshTree()

        if (before == null && action.action != "open_app" &&
            action.action != "back" && action.action != "home"
        ) {
            return failure(directive, ROOT_UNAVAILABLE,
                "no active accessibility root right now")
        }

        val outcome = service.executeActionForProtocol(
            action, before?.nodes ?: emptyMap(),
            lifecycleGoverned = directive.actionContext != null,
        )

        // PART 10: a FRESH look after the mutation, every time. The
        // observation describes the screen the action left behind, which
        // is the only evidence the runtime can check a postcondition
        // against - and it is captured after execution, so it cannot be
        // the pre-action screen wearing a new id.
        val after = freshTree()
        val app = AuraAccessibilityService.currentForegroundApp()

        val observed = observation(
            kind = "post_action",
            data = buildJsonObject {
                put("tool", directive.tool)
                put("package", app?.packageName ?: "")
                put("activity", app?.activity ?: "")
                put("node_count", after?.nodeCount ?: 0)
                put("content_hash", after?.contentHash ?: "")
                put("screen_changed",
                    before?.contentHash != after?.contentHash)
            },
            contentHash = after?.contentHash ?: "",
        )

        val result = buildJsonObject {
            put("action", directive.tool.removePrefix("android."))
            put("target", targetOf(action))
            put("package", app?.packageName ?: "")
        }

        return when (outcome) {
            AuraAccessibilityService.ExecutionResult.Blocked ->
                failure(directive, BLOCKED,
                    "blocked by this device's safety guard",
                    observation = observed)

            AuraAccessibilityService.ExecutionResult.Failed ->
                failure(directive, EXECUTION_FAILED,
                    "the action could not be performed",
                    observation = observed)

            AuraAccessibilityService.ExecutionResult.NodeNotFound ->
                failure(directive, "NODE_NOT_FOUND",
                    "the requested target was not present in the fresh UI observation",
                    observation = observed)

            AuraAccessibilityService.ExecutionResult.Verified ->
                success(
                    directive,
                    result = result,
                    observation = observed,
                    postcondition = buildJsonObject {
                        put("verified", true)
                        put("observation_id", observed.observationId)
                        put("package", app?.packageName ?: "")
                    },
                )

            AuraAccessibilityService.ExecutionResult.Unverified ->
                success(
                    directive,
                    result = result,
                    observation = observed,
                    postcondition = buildJsonObject {
                        put("verified", false)
                        put("observation_id", observed.observationId)
                        put("note", "executed; state change not observed")
                    },
                )
        }
    }

    /**
     * PART 12 / Phase 5A: the installed-app inventory.
     *
     * A read, so it carries an observation and NO postcondition: nothing
     * about the world changed, and inventing a `verified: true` here
     * would hand the response verifier confirmation of an action that
     * never happened. The observation is what makes an inventory answer
     * groundable - and it carries counts and a hash only, never the
     * package list, because the payload is the part that reaches
     * server-side traces.
     *
     * Enumeration lives in [AppInventory], behind [PackageSource], so
     * every rule about it is covered by a JVM test with no handset.
     * Nothing is cached: each call re-enumerates and stamps its own
     * `observed_at`, which is the only way a stale list cannot be served
     * as current state.
     */
    private fun listApps(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val entries = AppInventory.collect(
            PlatformPackageSource(service.packageManager),
        )
        // Android 11 introduced package-visibility filtering. Without the
        // policy-sensitive QUERY_ALL_PACKAGES permission, PackageManager can
        // only report packages visible to Aura, so do not claim completeness.
        val visibilityComplete = Build.VERSION.SDK_INT < Build.VERSION_CODES.R

        val observedAt = ObservationIds.nowEpochSeconds()

        return success(
            directive,
            result = AppInventory.result(
                entries = entries,
                deviceId = service.currentDeviceId(),
                observedAt = observedAt,
                visibilityComplete = visibilityComplete,
            ),
            observation = observation(
                kind = AppInventory.KIND,
                data = AppInventory.observationData(entries, visibilityComplete),
                contentHash = AppInventory.contentHash(entries),
            ),
        )
    }

    /** Fresh inventory-backed identity lookup; never creates action lifecycle state. */
    private fun appReference(
        directive: ToolCallDirective,
        observationKind: String,
    ): ToolResultReport {
        val reference = directive.arguments.stringArg("reference")?.trim()
            ?.takeIf { it.isNotEmpty() }
            ?: return failure(directive, INVALID_ARGUMENTS,
                "${directive.tool} requires a non-empty app reference")
        val entries = AppInventory.collect(PlatformPackageSource(service.packageManager))
        val visibilityComplete = Build.VERSION.SDK_INT < Build.VERSION_CODES.R
        val resolution = AppInventory.resolveReference(entries, reference, visibilityComplete)
        val observedAt = ObservationIds.nowEpochSeconds()
        return success(
            directive,
            result = AppInventory.appReferenceResult(
                reference = reference,
                resolution = resolution,
                deviceId = service.currentDeviceId(),
                observedAt = observedAt,
                visibilityComplete = visibilityComplete,
            ),
            observation = observation(
                kind = observationKind,
                data = AppInventory.appReferenceObservationData(resolution, visibilityComplete),
                contentHash = AppInventory.referenceContentHash(resolution, reference),
            ),
        )
    }

    /** Opens the platform picker; the returned URI grant is observed separately. */
    private fun requestResourceSelect(directive: ToolCallDirective): ToolResultReport = try {
        service.startActivity(
            Intent(service, ResourcePickerActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        )
        val data = buildJsonObject {
            put("status", "USER_ACTION_REQUIRED")
            put("user_action_required", true)
            put("resource_selected", false)
            put("scope", "one user-selected content URI")
            put("write_access_requested", false)
        }
        success(directive, data, observation("resource_selection_request", data))
    } catch (error: SecurityException) {
        failure(directive, BLOCKED_PERMISSION, error.message ?: "the document picker could not be opened")
    } catch (error: Exception) {
        failure(directive, CAPABILITY_UNAVAILABLE, error.message ?: "the document picker is unavailable")
    }

    /** Returns only the explicit grant descriptor, never file contents or a path. */
    private fun selectedResource(directive: ToolCallDirective): ToolResultReport {
        val selected = UserSelectedResourceStore(service).get()
        val resource = selected?.let {
            Json { encodeDefaults = true }.encodeToJsonElement(it)
        } ?: JsonNull
        val data = buildJsonObject {
            put("status", if (selected == null) "NOT_SELECTED" else "SELECTED")
            put("resource", resource)
        }
        return success(
            directive,
            data,
            observation("user_selected_resource", data),
        )
    }

    private fun requestWifiEnable(directive: ToolCallDirective): ToolResultReport {
        return try {
        val wifi = service.getSystemService(android.net.wifi.WifiManager::class.java)
            ?: return failure(directive, CAPABILITY_UNAVAILABLE, "WifiManager is unavailable")
        @Suppress("DEPRECATION")
        val alreadyEnabled = wifi.isWifiEnabled
        if (alreadyEnabled) {
            val data = buildJsonObject {
                put("status", "ALREADY_ENABLED")
                put("enabled", true)
                put("user_action_required", false)
                put("source", "WifiManager")
            }
            return success(
                directive, data, observation("wifi_enable_request", data),
                buildJsonObject { put("verified", true); put("enabled", true) },
            )
        }
        val intent = Intent(
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                Settings.Panel.ACTION_WIFI
            } else {
                Settings.ACTION_WIFI_SETTINGS
            },
        ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        service.startActivity(intent)
        val data = buildJsonObject {
            put("status", "USER_ACTION_REQUIRED")
            put("enabled", false)
            put("user_action_required", true)
            put("system_flow", if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                "Settings.Panel.ACTION_WIFI"
            } else {
                "Settings.ACTION_WIFI_SETTINGS"
            })
            put("source", "Android system UI request")
        }
        success(directive, data, observation("wifi_enable_request", data))
        } catch (error: SecurityException) {
        failure(directive, BLOCKED_PERMISSION, error.message ?: "Wi-Fi state access is blocked")
        } catch (error: Exception) {
        failure(directive, CAPABILITY_UNAVAILABLE, error.message ?: "Android Wi-Fi settings flow is unavailable")
        }
    }

    private fun requestBluetoothEnable(directive: ToolCallDirective): ToolResultReport {
        return try {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            service.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED
        ) return failure(directive, BLOCKED_PERMISSION, "BLUETOOTH_CONNECT permission is not granted")
        val adapter = service.getSystemService(BluetoothManager::class.java)?.adapter
            ?: return failure(directive, CAPABILITY_UNAVAILABLE, "Bluetooth hardware is unavailable")
        if (adapter.isEnabled) {
            val data = buildJsonObject {
                put("status", "ALREADY_ENABLED")
                put("enabled", true)
                put("user_action_required", false)
                put("source", "BluetoothAdapter")
            }
            return success(
                directive, data, observation("bluetooth_enable_request", data),
                buildJsonObject { put("verified", true); put("enabled", true) },
            )
        }
        val intent = Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        service.startActivity(intent)
        val data = buildJsonObject {
            put("status", "USER_ACTION_REQUIRED")
            put("enabled", false)
            put("user_action_required", true)
            put("system_flow", BluetoothAdapter.ACTION_REQUEST_ENABLE)
            put("source", "Android system UI request")
        }
        success(directive, data, observation("bluetooth_enable_request", data))
        } catch (error: SecurityException) {
        failure(directive, BLOCKED_PERMISSION, error.message ?: "Bluetooth access is blocked")
        } catch (error: Exception) {
        failure(directive, CAPABILITY_UNAVAILABLE, error.message ?: "Android Bluetooth enable flow is unavailable")
        }
    }

    private fun postNotification(directive: ToolCallDirective): ToolResultReport {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            service.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return failure(directive, BLOCKED_PERMISSION, "POST_NOTIFICATIONS permission is not granted")
        val title = directive.arguments.stringArg("title")?.trim().orEmpty()
        val body = directive.arguments.stringArg("body")?.trim().orEmpty()
        if (title.isEmpty() || body.isEmpty()) {
            return failure(directive, INVALID_ARGUMENTS, "notification title and body must be non-empty")
        }
        val manager = service.getSystemService(NotificationManager::class.java)
            ?: return failure(directive, CAPABILITY_UNAVAILABLE, "NotificationManager is unavailable")
        if (!manager.areNotificationsEnabled()) {
            return failure(directive, "MISSING_SPECIAL_ACCESS", "Aura notifications are disabled in Android settings")
        }
        val channelId = "aura_user_notifications"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            manager.getNotificationChannel(channelId) == null
        ) {
            manager.createNotificationChannel(
                NotificationChannel(channelId, "Aura notifications", NotificationManager.IMPORTANCE_DEFAULT),
            )
        }
        val tag = "aura:" + directive.toolCallId.ifBlank { UUID.randomUUID().toString() }
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(service, channelId)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(service)
        }
        manager.notify(
            tag,
            1,
            builder.setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(body)
                .setAutoCancel(true)
                .build(),
        )
        val verified = Build.VERSION.SDK_INT >= Build.VERSION_CODES.M &&
            manager.activeNotifications.any { it.tag == tag && it.id == 1 }
        val data = buildJsonObject {
            put("status", if (verified) "POSTED" else "POSTED_UNVERIFIED")
            put("verified", verified)
            put("title", title)
            put("source", "NotificationManager.activeNotifications")
        }
        val observed = observation("notification_post", data)
        return success(
            directive,
            data,
            observed,
            buildJsonObject {
                put("verified", verified)
                put("observation_id", observed.observationId)
            },
        )
    }

    private fun observeMessageNotifications(directive: ToolCallDirective): ToolResultReport = try {
        val data = com.aura.companion.notifications.NotificationReplyBridge.observe(service)
        success(directive, data, observation("message_notifications", data))
    } catch (_: SecurityException) {
        failure(directive, BLOCKED_PERMISSION, "Enable notification content access on the phone first")
    }

    private fun targetOf(action: AgentAction): String =
        action.nodeId ?: action.text ?: action.direction
            ?: action.packageName.orEmpty()

    /** PART 11: bounded polling over FRESH samples, never a fixed sleep. */
    private suspend fun waitFor(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val arguments = directive.arguments

        val raw = arguments.stringArg("condition")

        val condition = WaitForConditions.parse(raw)
            ?: return failure(directive, INVALID_ARGUMENTS,
                "unrecognised condition: ${raw ?: ""}")

        // Bounded in both directions: a caller cannot ask for an
        // unbounded wait, and cannot ask for one so long that the
        // transport gives up before the device does.
        val timeoutMs = (arguments.longArg("timeout_ms") ?: DEFAULT_WAIT_MS)
            .coerceIn(MIN_WAIT_MS, MAX_WAIT_MS)

        val startedAt = System.currentTimeMillis()
        val deadline = startedAt + timeoutMs

        val previousActivity: String? =
            AuraAccessibilityService.currentForegroundApp()?.activity

        var polls = 0

        while (true) {
            polls++

            val app = AuraAccessibilityService.currentForegroundApp()
            val tree = freshTree()

            val met = WaitForConditions.evaluate(
                condition = condition,
                foregroundPackage = app?.packageName.orEmpty(),
                activity = app?.activity,
                nodeIds = tree?.nodes?.keys ?: emptySet(),
                texts = textsOf(tree?.nodes ?: emptyMap()),
                previousActivity = previousActivity,
            )

            val observed = observation(
                kind = "wait_for",
                data = buildJsonObject {
                    put("condition", raw ?: "")
                    put("met", met)
                    put("package", app?.packageName ?: "")
                    put("activity", app?.activity ?: "")
                    put("node_count", tree?.nodeCount ?: 0)
                    put("polls", polls)
                },
                contentHash = tree?.contentHash ?: "",
            )

            if (met) {
                return success(
                    directive,
                    result = buildJsonObject {
                        put("met", true)
                        put("condition", raw ?: "")
                        put("package", app?.packageName ?: "")
                        put("waited_ms", System.currentTimeMillis() - startedAt)
                    },
                    observation = observed,
                    postcondition = buildJsonObject {
                        put("verified", true)
                        put("observation_id", observed.observationId)
                    },
                )
            }

            if (System.currentTimeMillis() >= deadline) {
                return failure(directive, TIMEOUT,
                    "condition not met within ${timeoutMs}ms",
                    observation = observed)
            }

            kotlinx.coroutines.delay(POLL_INTERVAL_MS)
        }
    }

    private fun verify(
        directive: ToolCallDirective,
    ): ToolResultReport {
        val raw = directive.arguments.stringArg("check")

        val parsed = VerifyChecks.parse(raw)
            ?: return failure(directive, INVALID_ARGUMENTS,
                "verify needs check=package_is|text_visible|node_exists=<value>")

        val (kind, value) = parsed

        val app = AuraAccessibilityService.currentForegroundApp()
        val tree = freshTree()

        val met = VerifyChecks.evaluate(
            kind = kind,
            value = value,
            foregroundPackage = app?.packageName.orEmpty(),
            nodeIds = tree?.nodes?.keys ?: emptySet(),
            texts = textsOf(tree?.nodes ?: emptyMap()),
        )

        val observed = observation(
            kind = "verify",
            data = buildJsonObject {
                put("check", "$kind=$value")
                put("met", met)
                put("package", app?.packageName ?: "")
                put("node_count", tree?.nodeCount ?: 0)
            },
            contentHash = tree?.contentHash ?: "",
        )

        return success(
            directive,
            result = buildJsonObject {
                put("check", "$kind=$value")
                put("met", met)
            },
            observation = observed,
            postcondition = buildJsonObject {
                put("verified", met)
                put("check", "$kind=$value")
                put("observation_id", observed.observationId)
            },
        )
    }
}

private const val DEFAULT_WAIT_MS = 3_000L
private const val MIN_WAIT_MS = 100L
private const val MAX_WAIT_MS = 30_000L
private const val POLL_INTERVAL_MS = 150L

/**
 * One string argument, read as JSON rather than as text.
 *
 * `JsonElement.toString()` re-serializes - it hands back a quoted
 * `"Search"`, and hands back an escaped quote inside a value intact - so
 * trimming quotes off it only works until an argument contains one.
 * `contentOrNull` is the decoded value, and null for JSON null, which is
 * why a missing argument and an explicitly-null one behave alike here.
 */
internal fun JsonObject.stringArg(name: String): String? =
    (this[name] as? JsonPrimitive)?.contentOrNull
        ?.trim()?.takeIf { it.isNotEmpty() }

internal fun JsonObject.longArg(name: String): Long? =
    (this[name] as? JsonPrimitive)?.contentOrNull?.trim()?.toLongOrNull()

internal fun JsonObject.intArg(name: String): Int? =
    (this[name] as? JsonPrimitive)?.contentOrNull?.trim()?.toIntOrNull()

/**
 * Directive arguments as the executor's internal [AgentAction].
 *
 * `AgentAction` survives only as an execution primitive - the wire
 * protocol above it is [ToolCallDirective], and nothing parses model
 * prose to build one anymore. Null means no executable form exists
 * (e.g. press_key with an unsupported key name).
 */
fun ToolCallDirective.toAgentAction(): AgentAction? {
    val args = arguments

    return when (tool) {
        "android.tap" -> AgentAction(
            action = "click",
            nodeId = args.stringArg("node_id") ?: args.stringArg("text")?.takeIf { it.startsWith("node_") },
            text = args.stringArg("text"),
            x = args.intArg("x"),
            y = args.intArg("y"),
        )
        "android.long_press" -> AgentAction(
            action = "long_click",
            nodeId = args.stringArg("node_id") ?: args.stringArg("text")?.takeIf { it.startsWith("node_") },
            text = args.stringArg("text"),
            x = args.intArg("x"),
            y = args.intArg("y"),
            durationMs = args.longArg("duration_ms"),
        )
        "android.swipe" -> AgentAction(
            action = "scroll_screen",
            direction = args.stringArg("direction"),
            startX = args.intArg("start_x"),
            startY = args.intArg("start_y"),
            endX = args.intArg("end_x"),
            endY = args.intArg("end_y"),
            durationMs = args.longArg("duration_ms"),
        )
        "android.type_text" -> AgentAction(
            action = "input_text",
            nodeId = args.stringArg("node_id"),
            text = args.stringArg("text"),
        )
        "android.press_key" -> when (args.stringArg("key")?.lowercase()) {
            "enter", "search", "submit" -> AgentAction(action = "submit")
            "backspace", "delete", "clear" -> AgentAction(
                action = "clear_text",
                nodeId = args.stringArg("node_id"),
            )
            else -> null
        }
        "android.back" -> AgentAction(action = "back")
        "android.home" -> AgentAction(action = "home")
        "android.launch_app" -> {
            val stablePackage = args.stringArg("package")?.trim()
                ?.takeIf { it.isNotEmpty() }
            AgentAction(
                action = "open_app",
                packageName = stablePackage,
            )
        }
        else -> null
    }
}

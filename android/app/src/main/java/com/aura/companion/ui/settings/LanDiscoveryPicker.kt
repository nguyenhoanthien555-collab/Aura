package com.aura.companion.ui.settings

import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.aura.companion.data.remote.DiscoveredCore
import com.aura.companion.data.remote.LanDiscovery
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** Search only while visible; selection changes a draft, never sends a token. */
@Composable
fun LanDiscoveryPicker(onSelected: (String) -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val scope = rememberCoroutineScope()
    var job by remember { mutableStateOf<Job?>(null) }
    var scanning by remember { mutableStateOf(false) }
    var cores by remember { mutableStateOf(emptyList<DiscoveredCore>()) }
    var status by remember { mutableStateOf("") }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) job?.cancel()
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer); job?.cancel() }
    }
    Column {
        OutlinedButton(enabled = !scanning, onClick = {
            cores = emptyList()
            scanning = true
            status = "Searching this Wi-Fi network…"
            job = scope.launch {
                try {
                    withTimeoutOrNull(12_000) {
                        LanDiscovery(context).scan().collect { cores = it }
                    }
                    status = if (cores.isEmpty()) "No Aura Core found. Check Wi-Fi and Core discovery settings."
                        else "Choose your Core, then enter its token and test the connection."
                } catch (cancelled: kotlinx.coroutines.CancellationException) {
                    status = "Search stopped."
                    throw cancelled
                } catch (_: Exception) {
                    status = "Discovery unavailable. You can still enter the server address below."
                } finally { scanning = false }
            }
        }) { Text(if (scanning) "Searching…" else "Find Aura on Wi-Fi") }
        if (status.isNotEmpty()) Text(status)
        cores.forEach { core ->
            TextButton(onClick = {
                job?.cancel()
                onSelected(core.url)
                status = "Server address selected. Enter its access token before saving."
            }) { Text("${core.name} · ${core.url}") }
        }
    }
}

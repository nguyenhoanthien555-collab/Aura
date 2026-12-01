package com.aura.companion.data.remote

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Handler
import android.os.Looper
import java.io.IOException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow

data class DiscoveredCore(val name: String, val url: String)

/** Accept only the versioned, authenticated LAN protocol that Core advertises. */
fun discoveredCore(
    name: String,
    host: String,
    port: Int,
    attributes: Map<String, ByteArray>,
): DiscoveredCore? {
    if (port !in 1..65535 || name.isBlank() || name.length > 255) return null
    fun attribute(key: String) = attributes[key]?.toString(Charsets.UTF_8)
    if (attribute("version") != "1" || attribute("scheme") != "http" ||
        attribute("auth") != "bearer") return null
    val octets = host.split('.').map { it.toIntOrNull() ?: return null }
    if (octets.size != 4 || octets.any { it !in 0..255 }) return null
    val local = octets[0] == 10 ||
        (octets[0] == 172 && octets[1] in 16..31) ||
        (octets[0] == 192 && octets[1] == 168)
    if (!local) return null
    return DiscoveredCore(name, "http://${octets.joinToString(".")}:$port/")
}

/** Bounded by the caller; cancellation stops multicast and ignores late resolves.
 * Resolution is serialized because older Android NSD implementations reject
 * concurrent resolveService calls. No HTTP request or credential is sent here.
 */
class LanDiscovery(context: Context) {
    private val manager = context.applicationContext
        .getSystemService(Context.NSD_SERVICE) as NsdManager

    @Suppress("DEPRECATION")
    fun scan(): Flow<List<DiscoveredCore>> = callbackFlow {
        val handler = Handler(Looper.getMainLooper())
        val found = linkedMapOf<String, DiscoveredCore>()
        val known = mutableSetOf<String>()
        val pending = ArrayDeque<NsdServiceInfo>()
        var active = true
        var resolving = false
        fun emit() { trySend(found.values.toList()) }
        fun resolveNext() {
            if (!active || resolving || pending.isEmpty()) return
            val candidate = pending.removeFirst()
            resolving = true
            fun finished(info: NsdServiceInfo?) {
                handler.post {
                    if (!active) return@post
                    resolving = false
                    if (info != null && candidate.serviceName in known) {
                        discoveredCore(info.serviceName, info.host?.hostAddress ?: "",
                            info.port, info.attributes)?.let {
                            found[candidate.serviceName] = it
                            emit()
                        }
                    }
                    resolveNext()
                }
            }
            try {
                manager.resolveService(candidate, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(info: NsdServiceInfo, code: Int) = finished(null)
                    override fun onServiceResolved(info: NsdServiceInfo) = finished(info)
                })
            } catch (_: RuntimeException) { finished(null) }
        }
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(type: String) = Unit
            override fun onDiscoveryStopped(type: String) = Unit
            override fun onStartDiscoveryFailed(type: String, code: Int) {
                close(IOException("LAN discovery could not start ($code). Try again on Wi-Fi."))
            }
            override fun onStopDiscoveryFailed(type: String, code: Int) = Unit
            override fun onServiceFound(info: NsdServiceInfo) {
                handler.post {
                    if (active && info.serviceType.trimEnd('.') == "_aura-core._tcp" &&
                        known.size < 32 && known.add(info.serviceName)) {
                        pending.addLast(info)
                        resolveNext()
                    }
                }
            }
            override fun onServiceLost(info: NsdServiceInfo) {
                handler.post {
                    if (!active) return@post
                    known.remove(info.serviceName)
                    pending.removeAll { it.serviceName == info.serviceName }
                    found.remove(info.serviceName)
                    emit()
                }
            }
        }
        handler.post {
            if (active) {
                try { manager.discoverServices("_aura-core._tcp.", NsdManager.PROTOCOL_DNS_SD, listener) }
                catch (_: RuntimeException) { close(IOException("LAN discovery unavailable on this network.")) }
            }
        }
        awaitClose {
            handler.post {
                active = false
                pending.clear()
                try { manager.stopServiceDiscovery(listener) }
                catch (_: RuntimeException) { /* Start may have failed before registration. */ }
            }
        }
    }
}

package com.aura.companion.data.remote

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LanDiscoveryTest {
    private val attributes = mapOf("version" to "1", "scheme" to "http", "auth" to "bearer")
        .mapValues { it.value.toByteArray() }

    @Test fun `LAN addresses preserve advertised port`() {
        for (host in listOf("10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.1.5")) {
            assertEquals("http://$host:8123/", discoveredCore("Core", host, 8123, attributes)?.url)
        }
    }

    @Test fun `public loopback link local and invalid addresses are rejected`() {
        for (host in listOf("8.8.8.8", "127.0.0.1", "169.254.1.1", "172.32.0.1",
            "192.168.1.256", "192.168.1", "::1", "core.local", "192.168.1.1/path")) {
            assertNull(host, discoveredCore("Core", host, 8000, attributes))
        }
    }

    @Test fun `invalid ports and incompatible beacons are rejected`() {
        for (port in listOf(-1, 0, 65536)) {
            assertNull(discoveredCore("Core", "10.0.0.1", port, attributes))
        }
        for (key in attributes.keys) {
            assertNull(discoveredCore("Core", "10.0.0.1", 8000, attributes - key))
            assertNull(discoveredCore("Core", "10.0.0.1", 8000,
                attributes + (key to "unknown".toByteArray())))
        }
    }
}

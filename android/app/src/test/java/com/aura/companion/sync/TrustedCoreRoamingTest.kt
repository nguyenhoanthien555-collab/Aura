package com.aura.companion.sync
import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test

class TrustedCoreRoamingTest {
    private val primary=TrustedCoreProfile("primary","https://core.example/","primary-secret")
    private val fallback=TrustedCoreProfile("fallback","https://vpn.example/","fallback-secret")
    @Test fun `only an explicitly trusted matching Core can become active`()=runTest {
        val visited=mutableListOf<String>()
        val router=TrustedCoreRoaming { profile -> visited.add(profile.id);if(profile.id=="fallback")"core-1" else null }
        assertEquals(fallback,router.choose("core-1",listOf(primary,fallback)))
        assertEquals(listOf("primary","fallback"),visited)
    }
    @Test fun `a reachable wrong identity is rejected and primary recovers first`()=runTest {
        assertNull(TrustedCoreRoaming {"different-core"}.choose("core-1",listOf(primary,fallback)))
        assertEquals(primary,TrustedCoreRoaming {"core-1"}.choose("core-1",listOf(primary,fallback)))
    }
    @Test fun `unpaired plaintext credential URLs and discovery addresses are never probed`()=runTest {
        var probes=0
        val router=TrustedCoreRoaming {probes++;"core-1"}
        assertNull(router.choose("",listOf(primary)))
        assertNull(router.choose("core-1",listOf(primary.copy(url="http://192.168.1.2/"),
            fallback.copy(url="https://user:password@core.example/"))))
        assertEquals(0,probes)
        assertFalse(primary.toString().contains("primary-secret"))
    }
}

package com.aura.companion.alarm
import com.aura.companion.alarm.data.*
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MorningBriefingCacheTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun `fresh matching server cache restores text and audio`() {
        val cache=MorningBriefingCache(temporary.root,"alarm-1")
        cache.write(CachedMorningBriefing("Today briefing","https://core/",60_000),byteArrayOf(1,2,3))
        assertEquals("Today briefing",cache.read("https://core/",1000)?.text)
        assertArrayEquals(byteArrayOf(1,2,3),cache.audio.readBytes())
    }
    @Test fun `another server and expired audio never restore`() {
        val cache=MorningBriefingCache(temporary.root,"alarm-1")
        cache.write(CachedMorningBriefing("Today briefing","https://core/",60_000),byteArrayOf(1,2,3))
        assertNull(cache.read("https://another/",1000))
        assertNull(cache.read("https://core/",60_001))
    }
    @Test fun `partial audio replacement cannot play under old text metadata`() {
        val cache=MorningBriefingCache(temporary.root,"alarm-1")
        cache.write(CachedMorningBriefing("Old briefing","https://core/",60_000),byteArrayOf(1,2,3))
        cache.audio.writeBytes(byteArrayOf(4,5,6))
        assertNull(cache.read("https://core/",1000))
    }
    @Test fun `different alarms do not share cache files`() {
        val first=MorningBriefingCache(temporary.root,"alarm-1")
        val second=MorningBriefingCache(temporary.root,"alarm-2")
        first.write(CachedMorningBriefing("Today briefing","https://core/",60_000),byteArrayOf(1))
        assertNull(second.read("https://core/",1000))
    }
}

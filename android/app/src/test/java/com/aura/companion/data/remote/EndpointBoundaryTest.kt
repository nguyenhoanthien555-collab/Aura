package com.aura.companion.data.remote

import com.aura.companion.data.settings.FakeSettings
import java.io.IOException
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class EndpointBoundaryTest {
    @Test fun `redirected WebSocket handshake never reaches the second server`() = runBlocking {
        MockWebServer().use { source -> MockWebServer().use { destination ->
            source.start(); destination.start()
            source.enqueue(MockResponse().setResponseCode(302)
                .setHeader("Location", destination.url("capture")))
            destination.enqueue(MockResponse().setResponseCode(403))
            val settings = FakeSettings(source.url("/").toString(), "private-token")
            val events = withTimeout(3_000) { AuraStreamClient(settings).stream("hi", null).toList() }
            assertTrue(events.any { it is StreamEvent.Failed })
            val request = source.takeRequest()
            assertEquals("Bearer private-token", request.getHeader("Authorization"))
            assertFalse(request.path.orEmpty().contains("private-token"))
            assertEquals(0, destination.requestCount)
        } }
    }

    @Test fun `an empty saved token removes any stale Authorization header`() {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse())
            val settings = FakeSettings(server.url("/").toString(), "")
            val request = Request.Builder().url(server.url("api/health"))
                .header("Authorization", "Bearer obsolete-token").build()
            ApiFactory.client(settings).newCall(request).execute().close()
            assertNull(server.takeRequest().getHeader("Authorization"))
        }
    }

    @Test fun `a cached request never sends the new server token to the previous server`() {
        MockWebServer().use { old -> MockWebServer().use { current ->
            old.start(); current.start()
            old.enqueue(MockResponse().setBody("unused"))
            val settings = FakeSettings(old.url("/").toString(), "old-secret")
            val client = ApiFactory.client(settings)
            val stale = Request.Builder().url(old.url("api/health")).build()
            settings.current = settings.current.copy(
                serverUrl = current.url("/").toString(), authToken = "new-secret")
            try {
                client.newCall(stale).execute().close()
                fail("A request to the previous server must be refused")
            } catch (expected: IOException) {
                assertFalse(expected.message.orEmpty().contains("secret"))
            }
            assertEquals(0, old.requestCount)
            assertEquals(0, current.requestCount)
        } }
    }

    @Test fun `a redirected POST never forwards private content to a second server`() {
        MockWebServer().use { source -> MockWebServer().use { destination ->
            source.start(); destination.start()
            source.enqueue(MockResponse().setResponseCode(307)
                .setHeader("Location", destination.url("capture")))
            destination.enqueue(MockResponse().setBody("must not be reached"))
            val settings = FakeSettings(source.url("/").toString(), "private-token")
            val request = Request.Builder().url(source.url("api/chat"))
                .post("private-message".toRequestBody("text/plain".toMediaType())).build()
            ApiFactory.client(settings).newCall(request).execute().use {
                assertEquals(307, it.code)
            }
            assertEquals("Bearer private-token", source.takeRequest().getHeader("Authorization"))
            assertEquals(0, destination.requestCount)
        } }
    }

    @Test fun `changing the base path refuses requests to the old tenant`() {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse())
            val settings = FakeSettings(server.url("new/").toString(), "new-secret")
            val request = Request.Builder().url(server.url("old/api/chat")).build()
            try {
                ApiFactory.client(settings).newCall(request).execute().close()
                fail("Old base path must be refused")
            } catch (_: IOException) { }
            assertEquals(0, server.requestCount)
        }
    }

    @Test fun `a request queued before disconnect never sends its body`() {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse())
            val settings = FakeSettings(server.url("/").toString(), "private-token")
            val client = ApiFactory.client(settings)
            settings.current = settings.current.copy(serverUrl = "", authToken = "")
            try {
                client.newCall(Request.Builder().url(server.url("api/chat")).build()).execute().close()
                fail("Disconnected requests must be refused")
            } catch (_: IOException) { }
            assertEquals(0, server.requestCount)
        }
    }
}

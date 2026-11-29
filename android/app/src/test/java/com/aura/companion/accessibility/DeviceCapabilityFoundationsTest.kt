package com.aura.companion.accessibility

import com.aura.companion.data.remote.UserSelectedResourceDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceCapabilityFoundationsTest {
    @Test
    fun exactContactResolutionUsesNormalizedExactNamesAndKeepsDuplicateIdentitiesAmbiguous() {
        val matches = ExactContactResolution.matches(
            "  NGUYỄN   Minh  ",
            listOf(
                ExactContactResolution.Identity("1", "Nguyễn Minh"),
                ExactContactResolution.Identity("1", "Nguyễn Minh"),
                ExactContactResolution.Identity("2", "Nguyễn Minh"),
                ExactContactResolution.Identity("3", "Nguyễn Minh Anh"),
            ),
        )
        assertEquals(listOf("1", "2"), matches.map { it.id })
    }

    @Test
    fun exactContactResolutionDoesNotUseFuzzyMatches() {
        val matches = ExactContactResolution.matches(
            "Minh",
            listOf(ExactContactResolution.Identity("1", "Minh Anh")),
        )
        assertTrue(matches.isEmpty())
    }

    @Test
    fun selectedResourceRequiresContentUriAndExplicitGrant() {
        val resource = UserSelectedResourceDto(
            resourceUri = "content://provider/document/42",
            displayName = "report.pdf",
            mimeType = "application/pdf",
            readGranted = true,
            writeGranted = false,
            persistableGrant = true,
            selectedAtEpochMs = 1L,
        )
        assertTrue(resource.readGranted)
        assertFalse(resource.writeGranted)
        assertEquals("ACTION_OPEN_DOCUMENT", resource.authorizationSource)

        try {
            UserSelectedResourceDto(
                resourceUri = "C:/private/report.pdf",
                readGranted = true,
                writeGranted = false,
                persistableGrant = false,
                selectedAtEpochMs = 1L,
            )
            throw AssertionError("filesystem path was accepted as a SAF resource handle")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message.orEmpty().contains("content URI"))
        }
    }
}

package com.aura.companion.accessibility

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.os.Build
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Exercises inventory collection against this Android runtime's PackageManager. */
@RunWith(AndroidJUnit4::class)
class AppInventoryInstrumentedTest {

    @Test
    fun package_manager_inventory_preserves_identity_and_platform_metadata() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val packageManager = context.packageManager

        @Suppress("DEPRECATION")
        val installed = packageManager.getInstalledPackages(0)
        val ownPackage = installed.singleOrNull { it.packageName == context.packageName }
        assertNotNull("the running Aura package must be visible to itself", ownPackage)

        @Suppress("DEPRECATION")
        val launchablePackages = packageManager.queryIntentActivities(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER),
            0,
        ).mapNotNull { it.activityInfo?.packageName }.toSet()

        val entries = AppInventory.collect(PlatformPackageSource(packageManager))
        assertEquals(entries.map { it.packageName }.sorted(), entries.map { it.packageName })

        val aura = entries.single { it.packageName == context.packageName }
        val applicationInfo = requireNotNull(requireNotNull(ownPackage).applicationInfo)
        assertEquals(
            packageManager.getApplicationLabel(applicationInfo).toString(),
            aura.label,
        )
        assertEquals(applicationInfo.enabled, aura.enabled)
        assertEquals(ownPackage.versionName, aura.versionName)
        val systemFlags = ApplicationInfo.FLAG_SYSTEM or ApplicationInfo.FLAG_UPDATED_SYSTEM_APP
        assertEquals((applicationInfo.flags and systemFlags) != 0, aura.systemApp)
        assertEquals(context.packageName in launchablePackages, aura.launchable)
        assertTrue("Aura package identity must be its package name", aura.packageName.contains('.'))

        val payload = AppInventory.result(
            entries = entries,
            deviceId = "instrumented-device",
            observedAt = 1_800_000_000.0,
            visibilityComplete = Build.VERSION.SDK_INT < Build.VERSION_CODES.R,
        )
        assertEquals(entries.size, payload["count"]!!.jsonPrimitive.int)
        assertEquals(
            entries.size,
            payload["packages"]!!.jsonArray.size,
        )
        assertEquals(
            AppInventory.VISIBILITY_SCOPE,
            payload["package_visibility_scope"]!!.jsonPrimitive.content,
        )
        assertEquals(
            Build.VERSION.SDK_INT < Build.VERSION_CODES.R,
            payload["package_visibility_complete"]!!.jsonPrimitive.boolean,
        )
        val serializedAura = payload["packages"]!!.jsonArray
            .map { it.jsonObject }
            .single { it["package"]!!.jsonPrimitive.content == context.packageName }
        assertEquals(aura.label, serializedAura["label"]!!.jsonPrimitive.content)
        assertEquals(aura.launchable, serializedAura["launchable"]!!.jsonPrimitive.boolean)
    }
}

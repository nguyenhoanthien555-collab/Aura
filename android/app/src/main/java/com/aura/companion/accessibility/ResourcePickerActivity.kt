package com.aura.companion.accessibility

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import com.aura.companion.data.remote.UserSelectedResourceDto

/** Runs Android's SAF picker; Aura receives only the URI grants the user returns. */
class ResourcePickerActivity : ComponentActivity() {
    private val picker = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val returned = result.data
        val uri = returned?.data
        if (result.resultCode == Activity.RESULT_OK && uri != null) persistSelection(uri, returned.flags)
        finish()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState != null) return

        val request = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION,
            )
        }
        if (request.resolveActivity(packageManager) == null) {
            finish()
            return
        }
        picker.launch(request)
    }

    private fun persistSelection(uri: Uri, returnedFlags: Int) {
        if (uri.scheme != "content") return
        val read = (returnedFlags and Intent.FLAG_GRANT_READ_URI_PERMISSION) != 0
        val persistable = (returnedFlags and Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION) != 0
        if (!read || !persistable) return

        // Aura asks only for read access; never retain broader access even if a
        // provider unexpectedly includes a write bit in the result flags.
        val grantModes = Intent.FLAG_GRANT_READ_URI_PERMISSION
        val persisted = runCatching {
            contentResolver.takePersistableUriPermission(uri, grantModes)
        }.isSuccess
        if (!persisted) return

        val selected = UserSelectedResourceDto(
            resourceUri = uri.toString(),
            displayName = displayName(uri),
            mimeType = runCatching { contentResolver.getType(uri) }.getOrNull(),
            readGranted = read,
            writeGranted = false,
            persistableGrant = true,
            selectedAtEpochMs = System.currentTimeMillis(),
        )
        UserSelectedResourceStore(this).save(selected)
    }

    private fun displayName(uri: Uri): String? = runCatching {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (column >= 0) cursor.getString(column) else null
                } else null
            }
    }.getOrNull()
}

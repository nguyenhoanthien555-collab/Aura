package com.aura.companion.voice

import android.content.Context
import org.json.JSONObject
import org.vosk.Model
import java.io.File
import java.security.MessageDigest
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** Copies verified packaged weights only into its own versioned private directory. */
object VoskWakeModel {
    const val SHA256 = "efe5c8494212110471a79befc48c79da679e5b1fc52a4ffb500222ff86d622e5"
    fun load(context: Context): Model {
        val metadata = context.assets.open("wake-vn/model_manifest.json").bufferedReader().use { it.readText() }
        require(metadata.length < 64_000)
        val manifest = JSONObject(metadata)
        require(manifest.getString("archive_sha256") == SHA256)
        val root = File(context.filesDir, "aura-wake-vn-" + SHA256.take(16)).canonicalFile
        require(root.toPath().startsWith(context.filesDir.canonicalFile.toPath()))
        root.mkdirs()
        val entries = manifest.getJSONObject("files")
        require(entries.length() in 1..100)
        for (name in entries.keys()) {
            require(name.matches(Regex("[A-Za-z0-9_./-]+")) && ".." !in name)
            val target = File(root, name).canonicalFile
            require(target.toPath().startsWith(root.toPath()) && target != root)
            val entry = entries.getJSONObject(name)
            val size = entry.getLong("bytes"); require(size in 1..100_000_000)
            val expected = entry.getString("sha256")
            if (target.isFile && target.length() == size && digest(target) == expected) continue
            target.parentFile!!.mkdirs()
            val temporary = File.createTempFile("model-", ".part", target.parentFile)
            try {
                context.assets.open("wake-vn/$name").use { input -> temporary.outputStream().use { output ->
                    val buffer = ByteArray(256*1024); var total = 0L
                    while (true) {
                        val read = input.read(buffer); if (read < 0) break
                        total += read; require(total <= size); output.write(buffer, 0, read)
                    }
                    require(total == size)
                } }
                require(digest(temporary) == expected)
                // Only replace a generated model asset under the checked private root.
                Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            } finally { temporary.delete() }
        }
        return Model(root.absolutePath)
    }
    private fun digest(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(256*1024)
            while (true) { val read = input.read(buffer); if (read < 0) break; digest.update(buffer, 0, read) }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}

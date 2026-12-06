package com.aura.companion.data.chat

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import kotlin.math.min

/** Preset crop regions available in the pre-send image editor (Plan F4-02 / I03). */
enum class ImageCropMode(val label: String) {
    FULL("Toàn ảnh"),
    SQUARE_CENTER("Vuông 1:1"),
    TOP_HALF("Nửa trên"),
    BOTTOM_HALF("Nửa dưới"),
    CENTER_ZOOM("Phóng giữa"),
}

/**
 * Persistent local attachment store for multimodal chat (Plan F4 / §8.2, I01–I06).
 *
 * Guarantees:
 *  - Bounded decode (`inJustDecodeBounds` + `inSampleSize`) + EXIF orientation normalization.
 *  - Stores normalized JPEG (`<= 1280px`) and lightweight thumbnail (`<= 320px`) under
 *    `filesDir/attachments/<conversationId>/` with metadata in [ConversationStore].
 *  - Missing/deleted files on disk degrade gracefully (never crash on restart — I05).
 *  - Follow-up reference detection resolves ONLY the latest valid attachment in the active
 *    conversation when the user explicitly refers back to it (F4-05 / I06).
 */
class AttachmentStore(
    private val rootDir: File,
) {
    private val attachmentsRoot: File get() = File(rootDir, "attachments")

    fun saveJpegBytes(
        conversationId: String,
        messageId: String?,
        fullJpegBytes: ByteArray,
        thumbnailJpegBytes: ByteArray? = null,
        width: Int = 0,
        height: Int = 0,
        store: ConversationStore? = null,
        destinationKey: String? = null,
    ): LocalAttachmentRecord {
        val convDir = File(attachmentsRoot, sanitizeId(conversationId)).apply { mkdirs() }
        val id = UUID.randomUUID().toString()
        val fullFile = File(convDir, "$id.jpg")
        fullFile.writeBytes(fullJpegBytes)

        val thumbFile = if (thumbnailJpegBytes != null && thumbnailJpegBytes.isNotEmpty()) {
            File(convDir, "${id}_thumb.jpg").apply { writeBytes(thumbnailJpegBytes) }
        } else {
            null
        }

        val record = LocalAttachmentRecord(
            id = id,
            conversationId = conversationId,
            messageId = messageId,
            localPath = fullFile.absolutePath,
            thumbnailPath = thumbFile?.absolutePath,
            mimeType = "image/jpeg",
            width = width,
            height = height,
            sizeBytes = fullFile.length(),
            status = LocalAttachmentRecord.STATUS_LOCAL,
            destinationKey = destinationKey,
        )
        store?.saveAttachment(record)
        return record
    }

    /**
     * Persists a base64-encoded JPEG string directly (e.g. from Composer) onto disk and
     * registers metadata inside [store]. Pure-JVM compatible via java.util.Base64 fallback.
     */
    fun saveBase64Image(
        conversationId: String,
        messageId: String?,
        base64Jpeg: String,
        store: ConversationStore? = null,
        destinationKey: String? = null,
    ): LocalAttachmentRecord? {
        if (base64Jpeg.isBlank()) return null
        val bytes = decodeBase64Bytes(base64Jpeg) ?: return null
        return runCatching {
            saveJpegBytes(
                conversationId = conversationId,
                messageId = messageId,
                fullJpegBytes = bytes,
                thumbnailJpegBytes = null,
                store = store,
                destinationKey = destinationKey,
            )
        }.getOrNull()
    }

    fun existsOnDisk(record: LocalAttachmentRecord): Boolean {
        val file = File(record.localPath)
        return file.exists() && file.isFile && file.length() > 0L
    }

    /**
     * Reads base64 JPEG payload safely; returns null if missing/deleted (Plan I05).
     */
    fun readAttachmentBase64(record: LocalAttachmentRecord): String? {
        val file = File(record.localPath)
        if (!file.exists() || !file.isFile || file.length() <= 0L) return null
        return runCatching { encodeBase64Bytes(file.readBytes()) }.getOrNull()
    }

    /**
     * Loads thumbnail bytes (falling back to full file if no separate thumb), returning null if missing.
     */
    fun loadThumbnailBytes(record: LocalAttachmentRecord): ByteArray? {
        val candidate = record.thumbnailPath?.let(::File)?.takeIf { it.exists() && it.length() > 0L }
            ?: File(record.localPath).takeIf { it.exists() && it.length() > 0L }
            ?: return null
        return runCatching { candidate.readBytes() }.getOrNull()
    }

    /**
     * Cleans up files for deleted conversation attachments and removes empty directory (Plan H06).
     */
    fun deleteConversationFiles(conversationId: String, records: List<LocalAttachmentRecord> = emptyList()) {
        for (rec in records) {
            runCatching { File(rec.localPath).delete() }
            rec.thumbnailPath?.let { runCatching { File(it).delete() } }
        }
        val convDir = File(attachmentsRoot, sanitizeId(conversationId))
        if (convDir.exists() && convDir.isDirectory) {
            runCatching { convDir.deleteRecursively() }
        }
    }

    /**
     * Resolves the latest valid attachment in [conversationId] ONLY when [userText] explicitly
     * asks a follow-up referring to a previous image (Plan F4-05 / I06).
     */
    fun resolveFollowUpAttachment(
        userText: String,
        conversationId: String,
        store: ConversationStore,
        destinationKey: String,
    ): LocalAttachmentRecord? {
        if (!isFollowUpImageReference(userText)) return null
        val activeUserMessages = store.readMessages(conversationId)
            .filter { it.author == Author.USER && !it.failed }
            .mapTo(hashSetOf()) { it.id }
        val attachments = store.listAttachments(conversationId)
            .filter {
                it.status != LocalAttachmentRecord.STATUS_DELETED && it.destinationKey == destinationKey &&
                    it.messageId in activeUserMessages
            }
            .sortedByDescending { it.createdAt }
        return attachments.firstOrNull { existsOnDisk(it) }
    }

    companion object {
        const val MAX_IMAGE_DIM_PX = 1280
        const val MAX_THUMB_DIM_PX = 320
        const val MAX_JPEG_QUALITY = 85

        private val FOLLOW_UP_IMAGE_CUES = listOf(
            "anh tren",
            "anh vua gui",
            "anh nay",
            "anh do",
            "hinh tren",
            "hinh vua gui",
            "hinh nay",
            "hinh do",
            "trong anh",
            "trong hinh",
            "nut do o dau",
            "cho do o dau",
            "goc tren",
            "goc duoi",
            "ben trai anh",
            "ben phai anh",
            "dong loi trong anh",
            "that image",
            "the image above",
            "in the photo",
            "in the screenshot",
            "that screenshot",
        )

        fun isFollowUpImageReference(userText: String): Boolean {
            if (userText.isBlank()) return false
            val folded = VietnameseTextNormalizer.normalize(userText)
            return FOLLOW_UP_IMAGE_CUES.any { cue -> folded.contains(cue) }
        }

        private fun sanitizeId(id: String): String =
            id.replace(Regex("[^A-Za-z0-9_-]"), "_").ifBlank { "default" }

        fun encodeBase64Bytes(bytes: ByteArray): String =
            java.util.Base64.getEncoder().encodeToString(bytes)

        fun decodeBase64Bytes(b64: String): ByteArray? =
            runCatching {
                java.util.Base64.getDecoder().decode(b64.replace("\n", "").replace("\r", "").trim())
            }.getOrNull()

        /**
         * Two-pass bounded decode + EXIF rotation correction so large 12MP+ phone photos
         * never trigger OOM or sideways orientation bugs (Plan §8.2 / I05).
         */
        suspend fun decodeOrientedBitmap(
            context: Context,
            uri: Uri,
            maxDimPx: Int = MAX_IMAGE_DIM_PX,
        ): Bitmap? = withContext(Dispatchers.IO) {
            runCatching {
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                context.contentResolver.openInputStream(uri)?.use { stream ->
                    BitmapFactory.decodeStream(stream, null, bounds)
                }
                val rawW = bounds.outWidth
                val rawH = bounds.outHeight
                if (rawW <= 0 || rawH <= 0) return@runCatching null

                var sampleSize = 1
                while (rawW / (sampleSize * 2) >= maxDimPx || rawH / (sampleSize * 2) >= maxDimPx) {
                    sampleSize *= 2
                }

                val opts = BitmapFactory.Options().apply {
                    inSampleSize = sampleSize
                    inPreferredConfig = Bitmap.Config.ARGB_8888
                }
                val decoded = context.contentResolver.openInputStream(uri)?.use { stream ->
                    BitmapFactory.decodeStream(stream, null, opts)
                } ?: return@runCatching null

                val exifDegrees = runCatching {
                    context.contentResolver.openInputStream(uri)?.use { stream ->
                        val exif = ExifInterface(stream)
                        when (exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
                            ExifInterface.ORIENTATION_ROTATE_90 -> 90
                            ExifInterface.ORIENTATION_ROTATE_180 -> 180
                            ExifInterface.ORIENTATION_ROTATE_270 -> 270
                            else -> 0
                        }
                    } ?: 0
                }.getOrDefault(0)

                val oriented = if (exifDegrees != 0) {
                    val matrix = Matrix().apply { postRotate(exifDegrees.toFloat()) }
                    Bitmap.createBitmap(decoded, 0, 0, decoded.width, decoded.height, matrix, true)
                } else {
                    decoded
                }

                scaleDown(oriented, maxDimPx)
            }.getOrNull()
        }

        /**
         * Applies user-selected clockwise rotation and crop preset before encoding (Plan F4-02 / I03).
         */
        fun applyRotationAndCrop(
            source: Bitmap,
            rotationDegrees: Int,
            cropMode: ImageCropMode,
            maxDimPx: Int = MAX_IMAGE_DIM_PX,
        ): Bitmap {
            val normalizedRot = ((rotationDegrees % 360) + 360) % 360
            val rotated = if (normalizedRot != 0) {
                val matrix = Matrix().apply { postRotate(normalizedRot.toFloat()) }
                Bitmap.createBitmap(source, 0, 0, source.width, source.height, matrix, true)
            } else {
                source
            }

            val w = rotated.width
            val h = rotated.height
            val cropped = when (cropMode) {
                ImageCropMode.FULL -> rotated
                ImageCropMode.SQUARE_CENTER -> {
                    val side = min(w, h)
                    Bitmap.createBitmap(rotated, (w - side) / 2, (h - side) / 2, side, side)
                }
                ImageCropMode.TOP_HALF -> {
                    val cropH = (h * 0.55f).toInt().coerceIn(1, h)
                    Bitmap.createBitmap(rotated, 0, 0, w, cropH)
                }
                ImageCropMode.BOTTOM_HALF -> {
                    val cropH = (h * 0.55f).toInt().coerceIn(1, h)
                    Bitmap.createBitmap(rotated, 0, (h - cropH).coerceAtLeast(0), w, cropH)
                }
                ImageCropMode.CENTER_ZOOM -> {
                    val cropW = (w * 0.65f).toInt().coerceIn(1, w)
                    val cropH = (h * 0.65f).toInt().coerceIn(1, h)
                    Bitmap.createBitmap(rotated, (w - cropW) / 2, (h - cropH) / 2, cropW, cropH)
                }
            }
            return scaleDown(cropped, maxDimPx)
        }

        fun encodeJpegBase64(bitmap: Bitmap, quality: Int = MAX_JPEG_QUALITY): String {
            val baos = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.JPEG, quality, baos)
            return encodeBase64Bytes(baos.toByteArray())
        }

        private fun scaleDown(bitmap: Bitmap, maxDimPx: Int): Bitmap {
            val w = bitmap.width
            val h = bitmap.height
            if (w <= maxDimPx && h <= maxDimPx) return bitmap
            val scale = min(maxDimPx.toFloat() / w, maxDimPx.toFloat() / h)
            val newW = (w * scale).toInt().coerceAtLeast(1)
            val newH = (h * scale).toInt().coerceAtLeast(1)
            return Bitmap.createScaledBitmap(bitmap, newW, newH, true)
        }
    }
}

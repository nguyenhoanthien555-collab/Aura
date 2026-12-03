package com.aura.companion.ui.chat

import android.graphics.Bitmap
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aura.companion.data.chat.AttachmentStore
import com.aura.companion.data.chat.ImageCropMode
import com.aura.companion.ui.theme.AuraIcons
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Pre-send image preview, 90° rotation, and region crop editor (Plan F4-01/02, I03).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ImagePreviewEditorDialog(
    sourceBitmap: Bitmap,
    supportsImageInput: Boolean,
    activeModeName: String,
    onDismiss: () -> Unit,
    onConfirm: (preview: ImageBitmap, base64Jpeg: String) -> Unit,
) {
    var rotationDegrees by remember(sourceBitmap) { mutableIntStateOf(0) }
    var cropMode by remember(sourceBitmap) { mutableStateOf(ImageCropMode.FULL) }
    var isEncoding by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    val previewBitmap = remember(sourceBitmap, rotationDegrees, cropMode) {
        AttachmentStore.applyRotationAndCrop(
            source = sourceBitmap,
            rotationDegrees = rotationDegrees,
            cropMode = cropMode,
            maxDimPx = 720,
        )
    }

    AlertDialog(
        onDismissRequest = { if (!isEncoding) onDismiss() },
        title = { Text("Xem trước & chỉnh ảnh") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 160.dp, max = 260.dp)
                            .padding(6.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Image(
                            bitmap = previewBitmap.asImageBitmap(),
                            contentDescription = "Ảnh xem trước",
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 248.dp)
                                .clip(RoundedCornerShape(10.dp)),
                            contentScale = ContentScale.Fit,
                        )
                    }
                }

                // Rotate button + dimensions
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedButton(
                        onClick = { rotationDegrees = (rotationDegrees + 90) % 360 },
                        enabled = !isEncoding,
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Icon(AuraIcons.Refresh, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Xoay 90°")
                    }
                    Text(
                        text = "${previewBitmap.width}×${previewBitmap.height}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                // Crop region chips
                Text(
                    text = "Khung cắt vùng quan trọng",
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    ImageCropMode.entries.forEach { preset ->
                        FilterChip(
                            selected = cropMode == preset,
                            onClick = { cropMode = preset },
                            label = { Text(preset.label) },
                        )
                    }
                }

                if (!supportsImageInput) {
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.3f),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.4f)),
                    ) {
                        Text(
                            text = "Chế độ $activeModeName chưa hỗ trợ gửi ảnh. Bạn vẫn có thể đính kèm rồi đổi sang OpenAI API hoặc Server Core trước khi gửi.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.padding(10.dp),
                        )
                    }
                }
            }
        },
        confirmButton = {
            Button(
                enabled = !isEncoding,
                onClick = {
                    isEncoding = true
                    scope.launch {
                        val (finalPreview, b64) = withContext(Dispatchers.IO) {
                            val full = AttachmentStore.applyRotationAndCrop(
                                source = sourceBitmap,
                                rotationDegrees = rotationDegrees,
                                cropMode = cropMode,
                                maxDimPx = AttachmentStore.MAX_IMAGE_DIM_PX,
                            )
                            full.asImageBitmap() to AttachmentStore.encodeJpegBase64(full)
                        }
                        isEncoding = false
                        onConfirm(finalPreview, b64)
                    }
                },
            ) {
                Text(if (isEncoding) "Đang xử lý..." else "Dùng ảnh này")
            }
        },
        dismissButton = {
            TextButton(enabled = !isEncoding, onClick = onDismiss) {
                Text("Hủy")
            }
        },
    )
}

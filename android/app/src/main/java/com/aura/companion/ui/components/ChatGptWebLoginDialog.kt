package com.aura.companion.ui.components

import android.annotation.SuppressLint
import android.webkit.CookieManager
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.aura.companion.data.remote.ChatGPTWebViewBridge
import com.aura.companion.ui.theme.AuraIcons

/**
 * Interactive Chromium WebView sheet allowing the user to sign in to chatgpt.com
 * (or complete any interactive verification directly) so Direct Web mode shares
 * authenticated Chromium session cookies without an external server or API key.
 */
@OptIn(ExperimentalMaterial3Api::class)
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ChatGptWebLoginDialog(
    onDismiss: () -> Unit,
    onCompleted: (extractedSessionCookie: String?) -> Unit,
) {
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var currentUrl by remember { mutableStateOf("https://chatgpt.com/") }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Scaffold(
            topBar = {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = MaterialTheme.colorScheme.surface,
                        titleContentColor = MaterialTheme.colorScheme.onSurface,
                    ),
                    navigationIcon = {
                        IconButton(onClick = onDismiss) {
                            Icon(AuraIcons.Close, contentDescription = "Đóng")
                        }
                    },
                    title = {
                        Column {
                            Text(
                                text = "ChatGPT Web (0 Server · 0 Key)",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.SemiBold,
                            )
                            Text(
                                text = currentUrl.take(44),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    },
                    actions = {
                        IconButton(onClick = { webViewRef?.reload() }) {
                            Icon(AuraIcons.Refresh, contentDescription = "Tải lại")
                        }
                        androidx.compose.material3.TextButton(
                            onClick = {
                                val cm = CookieManager.getInstance()
                                cm.flush()
                                val rawCookies = runCatching { cm.getCookie("https://chatgpt.com/") }.getOrNull().orEmpty()
                                val extracted = extractSessionCookie(rawCookies)
                                ChatGPTWebViewBridge.reloadPage()
                                onCompleted(extracted)
                            },
                        ) {
                            Text(
                                text = "Xong",
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.primary,
                            )
                        }
                    },
                )
            },
            bottomBar = {
                androidx.compose.material3.Surface(
                    color = MaterialTheme.colorScheme.surface,
                    tonalElevation = 2.dp,
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Đăng nhập ChatGPT xong bấm Xong / Dùng ngay.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.weight(1f),
                        )
                        Button(
                            onClick = {
                                val cm = CookieManager.getInstance()
                                cm.flush()
                                val rawCookies = runCatching { cm.getCookie("https://chatgpt.com/") }.getOrNull().orEmpty()
                                val extracted = extractSessionCookie(rawCookies)
                                ChatGPTWebViewBridge.reloadPage()
                                onCompleted(extracted)
                            },
                        ) {
                            Text("Dùng ngay")
                        }
                    }
                }
            },
        ) { padding ->
            AndroidView(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding),
                factory = { ctx ->
                    WebView(ctx).apply {
                        val cm = CookieManager.getInstance()
                        cm.setAcceptCookie(true)
                        cm.setAcceptThirdPartyCookies(this, true)
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.databaseEnabled = true
                        settings.cacheMode = WebSettings.LOAD_DEFAULT
                        webViewClient = object : WebViewClient() {
                            override fun onPageFinished(view: WebView?, url: String?) {
                                if (!url.isNullOrBlank()) currentUrl = url
                                CookieManager.getInstance().flush()
                            }
                        }
                        loadUrl("https://chatgpt.com/")
                        webViewRef = this
                    }
                },
            )
        }
    }
}

internal fun extractSessionCookie(cookieHeader: String): String? {
    if (cookieHeader.isBlank()) return null
    val sessionPairs = cookieHeader.split(';')
        .map { it.trim() }
        .filter { it.startsWith("__Secure-next-auth.session-token") }
    return sessionPairs.takeIf { it.isNotEmpty() }?.joinToString("; ")
}

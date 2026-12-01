package com.aura.companion.sync
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import com.aura.companion.AuraApplication
import kotlinx.coroutines.launch

@Composable
fun TrustedFallbackCard() {
    val context=LocalContext.current
    val store=(context.applicationContext as AuraApplication).container.settings
    val scope=rememberCoroutineScope()
    var url by remember {mutableStateOf("")}
    var token by remember {mutableStateOf("")}
    var notice by remember {mutableStateOf("")}
    var busy by remember {mutableStateOf(false)}
    Column {
        Text("Kết nối dự phòng qua VPN / HTTPS")
        Text("Lưu hai địa chỉ TLS của cùng Core để tự chuyển mạng. Mỗi địa chỉ dùng token riêng.")
        OutlinedTextField(value=url,onValueChange={url=it},label={Text("Địa chỉ HTTPS dự phòng")},singleLine=true)
        OutlinedTextField(value=token,onValueChange={token=it},label={Text("Token dự phòng")},
            visualTransformation=PasswordVisualTransformation(),singleLine=true)
        OutlinedButton(enabled=!busy,onClick={
            busy=true
            scope.launch {
                try {
                    val current=store.current
                    val profiles=listOf(TrustedCoreProfile("primary",current.serverUrl,current.authToken),
                        TrustedCoreProfile("fallback",com.aura.companion.data.settings.SettingsStore.normaliseUrl(url),token.trim()))
                    if(profiles.any {!it.valid()}) {notice="Cả hai địa chỉ cần HTTPS hợp lệ và token.";return@launch}
                    val primary=TrustedCoreRoaming.identity(profiles[0],current)
                    val fallback=TrustedCoreRoaming.identity(profiles[1],current)
                    if(primary==null || primary!=fallback) {notice="Chưa xác minh được hai địa chỉ thuộc cùng Core.";return@launch}
                    store.saveTrustedProfiles(profiles,primary)
                    token="";notice="Đã xác minh và lưu kết nối dự phòng trong Keystore."
                } catch(cancelled:kotlinx.coroutines.CancellationException) {throw cancelled}
                catch(_:Exception) {notice="Cấu hình đã thay đổi hoặc chưa lưu được kết nối. Cậu thử lại nhé."}
                finally {busy=false}
            }
        }) {Text(if(busy)"Đang xác minh…" else "Xác minh và lưu dự phòng")}
        if(notice.isNotBlank())Text(notice)
    }
}

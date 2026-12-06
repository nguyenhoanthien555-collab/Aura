package com.aura.companion.data.remote

import com.aura.companion.data.AuraError
import com.aura.companion.data.ProviderIssue
import java.io.IOException
import java.net.SocketTimeoutException

internal class ProviderTurnException(val error: AuraError.Provider) : IOException(error.userMessage)

internal fun providerError(modeId: String, cause: Throwable?): AuraError.Provider = when (cause) {
    is ProviderTurnException -> cause.error
    is SocketTimeoutException -> AuraError.Provider(modeId, ProviderIssue.TIMEOUT)
    is IOException -> AuraError.Provider(modeId, ProviderIssue.CONNECTION)
    else -> AuraError.Provider(modeId, ProviderIssue.UNAVAILABLE)
}

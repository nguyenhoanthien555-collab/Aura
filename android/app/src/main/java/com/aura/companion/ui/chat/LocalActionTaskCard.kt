package com.aura.companion.ui.chat

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aura.companion.data.actions.ActionTaskStatus
import com.aura.companion.data.actions.InstalledAppChoice
import com.aura.companion.data.actions.LocalActionKind
import com.aura.companion.data.actions.LocalActionProposal
import com.aura.companion.ui.theme.AuraIcons

/**
 * Structured task approval & verification status card rendered inside ChatScreen
 * (Plan F5 / §9.3, A01–A06).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LocalActionTaskCard(
    proposal: LocalActionProposal,
    onApprove: (proposalId: String, fingerprint: String) -> Unit,
    onSelectAppChoice: (InstalledAppChoice) -> Unit,
    onCancel: () -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val accentColor = when (proposal.status) {
        ActionTaskStatus.VERIFIED_SUCCESS -> MaterialTheme.colorScheme.tertiary
        ActionTaskStatus.FAILED, ActionTaskStatus.UNKNOWN_RESULT -> MaterialTheme.colorScheme.error
        ActionTaskStatus.CANCELLED -> MaterialTheme.colorScheme.onSurfaceVariant
        else -> MaterialTheme.colorScheme.primary
    }

    val icon = when (proposal.kind) {
        LocalActionKind.SET_ALARM -> AuraIcons.Alarm
        LocalActionKind.OPEN_APP -> AuraIcons.Spark
        LocalActionKind.CREATE_CALENDAR -> AuraIcons.Clock
        LocalActionKind.COMPOSE_SMS -> AuraIcons.Send
        LocalActionKind.SCREEN_AUTOMATION_UNAVAILABLE -> AuraIcons.Shield
    }

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 6.dp),
        shape = RoundedCornerShape(18.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, accentColor.copy(alpha = 0.5f)),
        tonalElevation = 2.dp,
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(
                        imageVector = icon,
                        contentDescription = null,
                        tint = accentColor,
                        modifier = Modifier.size(18.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = proposal.title,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = accentColor.copy(alpha = 0.14f),
                ) {
                    Text(
                        text = proposal.status.label,
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                        color = accentColor,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            }

            Text(
                text = proposal.resultDetail ?: proposal.summary,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            // Disambiguation app choices (Plan A01)
            if (proposal.status == ActionTaskStatus.NEEDS_INPUT && proposal.ambiguousChoices.isNotEmpty()) {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    proposal.ambiguousChoices.forEach { choice ->
                        AssistChip(
                            onClick = { onSelectAppChoice(choice) },
                            label = { Text(choice.appLabel) },
                        )
                    }
                }
            }

            when (proposal.status) {
                ActionTaskStatus.AWAITING_CONFIRMATION -> {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Button(
                            onClick = { onApprove(proposal.id, proposal.fingerprint) },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                        ) {
                            Icon(AuraIcons.Check, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Xác nhận thực hiện")
                        }
                        OutlinedButton(
                            onClick = onCancel,
                            shape = RoundedCornerShape(12.dp),
                        ) {
                            Text("Hủy")
                        }
                    }
                    Text(
                        text = "Mã xác nhận: ${proposal.fingerprint.take(8)}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.7f),
                    )
                }
                ActionTaskStatus.NEEDS_INPUT -> {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(onClick = onCancel) { Text("Hủy") }
                    }
                }
                else -> {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(onClick = onDismiss) { Text("Đóng") }
                    }
                }
            }
        }
    }
}

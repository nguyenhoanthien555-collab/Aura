use tokio::sync::Mutex;
use yuna_memory::transcript::{LegacyTranscript, Message, TranscriptWriter};

use crate::session_turns::{MAX_EXCHANGES, MAX_HISTORY_BYTES};
use crate::{ChatExchange, Turn};

pub(crate) struct Persistence {
    pub writer: TranscriptWriter,
    pub order: Mutex<()>,
}

pub(crate) async fn load(transcript: &LegacyTranscript, turn: &mut Turn) {
    if turn.history.len() >= MAX_EXCHANGES {
        return;
    }
    match transcript
        .get_recent(&turn.session_id, (2 * MAX_EXCHANGES) as u32)
        .await
    {
        Ok(messages) => merge(messages, &mut turn.history),
        Err(_) => tracing::warn!("legacy transcript unavailable"),
    }
}

fn merge(messages: Vec<Message>, history: &mut Vec<ChatExchange>) {
    let mut bytes: usize = history.iter().map(ChatExchange::size).sum();
    let mut exchanges = Vec::new();
    let mut assistant = None;
    for message in messages {
        match message.role.as_str() {
            "assistant" if !message.content.trim().is_empty() => assistant = Some(message.content),
            "user" if !message.content.trim().is_empty() => {
                let Some(reply) = assistant.take() else {
                    continue;
                };
                let pair = ChatExchange {
                    user: message.content,
                    assistant: reply,
                };
                if bytes + pair.size() > MAX_HISTORY_BYTES {
                    break;
                }
                bytes += pair.size();
                exchanges.push(pair);
                if exchanges.len() + history.len() == MAX_EXCHANGES {
                    break;
                }
            }
            _ => assistant = None,
        }
    }
    exchanges.reverse();
    exchanges.append(history);
    *history = exchanges;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(role: &str, content: &str) -> Message {
        Message {
            id: 0,
            role: role.into(),
            content: content.into(),
            timestamp: String::new(),
        }
    }

    #[test]
    fn merges_only_complete_legacy_pairs_before_live_history() {
        let mut history = vec![ChatExchange {
            user: "live".into(),
            assistant: "new".into(),
        }];
        let rows = vec![
            row("user", "unfinished"),
            row("assistant", "answer"),
            row("user", "question"),
            row("assistant", "orphan"),
            row("system", "context"),
            row("user", "unpaired"),
            row("assistant", "older answer"),
            row("user", "older question"),
        ];
        merge(rows, &mut history);
        assert_eq!(
            history
                .iter()
                .map(|pair| (pair.user.as_str(), pair.assistant.as_str()))
                .collect::<Vec<_>>(),
            [
                ("older question", "older answer"),
                ("question", "answer"),
                ("live", "new")
            ],
        );
    }
}

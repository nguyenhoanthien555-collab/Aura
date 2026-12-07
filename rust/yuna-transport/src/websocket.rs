use std::time::{SystemTime, UNIX_EPOCH};

use axum::{
    extract::{
        Query, State, WebSocketUpgrade,
        ws::{Message, WebSocket},
    },
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use futures_util::{
    Sink, SinkExt, StreamExt,
    stream::{SplitSink, SplitStream},
};
use serde::Deserialize;
use serde_json::json;
use tokio::time::{Instant, timeout_at};
use tracing::Instrument;

use crate::protocol::{
    ChatInput, ClientTurnIds, Event, Frame, MAX_INPUT_BYTES, SocketQuery, Turn, new_id, supplied_id,
};
use crate::{Reply, Transport, TurnFailure, capacity_exhausted, invalid_input};

type Writer = SplitSink<WebSocket, Message>;
type Reader = SplitStream<WebSocket>;

// Even a fully escaped bounded reply fits in this socket write buffer.
const MAX_SOCKET_WRITE_BYTES: usize = 1024 * 1024;

pub(crate) async fn upgrade(
    State(state): State<Transport>,
    Query(query): Query<SocketQuery>,
    headers: HeaderMap,
    ws: WebSocketUpgrade,
) -> Response {
    if state
        .authenticate(&headers, query.token.as_deref())
        .is_err()
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    let session_id = match supplied_id(query.session_id) {
        Ok(id) => id.unwrap_or_else(new_id),
        Err(error) => return invalid_input(error.code()),
    };
    let Ok(permit) = state.slots.clone().try_acquire_owned() else {
        return capacity_exhausted();
    };
    ws.max_message_size(MAX_INPUT_BYTES)
        .max_frame_size(MAX_INPUT_BYTES)
        .max_write_buffer_size(MAX_SOCKET_WRITE_BYTES)
        .on_upgrade(move |socket| async move {
            let _permit = permit;
            let message_id = new_id();
            let span = tracing::info_span!("chat", transport = "ws", trace_id = %message_id);
            handle(socket, state, session_id, message_id)
                .instrument(span)
                .await;
        })
}

async fn handle(socket: WebSocket, state: Transport, session_id: String, message_id: String) {
    let (mut writer, mut reader) = socket.split();
    let received = Instant::now();
    let input = tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => return,
        result = timeout_at(received + state.config.input_timeout, receive_first(&mut reader)) => result,
    };
    let input = match input {
        Ok(Some(Ok(input))) => input,
        Ok(None) | Err(_) => return,
        Ok(Some(Err(()))) => {
            terminal(
                &mut writer,
                &state,
                Frame::invalid(&session_id, &message_id, "invalid_json"),
            )
            .await;
            return;
        }
    };
    if matches!(input.kind.as_deref(), Some("ping" | "heartbeat")) {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default();
        if send(
            &mut writer,
            &json!({"type": "pong", "time": now.as_secs_f64()}),
            Instant::now() + state.config.write_timeout,
        )
        .await
        {
            close(&mut writer, &state).await;
        }
        return;
    }

    let turn = match input.ws(session_id.clone(), message_id.clone()) {
        Ok(turn) => turn,
        Err(error) => {
            terminal(
                &mut writer,
                &state,
                Frame::invalid(&session_id, &message_id, error.code()),
            )
            .await;
            return;
        }
    };
    let client_ids = ClientTurnIds::from_context(&turn.context);
    let (turn, lease) = state.begin_turn(turn);
    let saved_input = state.transcript_writer.is_some().then(|| turn.text.clone());
    let deadline = Instant::now() + state.config.turn_timeout;
    let (reply, mut failure) = tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => return,
        _ = lease.superseded() => (Reply::default(), Some(TurnFailure::Interrupted)),
        control = receive_control(&mut reader) => {
            if matches!(control, Control::Disconnect) {
                return;
            }
            (Reply::default(), Some(TurnFailure::Interrupted))
        }
        outcome = stream(&mut writer, &state, turn, &session_id, &message_id, received, deadline) => {
            let Some(outcome) = outcome else { return; };
            outcome
        }
    };
    if failure.is_none() {
        failure = state
            .finish_turn(
                &lease,
                &session_id,
                saved_input.as_deref(),
                &reply.text,
                deadline,
            )
            .await
            .err();
    }
    let elapsed_seconds = received.elapsed().as_secs_f64();
    let event = match failure {
        Some(TurnFailure::Interrupted) => Event::Interrupted {
            message: "The chat turn was interrupted.",
        },
        Some(failure) => {
            let (_, code, message) = failure.response();
            let error = if code == "chat_failed" {
                "stream_failed"
            } else {
                code
            };
            tracing::info!(error, chunks = reply.chunks, "chat ended");
            Event::Error {
                error,
                message: Some(message),
                chunks_sent: Some(reply.chunks),
                elapsed_seconds: Some(elapsed_seconds),
            }
        }
        None => {
            tracing::info!(
                chunks = reply.chunks,
                first_chunk_seconds = reply.first_chunk_seconds,
                elapsed_seconds,
                "chat complete",
            );
            Event::Complete {
                elapsed_seconds,
                first_chunk_seconds: reply.first_chunk_seconds,
                total_chunks: reply.chunks,
                text: &reply.text,
                provider: state.provider_identity(reply.provider).id,
            }
        }
    };
    terminal(
        &mut writer,
        &state,
        Frame::new(&session_id, &message_id, event).with_client_ids(client_ids),
    )
    .await;
}

async fn receive_first(reader: &mut Reader) -> Option<Result<ChatInput, ()>> {
    loop {
        match reader.next().await? {
            Ok(Message::Text(text)) => return Some(serde_json::from_str(&text).map_err(|_| ())),
            Ok(Message::Binary(_)) => return Some(Err(())),
            Ok(Message::Ping(_) | Message::Pong(_)) => tokio::task::consume_budget().await,
            Ok(Message::Close(_)) | Err(_) => return None,
        }
    }
}

#[derive(Deserialize)]
struct ControlInput {
    #[serde(rename = "type")]
    kind: String,
}

enum Control {
    Disconnect,
    Interrupt,
}

async fn receive_control(reader: &mut Reader) -> Control {
    while let Some(message) = reader.next().await {
        match message {
            Ok(Message::Text(text))
                if serde_json::from_str::<ControlInput>(&text)
                    .is_ok_and(|frame| frame.kind == "interrupt") =>
            {
                return Control::Interrupt;
            }
            Ok(Message::Close(_)) | Err(_) => break,
            _ => tokio::task::consume_budget().await,
        }
    }
    Control::Disconnect
}

async fn stream(
    writer: &mut (impl Sink<Message> + Unpin),
    state: &Transport,
    turn: Turn,
    session_id: &str,
    message_id: &str,
    received: Instant,
    deadline: Instant,
) -> Option<(Reply, Option<TurnFailure>)> {
    let started = Frame::new(session_id, message_id, Event::Started)
        .with_client_ids(ClientTurnIds::from_context(&turn.context));
    if !send(writer, &started, write_deadline(state, deadline)).await {
        return None;
    }
    let raw_user_input = turn.text.clone();
    let speaker = turn
        .context
        .get("speaker")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("owner")
        .to_owned();
    let (turn, persona) = match timeout_at(deadline, state.prepare_turn_context(turn)).await {
        Ok(prepared) => prepared,
        Err(_) => return Some((Reply::default(), Some(TurnFailure::Timeout))),
    };
    let mut reply = Reply::default();
    let mut fragments = state.routed_stream(turn, deadline);
    let failure = loop {
        let (provider, fragment) = match timeout_at(deadline, fragments.next()).await {
            Ok(Some(Ok(fragment))) => fragment,
            Ok(Some(Err(error))) => break Some(error.into()),
            Ok(None) => break None,
            Err(_) => break Some(TurnFailure::Timeout),
        };
        match reply.record(&fragment, received) {
            Ok(Some(index)) => {
                reply.provider = provider;
                let frame = Frame::new(
                    session_id,
                    message_id,
                    Event::Chunk {
                        chunk: &fragment,
                        index,
                    },
                );
                if !send(writer, &frame, write_deadline(state, deadline)).await {
                    return None;
                }
            }
            Ok(None) => {}
            Err(error) => break Some(error),
        }
    };
    if failure.is_none() {
        reply.text = state.finalize_reply(session_id, &reply.text, persona.as_ref());
        reply.text = state
            .post_turn_conversation(session_id, &speaker, &raw_user_input, &reply.text)
            .await;
    }
    Some((reply, failure))
}

fn write_deadline(state: &Transport, turn_deadline: Instant) -> Instant {
    turn_deadline.min(Instant::now() + state.config.write_timeout)
}

async fn send(
    writer: &mut (impl Sink<Message> + Unpin),
    data: &impl serde::Serialize,
    deadline: Instant,
) -> bool {
    let Ok(text) = serde_json::to_string(data) else {
        return false;
    };
    timeout_at(deadline, writer.send(Message::Text(text.into())))
        .await
        .is_ok_and(|result| result.is_ok())
}

async fn close(writer: &mut Writer, state: &Transport) {
    let _ = timeout_at(
        Instant::now() + state.config.write_timeout,
        writer.send(Message::Close(None)),
    )
    .await;
}

async fn terminal(writer: &mut Writer, state: &Transport, frame: Frame<'_>) {
    if send(writer, &frame, Instant::now() + state.config.write_timeout).await {
        close(writer, state).await;
    }
}

#[cfg(test)]
mod tests {
    use std::{
        future::pending,
        sync::{
            Arc,
            atomic::{AtomicUsize, Ordering},
        },
        time::Duration,
    };

    use super::*;
    use crate::{AppConfig, ChunkStream, Provider, ProviderIdentity};

    struct CountingProvider(Arc<AtomicUsize>);

    impl Provider for CountingProvider {
        fn identity(&self) -> ProviderIdentity<'_> {
            ProviderIdentity {
                id: "fixture",
                model: "fixture-v1",
            }
        }

        fn stream(&self, _turn: Turn) -> ChunkStream {
            let count = self.0.clone();
            Box::pin(futures_util::stream::repeat_with(move || {
                count.fetch_add(1, Ordering::Relaxed);
                Ok("fragment".into())
            }))
        }
    }

    #[tokio::test]
    async fn stalled_socket_does_not_pull_another_provider_fragment() {
        let polls = Arc::new(AtomicUsize::new(0));
        let config = AppConfig {
            write_timeout: Duration::from_millis(25),
            ..AppConfig::default()
        };
        let state = Transport::new(config, Arc::new(CountingProvider(polls.clone())));
        let mut sink = Box::pin(futures_util::sink::unfold(0, |sent, _| async move {
            if sent == 1 {
                pending::<()>().await;
            }
            Ok::<_, ()>(sent + 1)
        }));
        let request: ChatInput = serde_json::from_str(r#"{"message":"test"}"#).unwrap();
        let turn = request.ws("session".into(), "message".into()).ok().unwrap();
        let (turn, _lease) = state.begin_turn(turn);
        let received = Instant::now();
        assert!(
            stream(
                &mut sink,
                &state,
                turn,
                "session",
                "message",
                received,
                received + state.config.turn_timeout,
            )
            .await
            .is_none()
        );
        assert_eq!(polls.load(Ordering::Relaxed), 1);
    }
}

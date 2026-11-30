use std::pin::Pin;

use futures_util::{Stream, StreamExt};
use tokio::time::{Instant, timeout_at};

use crate::{ProviderFailure, ProviderIdentity, Transport, Turn};

#[derive(Clone, Copy, Default)]
pub(crate) enum ProviderSlot {
    #[default]
    Primary,
    Fallback,
}

type ProviderItem = Result<(ProviderSlot, String), ProviderFailure>;
type RoutedStream<'a> = Pin<Box<dyn Stream<Item = ProviderItem> + Send + 'a>>;

impl Transport {
    pub(crate) fn provider_identity(&self, source: ProviderSlot) -> ProviderIdentity<'_> {
        match source {
            ProviderSlot::Primary => self.provider.identity(),
            ProviderSlot::Fallback => self
                .fallback
                .as_ref()
                .expect("fallback emitted a chunk")
                .identity(),
        }
    }

    pub(crate) fn routed_stream(&self, mut turn: Turn, deadline: Instant) -> RoutedStream<'_> {
        Box::pin(async_stream::stream! {
            if let Some(transcript) = &self.legacy_transcript {
                let _ordered = match &self.transcript_writer {
                    Some(persistence) => Some(persistence.order.lock().await),
                    None => None,
                };
                crate::legacy_context::load(transcript, &mut turn).await;
            }
            let Some(fallback) = &self.fallback else {
                let mut stream = self.provider.stream(turn);
                while let Some(chunk) = stream.next().await {
                    yield chunk.map(|text| (ProviderSlot::Primary, text));
                }
                return;
            };
            let primary_cutoff = (Instant::now() + self.config.turn_timeout / 2).min(deadline);
            let mut stream = self.provider.stream(turn.clone());
            let mut emitted = false;
            loop {
                let next = if emitted {
                    stream.next().await
                } else {
                    timeout_at(primary_cutoff, stream.next()).await
                        .unwrap_or(Some(Err(ProviderFailure::Timeout)))
                };
                match next {
                    Some(Ok(text)) => {
                        emitted |= !text.is_empty();
                        yield Ok((ProviderSlot::Primary, text));
                    }
                    Some(Err(ProviderFailure::Unavailable | ProviderFailure::Timeout)) if !emitted => break,
                    Some(Err(error)) => {
                        yield Err(error);
                        return;
                    }
                    None if emitted => return,
                    None => break,
                }
            }
            drop(stream);
            tracing::info!("trying configured local fallback before emitting a reply");
            let mut stream = fallback.stream(turn);
            let mut emitted = false;
            while let Some(chunk) = stream.next().await {
                match chunk {
                    Ok(text) => {
                        emitted |= !text.is_empty();
                        yield Ok((ProviderSlot::Fallback, text));
                    }
                    Err(error) => {
                        yield Err(error);
                        return;
                    }
                }
            }
            if !emitted {
                yield Err(ProviderFailure::Unavailable);
            }
        })
    }
}

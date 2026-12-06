use crate::{ChunkStream, Provider, ProviderIdentity, Turn};

pub const FRAGMENTS: &[&str] = &["Tớ nghe", "", " cậu đây 👋."];

/// Fixed test responses for exercising the transport without inference or side effects.
pub struct FixtureProvider;

impl Provider for FixtureProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "fixture",
            model: "fixture-v1",
        }
    }

    fn stream(&self, _turn: Turn) -> ChunkStream {
        Box::pin(futures_util::stream::iter(
            FRAGMENTS.iter().map(|chunk| Ok((*chunk).into())),
        ))
    }
}

use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};

use tokio_util::sync::CancellationToken;

#[derive(Default)]
pub(crate) struct SessionTurns(Mutex<HashMap<String, Arc<CancellationToken>>>);

pub(crate) struct TurnLease {
    registry: Arc<SessionTurns>,
    session: String,
    signal: Arc<CancellationToken>,
}

impl SessionTurns {
    pub fn start(self: &Arc<Self>, session: &str) -> TurnLease {
        let signal = Arc::new(CancellationToken::new());
        let mut active = self.0.lock().expect("session registry mutex");
        if let Some(previous) = active.insert(session.to_owned(), signal.clone()) {
            previous.cancel();
        }
        TurnLease {
            registry: self.clone(),
            session: session.to_owned(),
            signal,
        }
    }
}

impl TurnLease {
    pub async fn superseded(&self) {
        self.signal.cancelled().await;
    }
}

impl Drop for TurnLease {
    fn drop(&mut self) {
        let mut active = self.registry.0.lock().expect("session registry mutex");
        if active
            .get(&self.session)
            .is_some_and(|signal| Arc::ptr_eq(signal, &self.signal))
        {
            active.remove(&self.session);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn older_lease_drop_does_not_remove_its_replacement() {
        let turns = Arc::new(SessionTurns::default());
        let first = turns.start("session");
        let other = turns.start("other");
        let second = turns.start("session");
        assert!(first.signal.is_cancelled());
        assert!(!other.signal.is_cancelled());
        drop(first);
        let third = turns.start("session");
        assert!(second.signal.is_cancelled());
        assert!(!third.signal.is_cancelled());
        drop(third);
        drop(second);
        drop(other);
        assert!(turns.0.lock().unwrap().is_empty());
    }
}

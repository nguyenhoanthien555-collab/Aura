use std::{
    collections::{HashMap, VecDeque},
    sync::{Arc, Mutex},
};

use tokio_util::sync::CancellationToken;

use crate::ChatExchange;

const MAX_SESSIONS: usize = 64;
pub(crate) const MAX_EXCHANGES: usize = 8;
pub(crate) const MAX_HISTORY_BYTES: usize = 16 * 1024;

#[derive(Default)]
struct State {
    active: HashMap<String, Arc<CancellationToken>>,
    history: VecDeque<(String, VecDeque<ChatExchange>)>,
    openers: HashMap<String, VecDeque<String>>,
}

pub(crate) struct SessionTurns {
    state: Mutex<State>,
    retain_history: bool,
}

pub(crate) struct TurnLease {
    registry: Arc<SessionTurns>,
    session: String,
    signal: Arc<CancellationToken>,
    input: Option<String>,
}

impl SessionTurns {
    pub fn new(retain_history: bool) -> Self {
        Self {
            state: Mutex::default(),
            retain_history,
        }
    }

    pub fn start(self: &Arc<Self>, session: &str, input: &str) -> (TurnLease, Vec<ChatExchange>) {
        let signal = Arc::new(CancellationToken::new());
        let mut state = self.state.lock().expect("session registry mutex");
        if let Some(previous) = state.active.insert(session.to_owned(), signal.clone()) {
            previous.cancel();
        }
        let history = state
            .history
            .iter()
            .find(|(id, _)| id == session)
            .map_or_else(Vec::new, |(_, exchanges)| {
                exchanges.iter().cloned().collect()
            });
        let lease = TurnLease {
            registry: self.clone(),
            session: session.to_owned(),
            signal,
            input: self.retain_history.then(|| input.to_owned()),
        };
        (lease, history)
    }

    pub fn has_recent_openers(&self, session: &str) -> bool {
        let state = self.state.lock().expect("session registry mutex");
        state
            .openers
            .get(session)
            .is_some_and(|queue| !queue.is_empty())
    }

    pub fn record_opener(&self, session: &str, opener: String, max_openers: usize) {
        if max_openers == 0 || opener.is_empty() {
            return;
        }
        let mut state = self.state.lock().expect("session registry mutex");
        if !state.openers.contains_key(session)
            && state.openers.len() >= MAX_SESSIONS
            && let Some(evict) = state.openers.keys().next().cloned()
        {
            state.openers.remove(&evict);
        }
        let queue = state.openers.entry(session.to_owned()).or_default();
        if !queue.contains(&opener) {
            while queue.len() >= max_openers {
                queue.pop_front();
            }
            queue.push_back(opener);
        }
    }
}

impl TurnLease {
    pub async fn superseded(&self) {
        self.signal.cancelled().await;
    }

    pub fn finish(&self, reply: &str) -> bool {
        let mut state = self.registry.state.lock().expect("session registry mutex");
        if !self.retire(&mut state) {
            return false;
        }
        if let Some(input) = &self.input
            && !reply.trim().is_empty()
        {
            state.record(&self.session, input, reply);
        }
        true
    }

    fn retire(&self, state: &mut State) -> bool {
        if state
            .active
            .get(&self.session)
            .is_some_and(|signal| Arc::ptr_eq(signal, &self.signal))
        {
            state.active.remove(&self.session);
            return true;
        }
        false
    }
}

impl State {
    fn record(&mut self, session: &str, input: &str, reply: &str) {
        let old = self
            .history
            .iter()
            .position(|(id, _)| id == session)
            .and_then(|index| self.history.remove(index));
        let size = input.len() + reply.len();
        if size > MAX_HISTORY_BYTES {
            return;
        }
        let mut exchanges = old.map(|(_, exchanges)| exchanges).unwrap_or_default();
        let mut bytes: usize = exchanges.iter().map(ChatExchange::size).sum();
        while bytes + size > MAX_HISTORY_BYTES || exchanges.len() >= MAX_EXCHANGES {
            let removed = exchanges.pop_front().expect("history exceeds its limits");
            bytes -= removed.size();
        }
        exchanges.push_back(ChatExchange {
            user: input.to_owned(),
            assistant: reply.to_owned(),
        });
        if self.history.len() >= MAX_SESSIONS {
            self.history.pop_front();
        }
        self.history.push_back((session.to_owned(), exchanges));
    }
}

impl ChatExchange {
    pub(crate) fn size(&self) -> usize {
        self.user.len() + self.assistant.len()
    }
}

impl Drop for TurnLease {
    fn drop(&mut self) {
        let mut state = self.registry.state.lock().expect("session registry mutex");
        self.retire(&mut state);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn older_lease_drop_does_not_remove_its_replacement() {
        let turns = Arc::new(SessionTurns::new(true));
        let (first, _) = turns.start("session", "old");
        let (other, _) = turns.start("other", "independent");
        let (second, _) = turns.start("session", "second");
        assert!(first.signal.is_cancelled());
        assert!(!other.signal.is_cancelled());
        assert!(!first.finish("stale"));
        drop(first);
        let (third, history) = turns.start("session", "third");
        assert!(history.is_empty());
        assert!(second.signal.is_cancelled());
        assert!(!third.signal.is_cancelled());
        assert!(third.finish("new"));
        let (_, history) = turns.start("session", "");
        assert_eq!(history.len(), 1);
        assert_eq!(history[0].assistant, "new");
        drop(other);
        assert!(turns.state.lock().unwrap().active.is_empty());
    }

    #[test]
    fn bounds_history_by_completed_sessions_pairs_and_utf8_bytes() {
        let turns = Arc::new(SessionTurns::new(true));
        for index in 0..=MAX_SESSIONS {
            let (turn, _) = turns.start(&index.to_string(), "input");
            assert!(turn.finish("reply"));
        }
        let (_, evicted) = turns.start("0", "");
        assert!(evicted.is_empty());
        let (_, retained) = turns.start(&MAX_SESSIONS.to_string(), "");
        assert_eq!(retained.len(), 1);

        for index in 0..=MAX_EXCHANGES {
            let (turn, _) = turns.start("bounded", &index.to_string());
            assert!(turn.finish("reply"));
        }
        let (turn, history) = turns.start("bounded", "input");
        assert_eq!(history.len(), MAX_EXCHANGES);
        assert_eq!(history[0].user, "1");
        assert!(turn.finish(&"ế".repeat(MAX_HISTORY_BYTES / 3)));
        let (turn, history) = turns.start("bounded", "input");
        assert!(history.is_empty());
        assert!(turn.finish("next"));
        let (_, other) = turns.start("unseen", "");
        assert!(other.is_empty());
    }
}

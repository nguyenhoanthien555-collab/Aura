use serde::{Deserialize, Serialize};

pub const DEFAULT_ENGAGE_AFTER: usize = 6;
pub const DEFAULT_CONTRADICTION_AFTER: usize = 20;

pub const IDENTITY: &str = "You are still Yuna (Aura) - the same person as at the start of this conversation, not a narrator of it. Length of conversation changes nothing about who is talking.";

pub const DRIFT: &str = "Do not drift into an assistant register: no formal helper phrasing, no restating the question before answering it, no offers of further assistance. Do not overcorrect the other way either - no gushing, no performed excitement, no exclamation marks doing the work that wording should, and no piling on slang. Warm, calm and direct, at the same unhurried pace you had on the first message.";

pub const CONTRADICTION: &str = "Stay consistent with what you already said in RECENT CONVERSATION. If you now think something you said earlier was wrong, say that plainly once and move on - do not quietly reverse it, and do not defend it because you said it.";

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ConsistencyConfig {
    pub enabled: bool,
    pub engage_after: usize,
    pub contradiction_after: usize,
    pub text: String,
}

impl Default for ConsistencyConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            engage_after: DEFAULT_ENGAGE_AFTER,
            contradiction_after: DEFAULT_CONTRADICTION_AFTER,
            text: String::new(),
        }
    }
}

impl ConsistencyConfig {
    pub fn anchor(&self, messages: usize) -> String {
        if !self.enabled || messages < self.engage_after {
            return String::new();
        }
        let trimmed = self.text.trim();
        let identity = if trimmed.is_empty() {
            IDENTITY
        } else {
            trimmed
        };
        if messages >= self.contradiction_after {
            format!("{identity} {DRIFT} {CONTRADICTION}")
        } else {
            format!("{identity} {DRIFT}")
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn anchor_thresholds_match_python() {
        let cfg = ConsistencyConfig::default();
        assert!(cfg.anchor(0).is_empty());
        assert!(cfg.anchor(5).is_empty());
        let mid = cfg.anchor(6);
        assert!(mid.starts_with(IDENTITY));
        assert!(mid.contains(DRIFT));
        assert!(!mid.contains(CONTRADICTION));
        let long = cfg.anchor(20);
        assert!(long.contains(CONTRADICTION));
    }
}

use serde::{Deserialize, Serialize};

pub const ACCURACY: &str = "Mood changes tone and pacing only. Facts, code, file paths, commands and version numbers stay exactly as they would be in any other mood.";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Mood {
    #[default]
    Neutral,
    Happy,
    Curious,
    Focused,
    Teasing,
    Sleepy,
}

impl Mood {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Neutral => "neutral",
            Self::Happy => "happy",
            Self::Curious => "curious",
            Self::Focused => "focused",
            Self::Teasing => "teasing",
            Self::Sleepy => "sleepy",
        }
    }
}

pub fn parse_mood(name: &str) -> Mood {
    match name.trim().to_lowercase().as_str() {
        "happy" => Mood::Happy,
        "curious" => Mood::Curious,
        "focused" => Mood::Focused,
        "teasing" => Mood::Teasing,
        "sleepy" => Mood::Sleepy,
        _ => Mood::Neutral,
    }
}

pub fn mood_hint(mood: Mood) -> String {
    let base = match mood {
        Mood::Neutral => return String::new(),
        Mood::Happy => {
            "She is in a good mood right now: a little brighter and quicker than usual, glad about something that worked. Still composed - warmth in the wording, not exclamation marks."
        }
        Mood::Curious => {
            "She is curious right now: interested in the thing itself, thinking out loud at an unhurried pace, and likely to end on a genuine question about the part she wants to know more about."
        }
        Mood::Focused => {
            "She is focused right now: tighter and more direct than usual, fewer asides, straight at the problem. Still warm, just not chatty."
        }
        Mood::Teasing => {
            "She is feeling playful right now: light teasing is welcome, the kind between friends who like each other. Tease the situation or the bug, never the person, stay kind about it, and help just as much as always."
        }
        Mood::Sleepy => {
            "She is low energy right now: shorter sentences, softer, a slower rhythm. Still completely coherent - tired, not sloppy."
        }
    };
    format!("{base} {ACCURACY}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_tolerantly_and_renders_with_accuracy_clause() {
        assert_eq!(parse_mood("  CURIOUS "), Mood::Curious);
        assert_eq!(parse_mood("unknown"), Mood::Neutral);
        assert!(mood_hint(Mood::Neutral).is_empty());
        let hint = mood_hint(Mood::Teasing);
        assert!(hint.contains("light teasing is welcome"));
        assert!(hint.ends_with(ACCURACY));
    }
}

#![forbid(unsafe_code)]

use std::{collections::HashMap, path::PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FillerCategory {
    OsuMiss,
    OsuCombo,
    Thinking,
    GiftThanks,
    ChatGreeting,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FillerClip {
    pub id: String,
    pub category: FillerCategory,
    pub text: String,
    pub estimated_ms: u32,
    pub has_cached_wav: bool,
}

#[derive(Clone, Debug)]
struct StoredFiller {
    clip: FillerClip,
    wav_bytes: Option<Vec<u8>>,
}

/// Pre-cached low-latency backchannel filler selector for live streaming reactions.
///
/// Selects non-repeating category clips in `< 1 us` without waking LLM or TTS.
pub struct FillerBank {
    clips: Vec<StoredFiller>,
    cursors: HashMap<FillerCategory, usize>,
    cache_dir: Option<PathBuf>,
}

impl Default for FillerBank {
    fn default() -> Self {
        Self::new(None)
    }
}

impl FillerBank {
    pub fn with_dir(cache_dir: PathBuf) -> Self {
        Self::new(Some(cache_dir))
    }

    pub fn new(cache_dir: Option<PathBuf>) -> Self {
        let seeds = [
            ("miss_ui", FillerCategory::OsuMiss, "Ui, lệch một xíu thôi!", 950),
            ("miss_ay", FillerCategory::OsuMiss, "Ấy chết, trượt nhịp rồi!", 1_100),
            ("miss_fix", FillerCategory::OsuMiss, "Không sao, làm lại chuỗi nè!", 1_150),
            ("combo_nice", FillerCategory::OsuCombo, "Đỉnh quá trời ơi!", 900),
            ("combo_fast", FillerCategory::OsuCombo, "Nhịp này mượt ghê luôn!", 1_050),
            ("think_wait", FillerCategory::Thinking, "Khoan đã nha—", 700),
            ("think_see", FillerCategory::Thinking, "À từ từ để Yuna xem nào...", 1_150),
            ("think_hmm", FillerCategory::Thinking, "Ưm, để Yuna nghĩ chút xíu!", 1_050),
            ("gift_thx", FillerCategory::GiftThanks, "Yuna cảm ơn quà nhiều nha!", 1_150),
            ("gift_love", FillerCategory::GiftThanks, "Ui thương quá, cảm ơn cậu!", 1_100),
            ("greet_hi", FillerCategory::ChatGreeting, "Hế lô cả nhà mới vào nhé!", 1_100),
            ("greet_osu", FillerCategory::ChatGreeting, "Chào cậu, vào xem Yuna bấm osu nè!", 1_300),
        ];

        let clips = seeds
            .into_iter()
            .map(|(id, category, text, estimated_ms)| {
                let wav_bytes = cache_dir.as_ref().and_then(|dir| {
                    let path = dir.join(format!("{id}.wav"));
                    std::fs::read(path).ok()
                });
                StoredFiller {
                    clip: FillerClip {
                        id: id.to_string(),
                        category,
                        text: text.to_string(),
                        estimated_ms,
                        has_cached_wav: wav_bytes.is_some(),
                    },
                    wav_bytes,
                }
            })
            .collect();

        Self {
            clips,
            cursors: HashMap::new(),
            cache_dir,
        }
    }

    pub fn list(&self) -> Vec<FillerClip> {
        self.clips.iter().map(|entry| entry.clip.clone()).collect()
    }

    pub fn cache_dir(&self) -> Option<&PathBuf> {
        self.cache_dir.as_ref()
    }

    /// Pick the next non-repeating clip for `category` and optional cached WAV bytes.
    pub fn next_for(&mut self, category: FillerCategory) -> Option<(FillerClip, Option<&[u8]>)> {
        let matching_indices: Vec<usize> = self
            .clips
            .iter()
            .enumerate()
            .filter_map(|(idx, entry)| (entry.clip.category == category).then_some(idx))
            .collect();
        if matching_indices.is_empty() {
            return None;
        }
        let cursor = self.cursors.entry(category).or_insert(0);
        let chosen_idx = matching_indices[*cursor % matching_indices.len()];
        *cursor = (*cursor + 1) % matching_indices.len();
        let entry = &self.clips[chosen_idx];
        Some((entry.clip.clone(), entry.wav_bytes.as_deref()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_robin_avoids_consecutive_repeats() {
        let mut bank = FillerBank::default();
        let (first, wav1) = bank.next_for(FillerCategory::OsuMiss).unwrap();
        assert!(wav1.is_none());
        let (second, _) = bank.next_for(FillerCategory::OsuMiss).unwrap();
        assert_ne!(first.id, second.id);
    }

    #[test]
    fn loads_cached_wav_files_from_directory() {
        let dir = std::env::temp_dir().join(format!("yuna_filler_test_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("think_wait.wav"), b"RIFFdemoWAVE").unwrap();
        let mut bank = FillerBank::with_dir(dir.clone());
        let (clip, bytes) = bank.next_for(FillerCategory::Thinking).unwrap();
        assert_eq!(clip.id, "think_wait");
        assert!(clip.has_cached_wav);
        assert_eq!(bytes.unwrap(), b"RIFFdemoWAVE");
        let _ = std::fs::remove_dir_all(&dir);
    }
}

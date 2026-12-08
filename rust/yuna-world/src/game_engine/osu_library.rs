use std::{
    collections::HashSet,
    fs::{self, File},
    io::Read,
    path::{Path, PathBuf},
};

use serde::{Deserialize, Serialize};

use crate::game_engine::osu_beatmap::{OsuBeatmap, OsuBeatmapSummary, SAMPLE_DEMO_OSU_V14};

pub const BUILTIN_ID_RHYTHM_CALIBRATION: &str = "builtin:rhythm-calibration";
pub const BUILTIN_ID_SAKURA_STREAM: &str = "builtin:sakura-stream";
pub const BUILTIN_ID_MIDNIGHT_JUMP: &str = "builtin:midnight-jump";
pub const BUILTIN_ID_AETHERIA_TECH: &str = "builtin:aetheria-tech";
pub const BUILTIN_ID_MARATHON_ODYSSEY: &str = "builtin:marathon-odyssey";

pub const SAMPLE_SAKURA_STREAM_OSU_V14: &str = r#"osu file format v14

[General]
AudioFilename: sakura_stream.mp3
Mode: 0

[Metadata]
Title:Sakura Stream Warmup
Artist:Yuna Practice
Creator:Yuna
Version:Easy
BeatmapID:9002

[Difficulty]
HPDrainRate:4
CircleSize:3.5
OverallDifficulty:6
ApproachRate:8
SliderMultiplier:1.4
SliderTickRate:1

[TimingPoints]
0,400,4,2,0,100,1,0

[HitObjects]
140,192,400,5,0
200,192,600,1,0
260,192,800,1,0
320,192,1000,1,0
370,150,1200,5,0,L|370:260,2,110
280,260,1800,1,0
220,240,2000,1,0
160,220,2200,1,0
120,170,2400,5,0
180,140,2600,1,0
250,140,2800,1,0
320,170,3000,1,0
"#;

pub const SAMPLE_MIDNIGHT_JUMP_OSU_V14: &str = r#"osu file format v14

[General]
AudioFilename: midnight_jump.mp3
Mode: 0

[Metadata]
Title:Midnight Jump Arcade
Artist:Yuna Practice
Creator:Yuna
Version:Normal
BeatmapID:9003

[Difficulty]
HPDrainRate:5
CircleSize:4
OverallDifficulty:7
ApproachRate:8.8
SliderMultiplier:1.6
SliderTickRate:1

[TimingPoints]
0,342.857,4,2,0,100,1,0

[HitObjects]
110,120,450,5,0
390,120,792,1,0
120,280,1135,1,0
390,280,1478,1,0
256,110,1821,6,0,B|330:190|256:290|180:190,1,190
150,150,2450,5,0
360,150,2621,1,0
360,260,2792,1,0
150,260,2964,1,0
256,192,3350,12,0,4350
"#;

pub const SAMPLE_AETHERIA_TECH_OSU_V14: &str = r#"osu file format v14

[General]
AudioFilename: aetheria_tech.mp3
Mode: 0

[Metadata]
Title:Aetheria Speed Tech
Artist:Yuna Practice
Creator:Yuna
Version:Hard
BeatmapID:9004

[Difficulty]
HPDrainRate:5.5
CircleSize:4.2
OverallDifficulty:8
ApproachRate:9.2
SliderMultiplier:1.8
SliderTickRate:1

[TimingPoints]
0,315.789,4,2,0,100,1,0

[HitObjects]
128,150,400,5,0
176,130,557,1,0
224,130,715,1,0
272,150,873,1,0
320,185,1031,5,0
370,220,1189,1,0
320,260,1347,1,0
260,275,1505,1,0
190,250,1700,6,0,L|340:250,2,150
360,150,2350,5,0
256,192,2650,12,0,3650
"#;

pub const SAMPLE_MARATHON_ODYSSEY_OSU_V14: &str = r#"osu file format v14

[General]
AudioFilename: endless_odyssey.mp3
Mode: 0

[Metadata]
Title:Endless Odyssey Marathon
Artist:Yuna Practice
Creator:Yuna
Version:Marathon 6:30
BeatmapID:9005

[Difficulty]
HPDrainRate:5
CircleSize:4
OverallDifficulty:7.5
ApproachRate:9.0
SliderMultiplier:1.6
SliderTickRate:1

[TimingPoints]
0,352.941,4,2,0,100,1,0

[HitObjects]
140,180,1000,5,0
260,180,35000,1,0
360,220,75000,1,0
256,280,115000,5,0,L|140:200,1,140
180,140,155000,1,0
320,140,195000,1,0
360,240,235000,5,0
220,260,275000,1,0
140,200,315000,1,0
256,192,355000,5,0
256,192,385000,12,0,390000
"#;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuCatalogSource {
    BuiltinDemo,
    LocalFile,
    OnlineMirror,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuCatalogEntry {
    pub id: String,
    pub title: String,
    pub artist: String,
    pub creator: String,
    pub version: String,
    pub source: OsuCatalogSource,
    pub path: Option<String>,
    pub beatmapset_id: Option<u64>,
    pub download_url: Option<String>,
    pub cs: f64,
    pub ar: f64,
    pub od: f64,
    pub hp: f64,
    pub duration_ms: u64,
    pub total_objects: usize,
    pub circles: usize,
    pub sliders: usize,
    pub spinners: usize,
    pub star_rating: Option<f32>,
    pub tags: Vec<String>,
}

impl OsuCatalogEntry {
    pub fn from_summary(
        id: String,
        source: OsuCatalogSource,
        path: Option<String>,
        summary: &OsuBeatmapSummary,
        tags: Vec<String>,
    ) -> Self {
        Self {
            id,
            title: summary.title.clone(),
            artist: summary.artist.clone(),
            creator: summary.creator.clone(),
            version: summary.version.clone(),
            source,
            path,
            beatmapset_id: None,
            download_url: None,
            cs: summary.cs,
            ar: summary.ar,
            od: summary.od,
            hp: summary.hp,
            duration_ms: summary.duration_ms,
            total_objects: summary.total_objects,
            circles: summary.circles,
            sliders: summary.sliders,
            spinners: summary.spinners,
            star_rating: Some(summary.star_rating),
            tags,
        }
    }

    pub fn display_name(&self) -> String {
        format!("{} - {} [{}]", self.artist, self.title, self.version)
    }
}

/// Pure-Rust searchable catalog of built-in calibration maps and local `.osu` beatmaps.
#[derive(Clone, Debug, Default)]
pub struct OsuLibraryIndex {
    entries: Vec<OsuCatalogEntry>,
    seen_paths: HashSet<String>,
    seen_ids: HashSet<String>,
}

impl OsuLibraryIndex {
    pub fn new_with_builtins() -> Self {
        let mut index = Self::default();
        for (id, raw, tags) in [
            (
                BUILTIN_ID_RHYTHM_CALIBRATION,
                SAMPLE_DEMO_OSU_V14,
                vec!["calibration", "balanced", "focused", "demo"],
            ),
            (
                BUILTIN_ID_SAKURA_STREAM,
                SAMPLE_SAKURA_STREAM_OSU_V14,
                vec!["sakura", "chill", "warmup", "easy", "stream"],
            ),
            (
                BUILTIN_ID_MIDNIGHT_JUMP,
                SAMPLE_MIDNIGHT_JUMP_OSU_V14,
                vec!["midnight", "jump", "arcade", "energetic", "normal"],
            ),
            (
                BUILTIN_ID_AETHERIA_TECH,
                SAMPLE_AETHERIA_TECH_OSU_V14,
                vec!["aetheria", "speed", "tech", "energetic", "hard"],
            ),
            (
                BUILTIN_ID_MARATHON_ODYSSEY,
                SAMPLE_MARATHON_ODYSSEY_OSU_V14,
                vec!["odyssey", "marathon", "long", "focused", "endurance"],
            ),
        ] {
            if let Ok(parsed) = OsuBeatmap::parse(raw) {
                let entry = OsuCatalogEntry::from_summary(
                    id.to_owned(),
                    OsuCatalogSource::BuiltinDemo,
                    None,
                    &parsed.summary(),
                    tags.into_iter().map(str::to_owned).collect(),
                );
                index.insert_entry(entry);
            }
        }
        index
    }

    pub fn builtin_content(id: &str) -> Option<&'static str> {
        match id {
            BUILTIN_ID_RHYTHM_CALIBRATION => Some(SAMPLE_DEMO_OSU_V14),
            BUILTIN_ID_SAKURA_STREAM => Some(SAMPLE_SAKURA_STREAM_OSU_V14),
            BUILTIN_ID_MIDNIGHT_JUMP => Some(SAMPLE_MIDNIGHT_JUMP_OSU_V14),
            BUILTIN_ID_AETHERIA_TECH => Some(SAMPLE_AETHERIA_TECH_OSU_V14),
            BUILTIN_ID_MARATHON_ODYSSEY => Some(SAMPLE_MARATHON_ODYSSEY_OSU_V14),
            _ => None,
        }
    }

    pub fn entries(&self) -> &[OsuCatalogEntry] {
        &self.entries
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    pub fn get_by_id(&self, id: &str) -> Option<&OsuCatalogEntry> {
        self.entries.iter().find(|entry| entry.id == id)
    }

    pub fn insert_entry(&mut self, entry: OsuCatalogEntry) -> bool {
        if let Some(ref p) = entry.path
            && !self.seen_paths.insert(p.clone())
        {
            return false;
        }
        if !self.seen_ids.insert(entry.id.clone()) {
            return false;
        }
        self.entries.push(entry);
        true
    }

    pub fn load_cached_entries(&mut self, entries: Vec<OsuCatalogEntry>) -> usize {
        let mut added = 0usize;
        for entry in entries {
            if self.insert_entry(entry) {
                added += 1;
            }
        }
        added
    }

    pub fn has_local_entries(&self) -> bool {
        self.entries
            .iter()
            .any(|entry| entry.source == OsuCatalogSource::LocalFile)
    }

    /// Recursively scans `dir` for `.osu` beatmaps (plus extensionless `osu!lazer`
    /// file store entries beginning with `osu file format v`). Never follows symlinks.
    pub fn scan_directory(&mut self, dir: &Path, max_files: usize) -> usize {
        if !dir.is_dir() || max_files == 0 {
            return 0;
        }
        let mut stack: Vec<(PathBuf, usize)> = vec![(dir.to_path_buf(), 0)];
        let mut inspected = 0usize;
        let mut added = 0usize;

        while let Some((current, depth)) = stack.pop() {
            if inspected >= max_files {
                break;
            }
            let Ok(read_dir) = fs::read_dir(&current) else {
                continue;
            };
            for item in read_dir.flatten() {
                if inspected >= max_files {
                    break;
                }
                let Ok(file_type) = item.file_type() else {
                    continue;
                };
                if file_type.is_symlink() {
                    continue;
                }
                let path = item.path();
                if file_type.is_dir() {
                    if depth < 6 {
                        stack.push((path, depth + 1));
                    }
                    continue;
                }
                if !file_type.is_file() {
                    continue;
                }
                let Ok(meta) = fs::metadata(&path) else {
                    continue;
                };
                if meta.len() < 80 || meta.len() > 1_048_576 {
                    continue;
                }
                if !looks_like_osu_beatmap(&path) {
                    continue;
                }
                inspected += 1;
                let Ok(content) = fs::read_to_string(&path) else {
                    continue;
                };
                let Ok(parsed) = OsuBeatmap::parse(&content) else {
                    continue;
                };
                let clean_path = fs::canonicalize(&path)
                    .unwrap_or(path)
                    .to_string_lossy()
                    .replace('\\', "/");
                let id = format!("local:{:016x}", stable_fnv1a64(&clean_path));
                let summary = parsed.summary();
                let mut tags = vec!["local".to_owned()];
                if summary.star_rating >= 6.5 {
                    tags.push("expert_7_8".to_owned());
                } else if summary.star_rating <= 4.2 {
                    tags.push("chill".to_owned());
                } else {
                    tags.push("focused".to_owned());
                }
                let duration_secs = (summary.duration_ms as f64 / 1000.0).max(1.0);
                let density_nps = summary.total_objects as f64 / duration_secs;
                if summary.ar >= 9.0 || density_nps >= 4.5 || summary.star_rating >= 5.8 {
                    tags.push("energetic".to_owned());
                }
                let entry = OsuCatalogEntry::from_summary(
                    id,
                    OsuCatalogSource::LocalFile,
                    Some(clean_path),
                    &summary,
                    tags,
                );
                if self.insert_entry(entry) {
                    added += 1;
                }
            }
        }
        added
    }

    pub fn search(&self, query: &str, limit: usize) -> Vec<OsuCatalogEntry> {
        let cap = limit.clamp(1, 50);
        let folded_query = fold_for_search(query);
        if folded_query.is_empty() {
            return self.entries.iter().take(cap).cloned().collect();
        }
        let tokens: Vec<&str> = folded_query.split_whitespace().collect();
        let mut scored: Vec<(i32, usize, &OsuCatalogEntry)> = Vec::new();

        for (idx, entry) in self.entries.iter().enumerate() {
            let title = fold_for_search(&entry.title);
            let artist = fold_for_search(&entry.artist);
            let version = fold_for_search(&entry.version);
            let creator = fold_for_search(&entry.creator);
            let tags_joined = entry
                .tags
                .iter()
                .map(|t| fold_for_search(t))
                .collect::<Vec<_>>()
                .join(" ");
            let haystack = format!("{title} {artist} {version} {creator} {tags_joined}");

            let mut score = 0i32;
            if title == folded_query {
                score += 120;
            } else if title.contains(&folded_query) {
                score += 80;
            }
            if artist.contains(&folded_query) {
                score += 45;
            }
            if version.contains(&folded_query) {
                score += 25;
            }
            if tags_joined.contains(&folded_query) {
                score += 20;
            }

            let mut matched_tokens = 0usize;
            for tok in &tokens {
                if haystack.contains(tok) {
                    matched_tokens += 1;
                    score += if title.contains(tok) { 18 } else { 10 };
                }
            }

            if score > 0 && (matched_tokens == tokens.len() || score >= 45) {
                scored.push((score, idx, entry));
            }
        }

        scored.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
        scored
            .into_iter()
            .take(cap)
            .map(|(_, _, e)| e.clone())
            .collect()
    }

    /// Yuna autonomously chooses a fresh song avoiding recently played IDs,
    /// optionally biasing by mood hint (`energetic`, `chill`, `focused`).
    pub fn auto_pick(
        &self,
        recently_played: &[String],
        mood_hint: Option<&str>,
    ) -> Option<OsuCatalogEntry> {
        if self.entries.is_empty() {
            return None;
        }
        let recent_set: HashSet<&str> = recently_played.iter().map(String::as_str).collect();
        let mood_folded = mood_hint.map(fold_for_search).unwrap_or_default();

        let candidates: Vec<&OsuCatalogEntry> = self
            .entries
            .iter()
            .filter(|e| !recent_set.contains(e.id.as_str()))
            .collect();
        let pool: Vec<&OsuCatalogEntry> = if candidates.is_empty() {
            self.entries.iter().collect()
        } else {
            candidates
        };

        if !mood_folded.is_empty()
            && let Some(matched) = pool.iter().find(|entry| {
                entry.tags.iter().any(|t| fold_for_search(t) == mood_folded)
                    || fold_for_search(&entry.version).contains(&mood_folded)
            })
        {
            return Some((*matched).clone());
        }

        // Prefer next unplayed local file if user has custom Songs, otherwise deterministic rotation.
        if let Some(local) = pool
            .iter()
            .find(|e| e.source == OsuCatalogSource::LocalFile)
        {
            return Some((*local).clone());
        }
        pool.first().map(|e| (*e).clone())
    }

    /// Mood-driven beatmap auto-picker preferring unplayed local `.osu` files inside
    /// `min_star..=max_star`, within `max_duration_secs`, and matching mood tags.
    /// Gracefully falls back across criteria so it never returns `None` on a non-empty library.
    pub fn auto_pick_for_mood(
        &self,
        recently_played: &[String],
        mood: &str,
        min_star: f32,
        max_star: f32,
        max_duration_secs: Option<u64>,
    ) -> Option<OsuCatalogEntry> {
        if self.entries.is_empty() {
            return None;
        }
        let recent_set: HashSet<&str> = recently_played.iter().map(String::as_str).collect();
        let lo = min_star.min(max_star);
        let hi = min_star.max(max_star);
        let mid_star = (lo + hi) * 0.5;
        let mood_folded = fold_for_search(mood);
        let preferred_tags = mood_preferred_tags(&mood_folded);

        let mut best: Option<(i64, usize, &OsuCatalogEntry)> = None;

        for (idx, entry) in self.entries.iter().enumerate() {
            let mut score: i64 = 0;

            if !recent_set.contains(entry.id.as_str()) {
                score += 1_000;
            }
            if entry.source == OsuCatalogSource::LocalFile {
                score += 2_000;
            }

            let sr = entry.star_rating.unwrap_or(4.5);
            if sr >= lo && sr <= hi {
                score += 460;
                // Gentle tie-breaker favoring star rating near the center of the requested band.
                let center_dist = ((sr - mid_star).abs() * 10.0).round() as i64;
                score -= center_dist.min(40);
            } else {
                let band_dist = if sr < lo { lo - sr } else { sr - hi };
                score -= ((band_dist * 65.0).round() as i64).min(360);
            }

            if let Some(max_secs) = max_duration_secs {
                let dur_secs = entry.duration_ms.div_ceil(1000);
                if dur_secs <= max_secs {
                    score += 340;
                } else {
                    let over_mins = dur_secs.saturating_sub(max_secs).div_ceil(60) as i64;
                    score -= (over_mins * 35).min(240);
                }
            }

            if !mood_folded.is_empty() {
                let exact_match = entry
                    .tags
                    .iter()
                    .any(|t| fold_for_search(t) == mood_folded)
                    || fold_for_search(&entry.version).contains(&mood_folded);
                let mapped_match = entry.tags.iter().any(|t| {
                    let folded = fold_for_search(t);
                    preferred_tags.contains(&folded.as_str())
                });
                if exact_match {
                    score += 180;
                } else if mapped_match {
                    score += 120;
                }
            }

            let replace = match best {
                None => true,
                Some((best_score, best_idx, _)) => {
                    score > best_score || (score == best_score && idx < best_idx)
                }
            };
            if replace {
                best = Some((score, idx, entry));
            }
        }

        best.map(|(_, _, entry)| entry.clone())
    }
}

fn mood_preferred_tags(mood_folded: &str) -> &'static [&'static str] {
    match mood_folded {
        "sleepy" | "tired" | "chill" | "cozy" | "relaxed" => &["chill", "warmup", "easy"],
        "focused" | "serious" | "competitive" | "tryhard" | "expert" => {
            &["expert_7_8", "focused", "tech", "balanced"]
        }
        "happy" | "excited" | "energetic" | "playful" | "teasing" => {
            &["energetic", "expert_7_8", "jump", "arcade", "speed"]
        }
        "curious" => &["tech", "focused", "energetic"],
        _ => &["focused", "expert_7_8", "balanced"],
    }
}

fn looks_like_osu_beatmap(path: &Path) -> bool {
    if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
        return ext.eq_ignore_ascii_case("osu");
    }
    // osu!lazer stores hashed content files without extensions. Inspect only the first 48 bytes.
    let Ok(mut file) = File::open(path) else {
        return false;
    };
    let mut header = [0u8; 48];
    let Ok(n) = file.read(&mut header) else {
        return false;
    };
    let text = String::from_utf8_lossy(&header[..n]);
    text.trim_start_matches('\u{feff}')
        .starts_with("osu file format v")
}

pub fn fold_for_search(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut prev_space = true;
    for ch in input.trim().chars().flat_map(char::to_lowercase) {
        let mapped = match ch {
            'á' | 'à' | 'ả' | 'ã' | 'ạ' | 'ă' | 'ắ' | 'ằ' | 'ẳ' | 'ẵ' | 'ặ' | 'â' | 'ấ'
            | 'ầ' | 'ẩ' | 'ẫ' | 'ậ' => 'a',
            'đ' => 'd',
            'é' | 'è' | 'ẻ' | 'ẽ' | 'ẹ' | 'ê' | 'ế' | 'ề' | 'ể' | 'ễ' | 'ệ' => 'e',
            'í' | 'ì' | 'ỉ' | 'ĩ' | 'ị' => 'i',
            'ó' | 'ò' | 'ỏ' | 'õ' | 'ọ' | 'ô' | 'ố' | 'ồ' | 'ổ' | 'ỗ' | 'ộ' | 'ơ' | 'ớ'
            | 'ờ' | 'ở' | 'ỡ' | 'ợ' => 'o',
            'ú' | 'ù' | 'ủ' | 'ũ' | 'ụ' | 'ư' | 'ứ' | 'ừ' | 'ử' | 'ữ' | 'ự' => 'u',
            'ý' | 'ỳ' | 'ỷ' | 'ỹ' | 'ỵ' => 'y',
            other if other.is_alphanumeric() => other,
            _ => ' ',
        };
        if mapped == ' ' {
            if !prev_space {
                out.push(' ');
                prev_space = true;
            }
        } else {
            out.push(mapped);
            prev_space = false;
        }
    }
    while out.ends_with(' ') {
        out.pop();
    }
    out
}

fn stable_fnv1a64(text: &str) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    for byte in text.as_bytes() {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn builtins_index_four_maps_and_search_supports_fuzzy_and_diacritics() {
        let lib = OsuLibraryIndex::new_with_builtins();
        assert_eq!(lib.len(), 5);

        let sakura = lib.search("sakura", 10);
        assert!(!sakura.is_empty());
        assert_eq!(sakura[0].id, BUILTIN_ID_SAKURA_STREAM);

        let jump = lib.search("Midnight Jump", 10);
        assert_eq!(jump[0].id, BUILTIN_ID_MIDNIGHT_JUMP);

        let vn_folded = lib.search("Sákùra", 10);
        assert_eq!(vn_folded[0].id, BUILTIN_ID_SAKURA_STREAM);
    }

    #[test]
    fn auto_pick_avoids_recently_played_and_respects_mood_hint() {
        let lib = OsuLibraryIndex::new_with_builtins();
        let chill = lib
            .auto_pick(&[], Some("chill"))
            .expect("chill auto pick");
        assert_eq!(chill.id, BUILTIN_ID_SAKURA_STREAM);

        let next = lib
            .auto_pick(&[BUILTIN_ID_SAKURA_STREAM.to_owned()], Some("energetic"))
            .expect("next energetic pick");
        assert_ne!(next.id, BUILTIN_ID_SAKURA_STREAM);
        assert!(
            next.id == BUILTIN_ID_MIDNIGHT_JUMP || next.id == BUILTIN_ID_AETHERIA_TECH
        );
    }

    #[test]
    fn scans_osu_and_extensionless_lazer_beatmap_files() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("yuna_osu_lib_test_{unique}"));
        let sub = dir.join("pack");
        fs::create_dir_all(&sub).expect("create temp dir");

        let custom_osu = SAMPLE_DEMO_OSU_V14.replace("Title:Rhythm Calibration", "Title:Temp Test Song");
        let lazer_hash_osu =
            SAMPLE_SAKURA_STREAM_OSU_V14.replace("Title:Sakura Stream Warmup", "Title:Lazer Hash Map");
        fs::write(sub.join("song.osu"), custom_osu).expect("write .osu");
        fs::write(sub.join("abcdef1234567890"), lazer_hash_osu).expect("write lazer hash file");
        fs::write(sub.join("ignore.txt"), "not a beatmap").expect("write txt");

        let mut lib = OsuLibraryIndex::new_with_builtins();
        let added = lib.scan_directory(&dir, 50);
        assert_eq!(added, 2);
        assert_eq!(lib.len(), 7);
        assert_eq!(lib.search("Lazer Hash", 5)[0].title, "Lazer Hash Map");
        assert!(lib.search("Lazer Hash", 5)[0].star_rating.is_some());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn auto_pick_for_mood_prefers_unplayed_local_maps_in_star_and_duration_band_with_fallback() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("yuna_osu_mood_pick_{unique}"));
        fs::create_dir_all(&dir).expect("create temp dir");

        let mut expert_map = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Freedom Spark\nArtist:Yuna Local\nVersion:Expert 7.5\n[Difficulty]\nHPDrainRate:6\nCircleSize:4.2\nOverallDifficulty:9\nApproachRate:9.6\nSliderMultiplier:1.8\nSliderTickRate:1\n[TimingPoints]\n0,300,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..64u64 {
            let (x, y) = match i % 4 {
                0 => (96, 80),
                1 => (416, 110),
                2 => (120, 310),
                _ => (400, 290),
            };
            expert_map.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 150));
        }

        let mut chill_map = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Midnight Rain\nArtist:Yuna Local\nVersion:Chill\n[Difficulty]\nHPDrainRate:3.5\nCircleSize:3.5\nOverallDifficulty:5\nApproachRate:7.5\nSliderMultiplier:1.4\nSliderTickRate:1\n[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..24u64 {
            let x = 180 + (i % 4) * 40;
            let y = 170 + ((i / 4) % 2) * 35;
            chill_map.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 260));
        }

        fs::write(dir.join("freedom_spark.osu"), expert_map).expect("write expert");
        fs::write(dir.join("midnight_rain.osu"), chill_map).expect("write chill");

        let mut lib = OsuLibraryIndex::new_with_builtins();
        let added = lib.scan_directory(&dir, 50);
        assert_eq!(added, 2);

        let expert_entry = lib.search("Freedom Spark", 5).pop().expect("expert entry");
        assert!(expert_entry.tags.contains(&"expert_7_8".to_owned()));
        assert!(expert_entry.star_rating.unwrap_or(0.0) >= 6.5);

        let chill_entry = lib.search("Midnight Rain", 5).pop().expect("chill entry");
        assert!(chill_entry.tags.contains(&"chill".to_owned()));
        assert!(chill_entry.star_rating.unwrap_or(9.9) <= 4.2);

        // Focused 7-8★ pick chooses unplayed local 7.5★ map.
        let picked_expert = lib
            .auto_pick_for_mood(&[], "focused", 6.5, 8.5, Some(300))
            .expect("expert pick");
        assert_eq!(picked_expert.id, expert_entry.id);

        // Sleepy / chill 1-4.2★ pick chooses unplayed local chill map.
        let picked_chill = lib
            .auto_pick_for_mood(&[], "sleepy", 1.0, 4.2, Some(300))
            .expect("chill pick");
        assert_eq!(picked_chill.id, chill_entry.id);

        // Recently played avoidance: once expert_entry is played, next pick avoids it.
        let picked_next = lib
            .auto_pick_for_mood(
                std::slice::from_ref(&expert_entry.id),
                "focused",
                6.5,
                8.5,
                Some(300),
            )
            .expect("fallback next pick");
        assert_ne!(picked_next.id, expert_entry.id);

        // Graceful fallback: even if EVERY entry is recently played and band is 11.5..12.0★,
        // auto_pick_for_mood still returns Some(...) on a non-empty library.
        let all_ids: Vec<String> = lib.entries().iter().map(|e| e.id.clone()).collect();
        let fallback = lib.auto_pick_for_mood(&all_ids, "energetic", 11.5, 12.0, Some(1));
        assert!(fallback.is_some());

        let _ = fs::remove_dir_all(&dir);
    }
}

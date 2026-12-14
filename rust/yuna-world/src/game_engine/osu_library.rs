use std::{
    collections::{HashMap, HashSet},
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
    #[serde(default)]
    pub md5: Option<String>,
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
            md5: None,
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

    /// Builds a concise, disambiguated `osu!lazer` Song Select search query targeting
    /// this exact beatmap difficulty (`title` + `version` + `creator`).
    pub fn lazer_search_query(&self) -> String {
        let mut parts: Vec<&str> = Vec::new();
        let title = self.title.trim();
        let version = self.version.trim();
        let creator = self.creator.trim();
        if !title.is_empty() {
            parts.push(title);
        }
        if !version.is_empty()
            && !version.eq_ignore_ascii_case("normal")
            && !version.eq_ignore_ascii_case("hard")
            && !version.eq_ignore_ascii_case("insane")
        {
            parts.push(version);
        } else if !creator.is_empty() && !creator.eq_ignore_ascii_case("unknown") {
            parts.push(creator);
            if !version.is_empty() {
                parts.push(version);
            }
        }
        parts.join(" ").chars().take(90).collect()
    }
}

/// Pure-Rust searchable catalog of built-in calibration maps and local `.osu` beatmaps.
#[derive(Clone, Debug, Default)]
pub struct OsuLibraryIndex {
    entries: Vec<OsuCatalogEntry>,
    seen_paths: HashSet<String>,
    seen_ids: HashSet<String>,
    by_md5: HashMap<String, usize>,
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

    pub fn get_by_md5(&self, md5: &str) -> Option<&OsuCatalogEntry> {
        let key = md5.trim().to_ascii_lowercase();
        if key.is_empty() {
            return None;
        }
        self.by_md5.get(&key).and_then(|&idx| self.entries.get(idx))
    }

    /// Resolves a local beatmap by exact MD5 checksum first, then by exact `(title, version)`
    /// (with optional `artist` tiebreaker) so `tosu` live telemetry always loads the exact `.osu`.
    pub fn resolve_live_beatmap(
        &self,
        md5: Option<&str>,
        title: Option<&str>,
        version: Option<&str>,
        artist: Option<&str>,
    ) -> Option<&OsuCatalogEntry> {
        if let Some(hash) = md5
            && let Some(found) = self.get_by_md5(hash)
        {
            return Some(found);
        }
        // A search result is not a playback identity. Older caches can lack MD5,
        // so require a unique exact metadata match and verify its file on load.
        let title = title?.trim();
        if title.is_empty() {
            return None;
        }
        let mut matches = self.entries.iter().filter(|entry| {
            entry.source == OsuCatalogSource::LocalFile
                && same_map_field(title, &entry.title)
                && version.is_none_or(|v| v.trim().is_empty() || same_map_field(v, &entry.version))
                && artist.is_none_or(|a| a.trim().is_empty() || same_map_field(a, &entry.artist))
                && !matches!((md5, entry.md5.as_deref()), (Some(a), Some(b))
                    if !a.trim().is_empty() && !a.trim().eq_ignore_ascii_case(b))
        });
        let candidate = matches.next()?;
        matches.next().is_none().then_some(candidate)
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
        let idx = self.entries.len();
        if let Some(ref hash) = entry.md5 {
            let norm = hash.trim().to_ascii_lowercase();
            if !norm.is_empty() {
                self.by_md5.insert(norm, idx);
            }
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
        // Re-scanning an older library also upgrades its missing checksums. A
        // duplicate path would otherwise be discarded by insert_entry forever.
        let mut missing_hashes: HashMap<String, usize> = self.entries.iter().enumerate()
            .filter(|(_, e)| e.source == OsuCatalogSource::LocalFile && e.md5.is_none())
            .filter_map(|(idx, e)| e.path.clone().map(|p| (p, idx)))
            .collect();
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
                let Ok(bytes) = fs::read(&path) else {
                    continue;
                };
                let Ok(content) = String::from_utf8(bytes.clone()) else {
                    continue;
                };
                let Ok(parsed) = OsuBeatmap::parse(&content) else {
                    continue;
                };
                let md5 = md5_hex(&bytes);
                let clean_path = fs::canonicalize(&path)
                    .unwrap_or(path)
                    .to_string_lossy()
                    .replace('\\', "/");
                if let Some(idx) = missing_hashes.remove(&clean_path) {
                    self.entries[idx].md5 = Some(md5.clone());
                    self.by_md5.insert(md5, idx);
                    continue;
                }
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
                let mut entry = OsuCatalogEntry::from_summary(
                    id,
                    OsuCatalogSource::LocalFile,
                    Some(clean_path),
                    &summary,
                    tags,
                );
                entry.md5 = Some(md5);
                if let Some(sid) = parsed.metadata.beatmapset_id.filter(|&v| v > 0) {
                    entry.beatmapset_id = Some(sid as u64);
                }
                if self.insert_entry(entry) {
                    added += 1;
                }
            }
        }
        added
    }

    pub fn search(&self, query: &str, limit: usize) -> Vec<OsuCatalogEntry> {
        self.search_filtered(query, limit, false)
    }

    pub fn search_filtered(
        &self,
        query: &str,
        limit: usize,
        exclude_builtins: bool,
    ) -> Vec<OsuCatalogEntry> {
        let cap = limit.clamp(1, 50);
        let folded_query = fold_for_search(query);
        if folded_query.is_empty() {
            return self
                .entries
                .iter()
                .filter(|e| !exclude_builtins || e.source != OsuCatalogSource::BuiltinDemo)
                .take(cap)
                .cloned()
                .collect();
        }
        let tokens: Vec<&str> = folded_query.split_whitespace().collect();
        let mut scored: Vec<(i32, usize, &OsuCatalogEntry)> = Vec::new();

        for (idx, entry) in self.entries.iter().enumerate() {
            if exclude_builtins && entry.source == OsuCatalogSource::BuiltinDemo {
                continue;
            }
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
            if entry.source == OsuCatalogSource::LocalFile {
                score += 15;
            }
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

            if score > 15 && (matched_tokens == tokens.len() || score >= 60) {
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
        self.auto_pick_for_mood_filtered(
            recently_played,
            mood,
            min_star,
            max_star,
            max_duration_secs,
            false,
        )
    }

    pub fn auto_pick_for_mood_filtered(
        &self,
        recently_played: &[String],
        mood: &str,
        min_star: f32,
        max_star: f32,
        max_duration_secs: Option<u64>,
        exclude_builtins: bool,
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
            if exclude_builtins && entry.source == OsuCatalogSource::BuiltinDemo {
                continue;
            }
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

pub(crate) fn same_map_field(a: &str, b: &str) -> bool {
    let folded = fold_for_search(a);
    a.trim().eq_ignore_ascii_case(b.trim()) || (!folded.is_empty() && folded == fold_for_search(b))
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

/// Pure-Rust RFC 1321 MD5 hex digest matching `osu!lazer` / `osu!stable` / `tosu`
/// `beatmap.checksum` without adding any external Cargo dependency.
pub fn md5_hex(data: &[u8]) -> String {
    const S: [u32; 64] = [
        7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
        5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
        4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
        6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
    ];
    const K: [u32; 64] = [
        0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
        0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
        0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
        0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
        0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
        0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
        0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
        0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
    ];

    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg = Vec::with_capacity(data.len() + 72);
    msg.extend_from_slice(data);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_le_bytes());

    let mut a0: u32 = 0x67452301;
    let mut b0: u32 = 0xefcdab89;
    let mut c0: u32 = 0x98badcfe;
    let mut d0: u32 = 0x10325476;

    for chunk in msg.as_chunks::<64>().0 {
        let mut m = [0u32; 16];
        for (i, word) in chunk.as_chunks::<4>().0.iter().enumerate() {
            m[i] = u32::from_le_bytes(*word);
        }
        let (mut a, mut b, mut c, mut d) = (a0, b0, c0, d0);
        for i in 0..64 {
            let (f, g) = if i < 16 {
                ((b & c) | ((!b) & d), i)
            } else if i < 32 {
                ((d & b) | ((!d) & c), (5 * i + 1) % 16)
            } else if i < 48 {
                (b ^ c ^ d, (3 * i + 5) % 16)
            } else {
                (c ^ (b | (!d)), (7 * i) % 16)
            };
            let temp = d;
            d = c;
            c = b;
            let sum = a.wrapping_add(f).wrapping_add(K[i]).wrapping_add(m[g]);
            b = b.wrapping_add(sum.rotate_left(S[i]));
            a = temp;
        }
        a0 = a0.wrapping_add(a);
        b0 = b0.wrapping_add(b);
        c0 = c0.wrapping_add(c);
        d0 = d0.wrapping_add(d);
    }

    let mut out = String::with_capacity(32);
    for w in [a0, b0, c0, d0] {
        for byte in w.to_le_bytes() {
            use std::fmt::Write;
            let _ = write!(out, "{byte:02x}");
        }
    }
    out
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

    #[test]
    fn md5_hasher_matches_rfc1321_and_resolves_live_beatmap_excluding_builtins() {
        assert_eq!(md5_hex(b""), "d41d8cd98f00b204e9800998ecf8427e");
        assert_eq!(md5_hex(b"abc"), "900150983cd24fb0d6963f7d28e17f72");
        assert_eq!(
            md5_hex(b"message digest"),
            "f96b697d7cb7938d525a2f31aaf161d0"
        );

        let dir = std::env::temp_dir().join(format!(
            "yuna_osu_md5_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).expect("create dir");
        let raw_osu = "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Harumachi Clover\nArtist:Will Stetson\nVersion:Fiery's Extreme\n[Difficulty]\nHPDrainRate:5\nCircleSize:4\nOverallDifficulty:8\nApproachRate:9.2\nSliderMultiplier:1.6\n[TimingPoints]\n0,400,4,2,0,100,1,0\n[HitObjects]\n256,192,500,1,0\n";
        let expected_md5 = md5_hex(raw_osu.as_bytes());
        fs::write(dir.join("harumachi.osu"), raw_osu).expect("write osu");

        let mut lib = OsuLibraryIndex::new_with_builtins();
        assert_eq!(lib.scan_directory(&dir, 10), 1);

        // Live-filtered search must exclude BuiltinDemo maps.
        let live_entries = lib.search_filtered("", 20, true);
        assert_eq!(live_entries.len(), 1);
        assert_eq!(live_entries[0].title, "Harumachi Clover");
        assert_eq!(live_entries[0].md5.as_deref(), Some(expected_md5.as_str()));

        // Resolve by exact MD5 takes O(1) priority.
        let resolved_md5 = lib
            .resolve_live_beatmap(Some(&expected_md5), None, None, None)
            .expect("resolve by md5");
        assert_eq!(resolved_md5.title, "Harumachi Clover");
        assert_eq!(resolved_md5.lazer_search_query(), "Harumachi Clover Fiery's Extreme");

        // Resolve by Title + Version fallback works too.
        let resolved_tv = lib
            .resolve_live_beatmap(None, Some("Harumachi Clover"), Some("Fiery's Extreme"), None)
            .expect("resolve by title+version");
        assert_eq!(resolved_tv.id, resolved_md5.id);
        assert!(lib.resolve_live_beatmap(None, Some("Harumachi Clover"), Some("Hard"),
            Some("Will Stetson")).is_none());
        assert!(lib.resolve_live_beatmap(Some("different"), Some("Harumachi Clover"),
            Some("Fiery's Extreme"), None).is_none());
        let mut legacy = resolved_tv.clone();
        legacy.md5 = None;
        let mut old_lib = OsuLibraryIndex::new_with_builtins();
        old_lib.load_cached_entries(vec![legacy]);
        assert_eq!(old_lib.scan_directory(&dir, 10), 0);
        assert_eq!(old_lib.get_by_md5(&expected_md5).unwrap().id, resolved_tv.id);

        let mut other = resolved_tv.clone();
        other.version = "Hard".into();
        other.id = "second".into();
        other.path = None;
        other.md5 = None;
        assert!(lib.insert_entry(other));
        assert!(lib.resolve_live_beatmap(None, Some("Harumachi Clover"), None, None).is_none());

        let _ = fs::remove_dir_all(&dir);
    }
}

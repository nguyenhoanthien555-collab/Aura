//! Optional read-only trace on a local library. No game, keyboard or mouse required.
use yuna_world::game_engine::{
    osu_beatmap::{HitObjectKind, OsuActiveMods, OsuBeatmap},
    osu_library::OsuCatalogEntry,
    osu_player::{LiveTimelinePlan, OsuAimProfile},
};

#[test]
#[ignore = "requires YUNA_OSU_REPLAY_CACHE pointing to an existing local library"]
fn measure_live_plan_on_local_maps() {
    let path = std::env::var("YUNA_OSU_REPLAY_CACHE").expect("set YUNA_OSU_REPLAY_CACHE");
    let mut cache: serde_json::Value =
        serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    let entries: Vec<OsuCatalogEntry> = serde_json::from_value(cache["entries"].take()).unwrap();
    let mut maps = 0;
    let mut notes = 0;
    let mut outside = 0;
    let mut off_time = 0;
    let mut total_error_ms = 0.0;
    let mut far = 0;
    let mut profile = OsuAimProfile::default();
    profile.skill.humanize = true;
    profile.skill.seed = 20261214;
    let mods = OsuActiveMods::default();
    for entry in entries {
        if !entry.star_rating.is_some_and(|s| (7.0..=8.0).contains(&s)) {
            continue;
        }
        let Some(path) = entry.path else { continue };
        let Ok(raw) = std::fs::read_to_string(path) else { continue };
        let Ok(map) = OsuBeatmap::parse(&raw) else { continue };
        let plan = LiveTimelinePlan::build(&map, &profile, mods);
        let prepared = map.prepared_for_play(mods);
        let radius = prepared.difficulty.circle_radius_osu_px();
        for press in plan.key_events().iter().filter(|e| e.is_down) {
            let obj = &prepared.hit_objects[press.note_index];
            if matches!(obj.kind, HitObjectKind::Spinner { .. }) {
                continue;
            }
            let (x, y) = plan.cursor_position_at(press.at_ms);
            let distance = (x - obj.x).hypot(y - obj.y);
            let error = (press.at_ms - obj.time_ms as f64).abs();
            notes += 1;
            total_error_ms += error;
            outside += usize::from(distance > radius);
            far += usize::from(distance > 0.5 * radius);
            off_time += usize::from(error > prepared.difficulty.hit_window_300_ms());
        }
        maps += 1;
        if maps == 50 {
            break;
        }
    }
    assert!(maps > 0 && notes > 0);
    println!(
        "maps={maps} heads={notes} outside={outside} beyond_half_radius={far} outside_hit300_window={off_time} mean_abs_ms={:.3}",
        total_error_ms / notes as f64
    );
}

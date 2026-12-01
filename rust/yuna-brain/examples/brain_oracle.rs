use serde::Deserialize;
use std::io::{self, BufRead};
use yuna_brain::{
    composer::{BrainConfig, BrainEngine, CurrentAppContext, TurnInput},
    consistency::ConsistencyConfig,
    mood::{mood_hint, parse_mood},
    persona::{Message, PersonaConfig, render, resolve_with_config},
    style::{StyleConfig, opener_of, prompt_hint, style_reply},
    validator::validate,
};

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Request {
    Persona {
        #[serde(default)]
        history: Vec<Message>,
        text: String,
        #[serde(default)]
        config: PersonaConfig,
    },
    Mood {
        name: String,
    },
    Consistency {
        messages: usize,
        #[serde(default)]
        config: ConsistencyConfig,
    },
    Style {
        text: String,
        #[serde(default)]
        mood: String,
        #[serde(default)]
        has_recent_openers: bool,
        #[serde(default)]
        config: StyleConfig,
    },
    Validate {
        #[serde(default)]
        history: Vec<Message>,
        user_text: String,
        reply: String,
        #[serde(default)]
        persona_config: PersonaConfig,
    },
    Compose {
        static_system: Option<String>,
        #[serde(default)]
        history: Vec<Message>,
        user_text: String,
        #[serde(default)]
        mood: String,
        #[serde(default)]
        has_recent_openers: bool,
        temporal: Option<Vec<String>>,
        #[serde(default)]
        memory_lines: Vec<String>,
        app_label: Option<String>,
        app_package: Option<String>,
        app_activity: Option<String>,
        screen_note: Option<String>,
        #[serde(default)]
        config: Box<BrainConfig>,
    },
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).map(String::as_str) == Some("--bench") {
        let rounds: usize = args
            .get(2)
            .and_then(|s| s.parse().ok())
            .unwrap_or(1000);
        let engine = BrainEngine::new(BrainConfig {
            persona: PersonaConfig {
                enabled: true,
                default_style: Some("cau_to".into()),
                brainrot_ceiling: Some(0.2),
                humor_ceiling: Some(0.6),
            },
            enable_time: false,
            ..BrainConfig::full_native()
        });
        let history = vec![
            Message { role: "user".into(), content: "cậu ơi".into() },
            Message { role: "assistant".into(), content: "tớ đây".into() },
            Message { role: "user".into(), content: "cậu ơi".into() },
            Message { role: "assistant".into(), content: "tớ đây".into() },
            Message { role: "user".into(), content: "cậu ơi".into() },
            Message { role: "assistant".into(), content: "tớ đây".into() },
        ];
        let memories = vec!["Owner uses Katana 15".to_owned()];
        let sample_users = [
            "cậu xem giúp tớ đoạn code này bị traceback rồi",
            "BROOO NÓ CHẠY RỒI",
            "mệt quá bro ơi, fix lỗi mãi chưa xong",
            "đừng gọi tớ là bro, gọi tớ là cậu",
        ];
        let sample_replies = [
            "Certainly! Tao thấy mày làm tốt lắm, còn `tao_count` giữ nguyên 💀 😭 😂. I hope this helps!",
            "Of course, cậu thử lại đi. Cậu xem log nhé. Cậu ổn chưa? Let me know if you need anything else.",
        ];
        let started = std::time::Instant::now();
        let mut checksum: usize = 0;
        for i in 0..rounds {
            let user_text = sample_users[i % sample_users.len()];
            let raw_reply = sample_replies[i % sample_replies.len()];
            let prepared = engine.prepare_turn(TurnInput {
                static_system: Some("===== SYSTEM =====\nStanding rules.\n\n===== PERSONALITY =====\nName: Aura"),
                history: &history,
                user_text,
                mood: yuna_brain::mood::Mood::Curious,
                has_recent_openers: true,
                temporal_override: None,
                memory_lines: &memories,
                current_app: None,
            });
            let final_reply = engine.finalize_reply(raw_reply, prepared.persona.as_ref());
            checksum = checksum
                .wrapping_add(prepared.system_prompt.as_ref().map_or(0, String::len))
                .wrapping_add(final_reply.len());
        }
        let elapsed_ms = started.elapsed().as_secs_f64() * 1000.0;
        println!(
            "{}",
            serde_json::json!({
                "rounds": rounds,
                "rust_in_process_ms": (elapsed_ms * 100.0).round() / 100.0,
                "checksum": checksum,
            })
        );
        return Ok(());
    }
    for line in io::stdin().lock().lines() {
        let req: Request = serde_json::from_str(&line?)?;
        let out = match req {
            Request::Persona {
                history,
                text,
                config,
            } => {
                let state = resolve_with_config(&history, &text, &config);
                let prompt = state.as_ref().map(render).unwrap_or_default();
                serde_json::json!({"state": state, "prompt": prompt})
            }
            Request::Mood { name } => {
                let mood = parse_mood(&name);
                serde_json::json!({"mood": mood.as_str(), "hint": mood_hint(mood)})
            }
            Request::Consistency { messages, config } => {
                serde_json::json!({"anchor": config.anchor(messages)})
            }
            Request::Style {
                text,
                mood,
                has_recent_openers,
                config,
            } => {
                let parsed_mood = parse_mood(&mood);
                let styled = style_reply(&config, &text);
                serde_json::json!({
                    "prompt_hint": prompt_hint(&config, parsed_mood, has_recent_openers),
                    "styled": styled,
                    "opener": opener_of(&styled),
                })
            }
            Request::Validate {
                history,
                user_text,
                reply,
                persona_config,
            } => {
                let state = resolve_with_config(&history, &user_text, &persona_config);
                let validated = validate(&reply, state.as_ref());
                serde_json::json!({"validated": validated})
            }
            Request::Compose {
                static_system,
                history,
                user_text,
                mood,
                has_recent_openers,
                temporal,
                memory_lines,
                app_label,
                app_package,
                app_activity,
                screen_note,
                config,
            } => {
                let engine = BrainEngine::new(*config);
                let app = if app_label.is_some() || app_package.is_some() {
                    Some(CurrentAppContext {
                        label: app_label.unwrap_or_default(),
                        package: app_package.unwrap_or_default(),
                        activity: app_activity.unwrap_or_default(),
                        screen_note: screen_note.unwrap_or_default(),
                    })
                } else {
                    None
                };
                let prepared = engine.prepare_turn(TurnInput {
                    static_system: static_system.as_deref(),
                    history: &history,
                    user_text: &user_text,
                    mood: parse_mood(&mood),
                    has_recent_openers,
                    temporal_override: temporal.as_deref(),
                    memory_lines: &memory_lines,
                    current_app: app.as_ref(),
                });
                serde_json::json!({"system_prompt": prepared.system_prompt})
            }
        };
        println!("{out}");
    }
    Ok(())
}

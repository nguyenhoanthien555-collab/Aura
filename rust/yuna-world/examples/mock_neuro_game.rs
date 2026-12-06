//! Mock turn-based game client speaking the `VedalAI/neuro-sdk` WebSocket JSON protocol.
//!
//! Run without arguments for a self-contained loopback demonstration, or pass `--url ws://127.0.0.1:8012/ws/neuro`
//! to connect to a live `yuna-transport` `/ws/neuro` server.

use std::time::Instant;

use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tokio::net::TcpListener;
use tokio_tungstenite::{accept_async, connect_async, tungstenite::Message};
use yuna_world::neuro_sdk::{ForcePriority, NeuroEvent, NeuroSession};

const GAME_NAME: &str = "YunaArenaMock";

#[derive(Debug)]
struct GameState {
    turn: u32,
    player_hp: i32,
    boss_hp: i32,
}

impl GameState {
    fn new() -> Self {
        Self {
            turn: 1,
            player_hp: 10,
            boss_hp: 8,
        }
    }

    fn apply_move(&mut self, mv: &str) -> Result<String, String> {
        match mv {
            "strike" => {
                self.boss_hp = (self.boss_hp - 4).max(0);
                self.turn += 1;
                Ok(format!(
                    "Strike dealt 4 dmg! Boss HP: {}, Player HP: {}",
                    self.boss_hp, self.player_hp
                ))
            }
            "guard" => {
                self.player_hp = (self.player_hp + 1).min(12);
                self.turn += 1;
                Ok(format!(
                    "Guarded and recovered +1 HP! Player HP: {}, Boss HP: {}",
                    self.player_hp, self.boss_hp
                ))
            }
            "heal" => {
                self.player_hp = (self.player_hp + 3).min(12);
                self.turn += 1;
                Ok(format!(
                    "Healed +3 HP! Player HP: {}, Boss HP: {}",
                    self.player_hp, self.boss_hp
                ))
            }
            other => Err(format!("Illegal move `{other}`")),
        }
    }
}

async fn run_mock_game_client(url: &str) -> Result<(), Box<dyn std::error::Error>> {
    let started = Instant::now();
    let (mut ws, _) = connect_async(url).await?;

    // 1. Startup
    ws.send(Message::Text(
        json!({
            "command": "startup",
            "game": GAME_NAME
        })
        .to_string()
        .into(),
    ))
    .await?;

    // 2. Register turn-based actions with strict JSON schema
    ws.send(Message::Text(
        json!({
            "command": "actions/register",
            "game": GAME_NAME,
            "data": {
                "actions": [
                    {
                        "name": "take_turn",
                        "description": "Execute a turn-based combat move",
                        "schema": {
                            "type": "object",
                            "properties": {
                                "move": {
                                    "type": "string",
                                    "enum": ["strike", "guard", "heal"]
                                }
                            },
                            "required": ["move"],
                            "additionalProperties": false
                        }
                    }
                ]
            }
        })
        .to_string()
        .into(),
    ))
    .await?;

    let mut game = GameState::new();
    while game.boss_hp > 0 && game.turn <= 3 {
        ws.send(Message::Text(
            json!({
                "command": "context",
                "game": GAME_NAME,
                "data": {
                    "message": format!(
                        "Turn {}: Player HP={}, Boss HP={}",
                        game.turn, game.player_hp, game.boss_hp
                    ),
                    "silent": true
                }
            })
            .to_string()
            .into(),
        ))
        .await?;

        ws.send(Message::Text(
            json!({
                "command": "actions/force",
                "game": GAME_NAME,
                "data": {
                    "state": format!("turn={},boss_hp={}", game.turn, game.boss_hp),
                    "query": "Pick a move (`strike`, `guard`, `heal`) to advance the turn.",
                    "ephemeral_context": false,
                    "action_names": ["take_turn"],
                    "priority": ForcePriority::High
                }
            })
            .to_string()
            .into(),
        ))
        .await?;

        // Await outbound `action` command from Yuna / Neuro server
        let Some(frame) = ws.next().await else {
            return Err("WebSocket closed before action arrived".into());
        };
        let text = frame?.into_text()?;
        let msg: Value = serde_json::from_str(&text)?;
        if msg["command"] != "action" {
            return Err(format!("Unexpected server command: {msg}").into());
        }

        let action_id = msg["data"]["id"].as_str().ok_or("missing action id")?;
        let raw_args = msg["data"]["data"]
            .as_str()
            .ok_or("missing JSON-encoded action.data string")?;
        let parsed_args: Value = serde_json::from_str(raw_args)?;
        let mv = parsed_args["move"].as_str().unwrap_or("unknown");

        let (success, result_msg) = match game.apply_move(mv) {
            Ok(summary) => (true, summary),
            Err(err) => (false, err),
        };

        ws.send(Message::Text(
            json!({
                "command": "action/result",
                "game": GAME_NAME,
                "data": {
                    "id": action_id,
                    "success": success,
                    "message": result_msg
                }
            })
            .to_string()
            .into(),
        ))
        .await?;

        println!(
            "[mock_neuro_game] turn completed in {:.2?} -> {result_msg}",
            started.elapsed()
        );
    }

    ws.send(Message::Text(
        json!({
            "command": "actions/unregister",
            "game": GAME_NAME,
            "data": { "action_names": ["take_turn"] }
        })
        .to_string()
        .into(),
    ))
    .await?;

    ws.close(None).await?;
    println!(
        "[mock_neuro_game] match finished cleanly in {:.2?} (boss_hp={})",
        started.elapsed(),
        game.boss_hp
    );
    Ok(())
}

async fn run_self_test_loopback() -> Result<(), Box<dyn std::error::Error>> {
    let listener = TcpListener::bind("127.0.0.1:0").await?;
    let addr = listener.local_addr()?;
    let url = format!("ws://{addr}/ws/neuro");

    let server_task = tokio::spawn(async move {
        let (stream, _) = listener.accept().await.unwrap();
        let mut ws = accept_async(stream).await.unwrap();
        let mut session = NeuroSession::new();

        while let Some(Ok(msg)) = ws.next().await {
            if let Message::Text(text) = msg {
                let events = session.handle_json(&text).unwrap();
                for event in events {
                    if let NeuroEvent::ForceRequested { .. } = event {
                        let outbound = session
                            .dispatch_action("take_turn", Some(&json!({ "move": "strike" })))
                            .unwrap();
                        ws.send(Message::Text(outbound.to_json_string().unwrap().into()))
                            .await
                            .unwrap();
                    }
                }
            } else if matches!(msg, Message::Close(_)) {
                break;
            }
        }
    });

    run_mock_game_client(&url).await?;
    server_task.await?;
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let url = std::env::args()
        .skip_while(|arg| arg != "--url")
        .nth(1);
    match url {
        Some(target) => run_mock_game_client(&target).await,
        None => run_self_test_loopback().await,
    }
}

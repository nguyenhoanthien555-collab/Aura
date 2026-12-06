use serde::Deserialize;
use std::io::{self, BufRead};
use yuna_brain::persona::{Message, render, resolve};

#[derive(Deserialize)]
struct Input {
    #[serde(default)]
    history: Vec<Message>,
    text: String,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    for line in io::stdin().lock().lines() {
        let input: Input = serde_json::from_str(&line?)?;
        let state = resolve(&input.history, &input.text);
        println!(
            "{}",
            serde_json::json!({"state": state, "prompt": render(&state)})
        );
    }
    Ok(())
}

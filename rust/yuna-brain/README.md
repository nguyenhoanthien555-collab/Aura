# Native Brain prompt assets

The native providers load trusted prompt text through this crate at startup.
A precomposed UTF-8 file keeps its original bytes. A directory supplies the
existing editable `system.md` and `personality.md` assets, composed in that
order with the Python `PromptBuilder` system-section format.

Missing individual assets and empty files contribute no section. A whitespace
file contributes its section header, matching Python. Loading rejects invalid
UTF-8, an empty result, and input or rendered output beyond 64 KiB.

The provider retains the resulting text for its lifetime. Its local fallback
shares that text. Restart the listener to load edited assets.

The optional local-provider persona path also derives pronoun style, addressing
preferences and context mode from each turn's text and completed history.
It uses the default Python persona settings. The Python-oracle comparison
checks the state fields and rendered paragraph. Runtime-configured pronoun
defaults and dial ceilings require a later integration step.

Prompt language and lexical tables live in `prompts/native-persona.json`,
compiled into the versioned binary. Mood, memory, tools and the reply
consistency guard still use their existing application paths.

Run the native unit checks and the Python payload comparison from the workspace.

```powershell
cargo test --locked -p yuna-brain
python -m scripts.verify_native_personality_assets target/release/yuna-transport.exe
```

The comparison exercises REST and WebSocket against a local model fixture.
It checks the repository assets, Unicode and whitespace, missing assets,
the separation of system text from user input, and edits after startup.

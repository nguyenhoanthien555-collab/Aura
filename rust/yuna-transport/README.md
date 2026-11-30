# Rust chat transport preview

The preview runs a fixed provider on IPv4 loopback. It exercises the
Android-facing text chat contract on `POST /api/chat` and
`GET /api/chat/stream`. The REST response identifies its provider as
`fixture` with `source_verified: false`. Production service wiring is a
later phase.

## Run and verify

```powershell
cargo test --locked -p yuna-transport
python -m scripts.record_rust_chat_contract --check rust/yuna-transport/tests/fixtures/chat.json
cargo run --locked --release -p yuna-transport
```

The stand-alone executable listens on `127.0.0.1:8012` by default.
`YUNA_TRANSPORT_PORT` can change the port. With `YUNA_TRANSPORT_TOKEN`
configured, REST uses a Bearer header and streaming also accepts the
legacy query token. A supplied Authorization header is authoritative.
The contract recorder mounts the existing FastAPI routers around the
fixed reply and an in-memory session manager.

REST supports both plain text and the structured text request shape.
WebSocket emits `started`, zero-based `chunk` frames and a terminal
`complete` or `error`. The preview also accepts `interrupt` and closes
the turn after `interrupted`. The comparison covers properties parsed by
the Android text client. Tool consent, phone egress, verifier events and
persistent conversation state are outside the preview.

The default preview admits eight concurrent turns/sockets and bounds
input at 1 MiB and accumulated reply text at 128 KiB. A socket awaiting
its first message uses a slot until it receives the request or times
out. Provider fragments are pulled directly as the socket becomes
writable. Disconnect, interruption and shutdown drop the active stream.

## Compare loopback latency

```powershell
cargo build --locked --release -p yuna-transport
python -m scripts.benchmark_rust_chat_transport target/release/yuna-transport.exe
```

The benchmark starts both fixture servers on ephemeral loopback ports
and checks the reply and ordered chunks on each turn. HTTP times include
a request and full body on a reused connection. WebSocket timings begin
after the upgrade, at the first client message. These are measurements of
fixture transport latency.

## Connect to the existing Brain

Set `YUNA_TRANSPORT_UPSTREAM_PORT` to the port of your FastAPI instance
on `127.0.0.1`, then start the Rust executable on a different loopback
port. This opt-in mode relays only the two chat routes. FastAPI continues
to own authentication, sessions, prompts, provider selection, tool consent
and persistence. Use the same credentials you use for FastAPI.

```powershell
$env:YUNA_TRANSPORT_UPSTREAM_PORT = '8000'
cargo run --locked --release -p yuna-transport
```

The relay preserves REST status and chat error headers and carries WebSocket
frames in both directions. It makes one upstream attempt per request, with
no automatic retries or redirects. The default capacity is eight concurrent
turns. Request bodies and individual WebSocket messages are capped at 1 MiB.
The bridge has a 120-second total relay deadline. A disconnected client can
close the upstream socket, but Python may finish a synchronous provider call
that already started. The bridge never certifies whether a timed-out turn
committed. The repository's production startup still runs FastAPI directly.

```powershell
cargo build --locked -p yuna-transport
python -m scripts.verify_rust_chat_bridge target/debug/yuna-transport.exe
python -m scripts.benchmark_rust_chat_transport target/release/yuna-transport.exe --with-bridge
```

The verifier runs the real `ConversationManager` with a deterministic
provider and in-memory transcript. It checks one generation per request
and one pair of transcript writes per successful turn. The optional
benchmark measures the extra loopback hop using identical fixture replies.
It does not call an external model.

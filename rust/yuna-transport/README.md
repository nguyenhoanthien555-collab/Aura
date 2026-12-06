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
A newer admitted turn with the same session ID also cancels the older
native turn. The older REST turn returns HTTP 409 with
`turn_interrupted`; the older WebSocket emits `interrupted`.
FastAPI remains responsible for turn lifecycle in bridge mode.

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

Measure startup, process working set, CPU time and concurrent REST with
the same text fixture:

```powershell
python -m scripts.benchmark_rust_runtime_resources target/release/yuna-transport.exe
```

The resource probe uses 1, 8 and 16 clients with distinct session IDs.
Its results describe the stand-alone fixture servers.

## Connect to the existing Brain

Set `YUNA_TRANSPORT_UPSTREAM_PORT` to the port of your FastAPI instance
on `127.0.0.1`, then start the Rust executable on a different loopback
port. This opt-in mode relays the two chat routes and the
`/api/health` and `/api/ready` probes. FastAPI continues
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
Health and readiness use a separate two-request capacity and a three-second
deadline so chat saturation leaves space for status checks.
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


## Run a local OpenAI-compatible model

Configure both `YUNA_LOCAL_PROVIDER_PORT` and `YUNA_LOCAL_PROVIDER_MODEL`
to enable the native text preview. The port must belong to a model server
on IPv4 loopback serving `/v1/chat/completions`. Start it separately from
Yuna and leave `YUNA_TRANSPORT_UPSTREAM_PORT` unset for this mode.

```powershell
$env:YUNA_LOCAL_PROVIDER_PORT = '8088'
$env:YUNA_LOCAL_PROVIDER_MODEL = 'your-local-model'
cargo run --locked --release -p yuna-transport
```

The preview sends one user-role text message and streams SSE asynchronously
for both chat routes. It reports incomplete provider streams as errors,
caps response bytes and rejects tool payloads. Images require the explicit
vision option below. A model-reported
context overflow becomes `context_length_exceeded`. The preview does its
own text generation without Python's personality, memory, provider
routing or tools. Use the FastAPI bridge for those application behaviors.

To measure a GGUF model using a compatible llama.cpp Windows build, run
the harness with the native transport, llama-server, and the model file.

```powershell
python -m scripts.benchmark_local_chat_provider target/release/yuna-transport.exe path/to/llama-server.exe path/to/model.gguf
```

The benchmark compares direct FastAPI and the bridge using the same
ConversationManager, Python provider, model, prompt and sampling settings.
The native text route is a smoke check with a shorter request and has
different prompt content. The harness writes timing and parity summaries.

Set `YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE` to a trusted UTF-8 Markdown
file to attach it as the native model's system message. Rust loads it at
startup, up to 64 KiB, and sends each chat message in the user role. The
benchmark accepts the equivalent `--native-system-prompt path/to/file.md`
for standalone testing. This previews the role boundary for Brain migration.

The same setting also accepts a directory containing `system.md` and
`personality.md`. For the repository assets, set
`YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE=prompts`. Native Brain composes
these sections using the Python prompt format. The Gemini and Groq
system-prompt settings accept the same directory form. Each provider keeps
the loaded text for its lifetime, including local fallback.
Run `python -m scripts.verify_native_personality_assets target/release/yuna-transport.exe`
to compare the actual REST and WebSocket payloads with Python.

Set `YUNA_LOCAL_PROVIDER_HISTORY=1` to retain native text exchanges in
memory. Reuse the same session ID across REST and WebSocket. History has
a limit of 64 recently completed sessions, with up to eight complete
exchanges and 16 KiB per session. A completed generation joins history
when the server accepts its final reply, before sending it to the client.
Failed and superseded turns never enter history. A single exchange that
exceeds the byte limit clears the session history. History is reset on
restart. The model's own context limit still applies.

```powershell
python -m scripts.verify_native_chat_history target/release/yuna-transport.exe path/to/llama-server.exe path/to/model.gguf
```

The report also counts the prompt sent by Brain with llama.cpp's own
chat template and tokenizer. Use `--cache-prompt` to measure repeated
requests with provider-side prompt caching. Add `--varied-prompts` to
rotate six user messages while keeping the same Brain prefix.

Use `--structured-python-prompt` to compare the opt-in structured Python
Brain prompt. The existing text rendering is preserved for callers that
consume a string. Compatible providers use explicit roles and the harness
reports reply hashes and the tokenizer audit for comparison.

## Optional local model failover

Set `YUNA_LOCAL_PROVIDER_PERSONA=1` to derive the per-turn persona with
the existing default Python rules. It adds a PERSONA section after the
configured static system text. Use `YUNA_LOCAL_PROVIDER_HISTORY=1` or the
existing transcript reader for continuity across completed turns. Local
fallback receives the same text and history. Each session resolves its
own state. The option requires native local inference.

Run `python -m scripts.verify_native_persona_turns target/release/yuna-transport.exe`
to check complete Python payload parity across REST, WebSocket, two sessions,
and local provider failover.

Set both `YUNA_LOCAL_PROVIDER_FALLBACK_PORT` and
`YUNA_LOCAL_PROVIDER_FALLBACK_MODEL` to select a second loopback model
server. When enabled, the primary has half of the turn timeout to
produce its first text. Before that text, provider unavailability or
timeout can select the fallback with the same system prompt and complete
session history. Context overflow and unsupported requests return their
normal errors. After any text is accepted, the chosen stream owns the
turn through completion or failure. Both attempts share one deadline.
The final response identifies the serving provider.

Add `--failover` to `scripts.verify_native_chat_history` to exercise
the fallback with a real local model and an unavailable primary port.

Set `YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB` to read completed conversation
pairs from the existing SQLite transcript. This requires a nonempty
`YUNA_TRANSPORT_TOKEN` and runs only in native local inference mode.
The reader uses the authenticated turn's session ID and prepends legacy
pairs within the same 8-pair and 16 KiB prompt history limits. Native turns
still use the separate in-process history when enabled and leave the
legacy database read-only. An unavailable read after startup leaves the
other native context available.

Add `--legacy-fixture` to the local history verifier to create and check
a disposable SQLite transcript. It can also exercise the fallback.

### Persist completed native turns

To exercise writes, point `YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB` at an
initialized SQLite copy and set `YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT=1`.
Use one native transport process for this file and leave
`YUNA_LOCAL_PROVIDER_HISTORY` unset. The native routes load history from
the database. A complete REST or WebSocket turn writes both text rows
before its successful terminal response. A superseded or interrupted
generation leaves no rows when cancellation wins before acceptance.
A failed write returns the existing chat error.

Run `python -m scripts.verify_rust_persisted_transcript target/debug/yuna-transport.exe`
to exercise restart, cancellation and rollback. The optional
`--source path/to/memory.db` also rehearses against an online backup
and verifies the original schema and row digests.

## Local vision

Set `YUNA_LOCAL_PROVIDER_VISION=1` for a loopback model that supports
inline images. When failover is configured, both models should support
the same image inputs. Both chat routes accept base64 JPEG or PNG
under the request body cap, with a 720 KiB decoded limit and a maximum
of 8 million pixels. Only validated inline data is sent to the model.
Conversation history retains text only.

```powershell
python -m scripts.verify_native_chat_vision target/release/yuna-transport.exe path/to/llama-server.exe path/to/model.gguf path/to/mmproj.gguf
```

The verifier generates red and blue fixtures and checks their local
REST and WebSocket responses. [llama.cpp multimodal setup](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)

## Native text context budget

When the local llama.cpp build provides
`/v1/chat/completions/input_tokens`, set
`YUNA_LOCAL_PROVIDER_DIRECT_TOKEN_COUNT=1` alongside the context
window. The model server renders the chat and counts tokens in one
request per candidate. Upstreams that respond 404, 405 or 501 use
the existing two-request path for the rest of that turn. Other
errors propagate. The output reserve and truncation policy are
the same in both paths.

To compare both paths against the same model, run
`python -m scripts.benchmark_native_token_budget` with the Rust
binary, llama.cpp executable, GGUF and trusted system prompt file.

Set `YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW` to the llama.cpp model
server's per-slot context window in tokens. The native text preview
uses the same server's chat template and tokenizer before inference,
reserves 128 output tokens, and discards oldest complete exchanges
until the request fits. The system message and current input stay
intact. If those alone exceed the budget, the turn returns
`context_length_exceeded`. These additional loopback calls are opt-in
and share the turn deadline. With failover enabled, use a context
window supported by both model servers. Multimodal budgeting remains
with the inference server.

Use `--context-window 256 --legacy-fixture` with
`scripts.verify_native_chat_history` to verify the budget against
a real llama.cpp model with a synthetic legacy transcript.

## Optional Groq text preview

Build with `cargo build --locked -p yuna-transport --features cloud-groq`.
To start the localhost preview, set `YUNA_GROQ_MODEL`, `GROQ_API_KEY`,
and a separate inbound `YUNA_TRANSPORT_TOKEN`. If configured,
`YUNA_GROQ_SYSTEM_PROMPT_FILE` is loaded locally at startup and included
in each request. Use a text chat model supported by the Groq API.

The preview sends the current text and optional system prompt over HTTPS
to Groq's fixed chat-completions endpoint. It keeps local transcript
history, images, request IDs and other context on the host. Image input
and returned tool-call frames fail with the transport's existing errors.
Groq is a separate startup mode from the FastAPI bridge and local
inference. The default build and production provider routing are unchanged.
[Groq Chat Completions API](https://console.groq.com/docs/api-reference)

The cloud feature tests use a synthetic key and an SSE fixture on
loopback. They require no Groq account or network calls to the provider.

## Optional Gemini preview

Build with `cargo build --locked -p yuna-transport --features cloud-gemini`.
Set `YUNA_GEMINI_MODEL`, `GEMINI_API_KEY` and a distinct
`YUNA_TRANSPORT_TOKEN` to serve the existing REST and WebSocket chat
routes on loopback. This is a separate mode from local inference,
Groq, and the FastAPI relay. The Google API key travels in a sensitive
header to the fixed Gemini HTTPS endpoint.

Use `YUNA_GEMINI_SYSTEM_PROMPT_FILE` to load the editable system prompt,
`YUNA_GEMINI_HISTORY=1` to keep bounded per-session text history in
memory, and `YUNA_GEMINI_VISION=1` for JPEG and PNG on a model that
supports images. Only the current turn's validated image is sent.
Readiness reports configuration. Text streams complete on Gemini
finish reasons and suppress thought parts and function calls.

To use a loopback fallback before any reply is emitted, also set
`YUNA_GEMINI_FALLBACK_LOCAL_PORT` and `YUNA_GEMINI_FALLBACK_LOCAL_MODEL`.
The fallback gets the same system prompt, supported vision and bounded
history. Provider content blocks and unsupported frames are terminal.

The Windows release candidate includes both hosted adapters via
`cloud-providers`. Local wire fixtures cover Gemini without an API key.
The wire format follows the [Gemini generate content API](https://ai.google.dev/api/generate-content).

## Reuse a local model's prompt prefix

For llama.cpp, set `YUNA_LOCAL_PROVIDER_CACHE_PROMPT=1` for the native
local provider. With the FastAPI Brain, configure
`llm.custom_prompt_cache: true` for a Custom provider on loopback.
An omitted setting uses the inference server's default. Use `0` or
`false` to disable reuse explicitly. Hosted providers retain their
existing request format.

For the native local provider, set `YUNA_LOCAL_PROVIDER_WARM_PREFIX=1`
with `YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE` to prefill the static
system prefix on startup. The primary model receives one synthetic
turn with a one-token output cap. Startup waits up to 15 seconds for
this request, then starts the preview even if prefill failed. The
warm-up publishes no chat message and does not touch conversation
history. First-request results depend on the model retaining the prefix
until the first user turn.

llama.cpp can reuse the model state for identical starting tokens and
evaluate the remaining suffix. Prompt contents and sampling settings
stay the same. Repeat responses can still vary by model and GPU backend.
[llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/b12774/tools/server/README.md)

```powershell
python -m scripts.benchmark_local_chat_provider target/release/yuna-transport.exe path/to/llama-server.exe path/to/model.gguf --compare-request-cache --varied-prompts --turns 24
```

The comparison uses Rust Bridge and the Python Brain for both modes.
It reports initial warm-up separately from measured requests and checks
reply digests, first-chunk latency and time to the complete reply.

Use `python -m scripts.benchmark_native_prefix` with the Rust binary,
llama.cpp binary, GGUF and one system prompt file to measure the first
native WebSocket reply. Each sample uses a fresh local model server.
The report includes Rust process startup and verifies reply digests.

Add `--slot-restore` to rehearse restoring the static prompt from a
llama.cpp slot file. The benchmark saves a freshly started model
before sending any chat request, restores into new model processes
and removes its scratch directory at the end. The report measures
restore time and compares reply digests. This experiment requires
the llama.cpp slot-saving API.

Native REST and WebSocket completion logs report the first-chunk
duration. When the local model includes timing metadata in the
SSE stream, the provider logs cached and evaluated prompt tokens,
prefill and generation times after receiving the stream terminator.
The fields contain numeric timings and counts.

Use `python -m scripts.benchmark_native_model_stages` with the Rust
binary, llama.cpp binary, GGUF and a trusted system prompt to compare
prefill, generation and client-visible latency with cache off and on.
It requires matching reply digests and reports aggregate times and
token counts. Add `--repeat-one` to report the exact-repeat workload.

## Standalone health and readiness

`GET /api/health` uses the same bearer authentication as chat and
returns the Android health fields. `GET /api/ready` is a separate
unauthenticated probe. In local mode it queries the model server's
loopback `/health` endpoint with a two-second deadline. A configured
fallback can satisfy readiness when the primary is unavailable. These
probes have separate capacity from chat. In fixture and hosted modes,
readiness reports whether the provider was configured and instantiated.
No hosted inference request is made for a readiness probe.

## Optional Android read routes

With `YUNA_TRANSPORT_UPSTREAM_PORT` set, set
`YUNA_TRANSPORT_ANDROID_READS=1` to relay the Android GET routes for
settings, providers, memory, sync and system telemetry. FastAPI validates
the bearer token and query parameters. The bridge has independent read
capacity, a ten-second deadline, an 8 KiB query cap and an 8 MiB response
cap. Responses specify `Cache-Control: no-store`.

## Optional Android notification routes

With `YUNA_TRANSPORT_UPSTREAM_PORT` set, set
`YUNA_TRANSPORT_ANDROID_NOTIFICATIONS=1` to relay the existing
`GET /api/notifications`, `POST /api/notifications/claim` and
`POST /api/notifications/acknowledge` handlers. FastAPI authenticates
and applies the existing outbox semantics. The notification relay
admits two requests at once, with a ten-second deadline, an 8 KiB
query and JSON body cap, and an 8 MiB response cap.
Responses specify `Cache-Control: no-store`. A proxy failure leaves
the client to follow the existing lease and acknowledgement behavior.

Run `python -m scripts.verify_rust_notification_bridge target/debug/yuna-transport.exe`
with the autonomy wheel installed to exercise lease recovery and
acknowledgement across a FastAPI restart on a disposable database.
Pass `--emulator emulator-5554` with the debug and instrumentation
APKs installed on a dedicated API 33+ emulator and notification
permission granted. This also runs Android WorkManager, inspects the
active Android notification, and verifies the SQLite delivery receipt.

## Optional Android sync writes

Set `YUNA_TRANSPORT_ANDROID_SYNC_WRITES=1` in loopback bridge mode
to relay registration, event push and acknowledgement, and conflict
resolution. Pair it with the Android reads option to make all seven
Android sync routes available. The bridge admits two concurrent sync
writes with a ten-second deadline, an 8 MiB body and response cap, and
no automatic retry. FastAPI retains event validation and SQLite
ownership. Conflict IDs support letters, digits, underscores and
hyphens, including IDs issued by the existing conflict store.

Run `python -m scripts.verify_rust_sync_bridge target/debug/yuna-transport.exe`
to verify these routes against FastAPI and an isolated sync database.

## Optional Android memory writes

Set `YUNA_TRANSPORT_ANDROID_MEMORY_WRITES=1` in bridge mode
to relay the Android fact, entity, relation, episode deletion,
and memory purge operations. Pair it with the Android reads option
to expose the corresponding Android read routes. FastAPI applies
its existing authentication, validation and storage rules. The
bridge admits two writes, with a ten-second deadline, a 128 KiB
request cap and an 8 MiB response cap.

Run `python -m scripts.verify_rust_memory_bridge target/debug/yuna-transport.exe`
to exercise these operations on an isolated database, including UTF-8
entity names, encoded query filters and a category-scoped purge.

## Optional Android settings and provider writes

Set `YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES=1` in bridge mode
for settings patch and reset, the provider test and provider key
management. The bridge forwards the existing bearer authentication
and JSON body to FastAPI over loopback. It admits two concurrent
requests, caps incoming bodies at 128 KiB and responses at 8 MiB,
and applies a ten-second deadline.

Run `python -m scripts.verify_rust_settings_bridge target/debug/yuna-transport.exe`
to exercise these operations with disposable configuration, an
offline provider probe and a synthetic key.

## Optional Android screen and device endpoints

Set `YUNA_TRANSPORT_ANDROID_SCREEN=1` to relay structured screen
observations and multipart image uploads through FastAPI. Screen
processing and consent settings are handled by the existing server.
The bridge allows two concurrent screen requests and provides a 1 MiB
JSON or 9 MiB multipart body cap. The upload deadline is 120 seconds,
with 60 seconds to read the incoming body. FastAPI applies its own
image size and type limits.

Set `YUNA_TRANSPORT_ANDROID_DEVICE=1` for the existing Android device
poll, result and agent-step endpoints. The two polling slots are
independent of the two results and agent-step slots. The 35-second
relay deadline covers the server's 30-second polling option. FastAPI
continues to apply the existing run and execution policies.

Run `python -m scripts.verify_rust_device_bridge target/debug/yuna-transport.exe`
for a synthetic image upload, concurrent long polls and an offline
agent step with session ownership enforced.

## Android bridge preview

All Android HTTP routes and the chat WebSocket are available when
the bridge route options are enabled together, with FastAPI listening
on the configured loopback upstream port.

```powershell
$env:YUNA_TRANSPORT_UPSTREAM_PORT = '8000'
$env:YUNA_TRANSPORT_ANDROID_READS = '1'
$env:YUNA_TRANSPORT_ANDROID_NOTIFICATIONS = '1'
$env:YUNA_TRANSPORT_ANDROID_SYNC_WRITES = '1'
$env:YUNA_TRANSPORT_ANDROID_MEMORY_WRITES = '1'
$env:YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES = '1'
$env:YUNA_TRANSPORT_ANDROID_SCREEN = '1'
$env:YUNA_TRANSPORT_ANDROID_DEVICE = '1'
target/release/yuna-transport.exe
```

The default listener is `127.0.0.1:8012`. Android running on the
standard local emulator can reach it at `http://10.0.2.2:8012`.
The app continues using the bearer token configured on FastAPI.
Run `python -m scripts.verify_full_android_bridge target/release/yuna-transport.exe --lifespan`
to start FastAPI with a disposable configuration and an offline provider.
The rehearsal checks every Android authorization response, readiness,
authenticated chat and authenticated reads with all route options enabled.
Add `--local-model-port <port> --local-model-alias <alias>` to send the
test chat to an existing loopback OpenAI-compatible model with cache
enabled through the Python Brain.
Add `--restart-bridge` to stop the Rust listener, exercise authenticated
chat directly against the same running FastAPI, and restart the listener
on its original port. The smoke checks readiness, chat and settings after
the restart. The Windows candidate CI runs this rehearsal from the ZIP.

## Windows release candidate

The Windows native CI job builds the transport and all six Maturin
wheels, verifies the bundle, and runs the full FastAPI lifespan smoke
using the extracted binary. The archive contains the executable, the
six Windows x64 wheels and a manifest with per-file SHA-256 digests.
The Python backend, configuration, model files and app data are supplied
by the deployment environment.

To assemble a candidate from a release build and its wheelhouse:

```powershell
python -m scripts.package_rust_windows_release package target/release/yuna-transport.exe target/wheelhouse target/yuna-windows-x64.zip
python -m scripts.package_rust_windows_release verify target/yuna-windows-x64.zip
```

Build from the same source checkout before packaging. The manifest
records that checkout's commit. Verification checks archive integrity.

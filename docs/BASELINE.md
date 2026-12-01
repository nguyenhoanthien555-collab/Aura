# Yuna Rust migration baseline

The development baseline is `9caf0eb65ac3c8c50d33e3f23c69388850e135a2`.
The plan's earlier source snapshot was `6e470a3`. The measurements here
use the local development baseline and the stacked migration branches.

## Compatibility inventory

| Boundary | Contract at baseline | Migration evidence |
| --- | --- | --- |
| HTTP and WebSocket chat | FastAPI response and error fields, session and request IDs, ordered text chunks, complete and interrupt frames | FastAPI fixture replay, Android JVM suite, loopback chat, health and readiness bridge |
| Brain | ConversationManager, editable personality files, provider routing, optional vision and tools, current model prompts | Explicit role tests, six-prompt Python oracle, native local text and session lifecycle |
| SQLite | Python owns the transcript, memory, task and sync tables | Read-only SQLx inventory and online-backup migration rehearsal |
| Autonomy | Python policy, send ledger, task and recovery logic, notification polling | Existing daemon cadence parity and optional Rust scheduler, durable outbox lease tests |
| Voice | Python Whisper and TTS providers, event-driven voice and avatar interfaces | Windows capture and playback wheels, synthetic PCM tests and real output probe |
| World | Avatar state and expressions in Python, installed Warudo scene uses iFacialMocap | Wire parity, model-mapped VMC loopback and playback-timed mouth events |
| Agent | Registry and capability checks, task approval fingerprints, execution and verification | Scoped approval tests, Python is the execution authority |

The Android JVM baseline passed 493 tests. The broad Python base run had
4,071 passes, 22 failures, three skips and one deselection. The structured
prompt comparison had 4,105 passes and the same 22 failing test IDs.
Both runs excluded two modules with pre-existing collection errors,
`test_cognitive_phase16_omni_mesh.py` and `test_mesh_relay_stress.py`.

`python -m scripts.record_android_route_inventory` matched all 36 Retrofit
HTTP operations against 80 FastAPI OpenAPI operations after normalizing path
parameter names. The bridge covers health and chat from that inventory, plus
the separate Android chat WebSocket and the server readiness probe. The
remaining 34 Retrofit operations group into agent (1), device (2), memory
(12), notifications (1), providers (5), screen (2), settings (3), sync (7),
and system (1). This count verifies route declarations. The loopback bridge
smoke separately verifies chat, health, and readiness status and bodies.

The optional notification delivery slice adds two matched Retrofit POST
operations to FastAPI, bringing the inventory to 38 Android operations and
82 OpenAPI operations. Both new operations use the existing FastAPI service.

An optional read-only slice forwards 11 additional Retrofit operations
in settings, provider status, memory, sync and telemetry, with 25
Retrofit operations still served directly by FastAPI. Loopback acceptance
compares authenticated settings and memory JSON byte for byte and checks
that query validation, missing credentials and write methods are handled
consistently with the bridge's documented route scope.

The separate notification relay adds the three supported notification
operations. With both bridge options enabled, the verified route maps
cover 16 of 38 Android HTTP operations and route the remaining 22
directly to FastAPI. The sync-write option adds four more operations.
Those three options cover 20 Android operations, including all seven
sync routes. Enabling the fourth option for memory writes brings total
coverage to 28 of 38 Android HTTP operations. The settings and provider
option adds five operations. The screen and device options cover the
remaining five. All 38 Android HTTP operations and the chat WebSocket
can now pass through the opt-in Rust bridge. The route inventory checks
Retrofit declarations against FastAPI OpenAPI and the Rust allowlists.
With every route option enabled on one Windows release listener,
38 concurrent-method checks matched FastAPI's status, challenge header
and body for unauthenticated requests. Additional non-Android routes
remained outside the bridge.

## Latency references

The loopback comparison replayed the same deterministic text fixture.
REST includes reading the full response body. WebSocket first-chunk
latency starts after the upgrade, at the first chat frame sent.

| Fixture measurement | FastAPI median | Rust median | FastAPI p95 | Rust p95 |
| --- | ---: | ---: | ---: | ---: |
| REST complete | 0.692 ms | 0.355 ms | 0.808 ms | 0.519 ms |
| WebSocket first chunk | 0.339 ms | 0.163 ms | 0.514 ms | 0.302 ms |
| WebSocket complete | 0.738 ms | 0.213 ms | 0.915 ms | 0.334 ms |

One separate run measured process working set, startup through the first
listener log, and concurrent REST. The load generated distinct sessions
and 25 requests per client. It ran the fixture on Windows while a
Python regression suite was active on the host.

| Process or load metric | FastAPI fixture | Rust fixture |
| --- | ---: | ---: |
| Listener startup | 906.91 ms | 32.14 ms |
| Idle working set | 64.74 MiB | 5.70 MiB |
| Peak working set at 16 clients | 67.97 MiB | 7.15 MiB |
| Server CPU time at 16 clients | 187.50 ms | 31.25 ms |
| Successful response p95 at 8 clients | 7.087 ms | 6.409 ms |
| Successful response p95 at 16 clients | 18.133 ms | 22.080 ms |

Both servers returned 400 successful replies at 16 clients. This
fast fixture did not exhaust Rust's eight-turn capacity. The Rust
transport tests separately hold active slots open to verify admission
rejection. Windows CPU accounting is coarse in short intervals.

A follow-up after the performance changes ran 100 requests per client
with the deterministic fixture. At 16 concurrent clients, each server
returned 1,600 successful replies. FastAPI p95 was 17.006 ms and Rust p95
was 15.989 ms. Idle working sets were 64.54 MiB and 6.18 MiB,
respectively. This run excluded model inference.

A separate inference comparison used the same Qwen3 4B GGUF, llama.cpp
b12774 Vulkan backend, sampling settings and Python Brain prompt through
both direct FastAPI and the Rust bridge. Reply digests matched in every
paired run. The model's own tokenizer counted 6,417 prompt tokens, with
1,647 tokens free after reserving 128 output tokens in an 8,192-token
context. The native text preview sent a shorter prompt, so its model
timings are excluded from this comparison.

| WebSocket first chunk | Direct median | Rust bridge median | Direct p95 | Rust bridge p95 |
| --- | ---: | ---: | ---: | ---: |
| Prompt cache disabled, 6 turns per path | 2,390.325 ms | 2,360.231 ms | 2,432.131 ms | 2,463.426 ms |
| Repeated prompt with cache enabled, 12 turns per path | 35.458 ms | 25.871 ms | 48.731 ms | 39.170 ms |

The per-request cache A/B kept the Rust bridge, Python Brain, Qwen3 4B
Q4_K_M, llama.cpp b12774, temperature 0 and output cap of 128 fixed.
Each mode ran 24 turns across six prompts, with up to 6,425 tokens in
the audited input and one initial request reported separately. Vulkan
produced matching input and reply digests in both modes.

| Vulkan WebSocket latency | Cache off median | Cache on median | Cache off p95 | Cache on p95 |
| --- | ---: | ---: | ---: | ---: |
| First chunk | 2,496.060 ms | 62.980 ms | 9,699.008 ms | 75.107 ms |
| Complete reply | 2,600.014 ms | 171.080 ms | 9,768.506 ms | 866.338 ms |

The measured speedups were 39.63× for median first chunk and 129.14×
for p95 first chunk, with 15.20× for median complete reply. These
comparisons apply to the measured warm cache and cache-disabled paths.
CUDA reached 41.143 ms median first chunk with cache enabled. Its
input digests matched across modes and its reply digests differed,
so it did not pass the same parity check.

The Windows release at `812fe0f` repeated the 24-turn-per-mode Vulkan
comparison across the same six prompts. Both input and reply digests
matched. Median first chunk fell from 2,271.406 ms to 59.478 ms
(38.19×). Its p95 fell from 2,452.196 ms to 74.899 ms (32.74×).
Median complete reply fell from 2,419.849 ms to 167.835 ms (14.42×).
The earlier 129.14× p95 ratio did not repeat.

An independent native text benchmark compared the context-budget route
that counts tokens in one request with the existing template and
tokenizer requests. On Qwen3 4B and llama.cpp b12774 Vulkan, 24 matched
preflights returned identical counts (3,347–3,372 tokens). Preflight
median fell from 8.318 ms to 6.448 ms and p95 from 9.940 ms to 8.723 ms.
Warm native streams had matching reply digests across 24 pairs. Median
first chunk moved from 35.742 ms to 33.948 ms and p95 from 47.533 ms
to 49.983 ms. These figures measure the optional context check with
prefix caching enabled in both modes.

Five fresh Vulkan model processes per mode measured first native chat
with the same 27,401-character system prompt and greeting. Startup
prefill kept all reply digests equal. The median first chunk fell
from 2,318.658 ms to 52.053 ms (44.54× after the listener was ready).
Median time to complete reply fell from 2,387.925 ms to 122.422 ms.
Median Rust listener startup rose from 27.592 ms to 2,425.488 ms.
The per-run startup-plus-first-chunk median was 2,346.687 ms without
prefill and 2,475.379 ms with prefill. Warming moves the cost of the
first prompt evaluation into startup.

The static slot recovery rehearsal used five fresh Qwen3 processes
per mode on Vulkan. The model-ready-to-first-chunk aggregate
was 1,851.856 ms cold and 362.987 ms with slot restore (5.10×).
The restoration took 272.228 ms median and the first chat chunk
arrived in 49.332 ms after the Rust listener was ready. Reply digests
matched both the cold and startup prefill variants. The disposable
slot file contained 5,598 synthetic prefill tokens and used
825,549,172 bytes. Model load time was measured outside this interval.

The release binary also reported llama.cpp prefill and generation
times while the WebSocket client measured delivery. With the same
Qwen3 4B model, static system prompt and 24 turns per mode across six
questions, reply digests matched.

| Native Vulkan latency | Cache off median | Cache on median | Cache off p95 | Cache on p95 |
| --- | ---: | ---: | ---: | ---: |
| Model prefill | 1,899.153 ms | 37.205 ms | 2,063.120 ms | 38.805 ms |
| Client first chunk | 1,906.017 ms | 43.261 ms | 2,070.250 ms | 44.824 ms |
| Client complete reply | 2,063.955 ms | 156.764 ms | 2,632.498 ms | 636.445 ms |

The model reused 5,584–5,603 tokens with the cache enabled. Median
generation time was 114.274 ms with cache disabled and 111.858 ms
with cache enabled. The varied workload measured 51.05× median
prefill and 44.06× median time to the first chunk.

With the extracted Windows candidate `37abbc3`, an exact-repeat
workload ran 12 turns per cache mode with matching reply digests.
Median prefill went from 1,770.458 ms to 16.983 ms (104.25×).
Client first-chunk median went from 1,777.964 ms to 23.123 ms
(76.89×), with p95 from 3,133.645 ms to 23.927 ms (130.97×).
Median generation remained near 65 ms. The exact-repeat workload
had one distinct prompt. The varied workload above had six.
Rerunning the exact-repeat command yielded 104.38× median prefill,
77.54× median first chunk, and 128.48× p95 first chunk, with reply
digests still equal.

The memory rehearsal verified 1,052 row digests across 29 legacy tables,
including repeat application of the additive index migration. With 400
eligible synthetic vectors, hybrid retrieval p95 was 1.571 ms over 120
calls, excluding embedding generation. The native notification outbox
enqueue, claim and acknowledgement p95 was 4.708 ms over 100 calls.
Audio conversion p95 was 0.429 ms for one second of synthetic stereo PCM.
WASAPI directly played a local fixture and the ephemeral UDP receiver
observed the mouth close 25.68 ms after the interruption request in one run.
The desktop VMC expression path delivered 40 alternating mood changes to
a local UDP receiver with 31.248 ms median and 32.187 ms p95. Its shutdown
neutral frame reached that receiver in 0.106 ms in one run. These timings
end at UDP reception.

The optional hybrid Memory pipeline ran the existing ten-query semantic
fixture through both retrievers on the same migrated SQLite copy. Each
backend handled 200 timed calls using the same local hashing provider and
clock. Both returned Recall@3 of 0.708, Precision@3 of 0.562 and mean
noise@3 of 1.0. Python hybrid p95 was 1.325 ms and Rust hybrid p95 was
0.392 ms. These figures include query embedding and ranking on the
ten-memory fixture. A separate runtime read on a migrated legacy copy
preserved all 1,052 original rows across 29 tables, and both the source
file and the migrated copy remained byte-identical during that read.

Two controlled before-and-after runs used the same 120 measured queries
per build on a local fixture with 393 synthetic episodes of 8 KiB each.
Fetching full episodes after semantic ranking lowered the median query
time from 19.925 to 2.805 ms and from 20.425 to 2.190 ms. Both builds
returned the same ordered top ten, including the full content. This test
measures SQLite retrieval. It uses two-dimensional vectors and excludes
provider embeddings and prompt assembly.

## Reproduce

The existing scripts and crate READMEs identify the runnable benchmarks.
Local run reports are stored under the ignored `test_tmp/` directory.

- [Rust fixture, Brain bridge and inference benchmarks](../rust/yuna-transport/README.md)
- [SQLite read-only inventory and migration rehearsal](../rust/yuna-memory/README.md)
- [Scheduler and durable notification benchmark](../rust/yuna-autonomy/README.md)
- [Audio conversion and device probes](../rust/yuna-voice/README.md)
- [Warudo packet contracts](../rust/yuna-world/README.md)

## Release acceptance

The Windows Rust workspace has native extensions with Python fallback,
an Axum bridge, and a standalone local inference preview. Production
still starts FastAPI. Android remains Kotlin, and the optional
bridge continues to call FastAPI for the underlying services.

| Phase | Verified | Pending for production migration |
| --- | --- | --- |
| Foundation | Native streaming, temporal and sync wheels, contract tests, CI definitions | Release integration against the owner's current working tree |
| Runtime and Brain | All Android HTTP operations declared in the bridge, chat relay, health and readiness, native Qwen3 and SmolVLM, Groq and Gemini wire fixtures, context limits, failover, prefix caching | Physical Android deployment rehearsal, live hosted-provider parity and full Python Brain behavior, including tools and persistent writes |
| Memory | Additive migration rehearsal, hybrid retrieval with Python fallback, opt-in atomic native transcript completion | Applying the index to deployment data, real embedding quality and parity for the remaining production memory writes |
| Autonomy | Leased notification delivery, bounded scheduler, atomic send history, process-exit recovery, optional persistent simulated routine, Android API 35 emulator delivery | Physical-device notification acceptance, long-running soak and richer simulated activities |
| Voice | Windows PCM conversion and output, streaming sentences, activity-driven interruption during manual capture, cancellation and device-loss fixtures | Physical input, echo cancellation, continuous duplex and a matched provider/hardware run |
| World and Agent | VMC expression and mouth packets on loopback, shutdown reset, Python durable consent checks | Rendering in the target Warudo scene, native tool parity and renderer motion mappings |
| Python retirement | Working compatibility paths | Cutover and removal after the outstanding parity checks |

The broad fallback run through the World integration had 4,132 passes
and the same 22 failing IDs as the baseline, with the same two modules
excluded for collection failures. Later changes were exercised in
focused suites. No production configuration, deployment or Warudo scene
was changed during these runs.

The Rust notification bridge passed a FastAPI restart test using the
dedicated SQLx outbox, plus an Android API 35 instrumentation run.
WorkManager posted one active notification, and the server recorded the
delivery receipt in SQLite. An installed app on a physical device still
needs to be checked.

The full-lifespan bridge smoke started FastAPI with a temporary
configuration and offline provider. It verified the 38 authorization
responses, readiness, an authenticated Vietnamese chat and byte-for-byte
reads for settings, memory and sync. The same release's transcript write
rehearsal retained all 1,052 original rows in a database copy, and a
separate additive index migration checked 29 tables and 106 schema
objects and passed its repeat run.

The Windows x64 release candidate bundles the executable and every
native wheel with SHA-256 hashes. The extracted candidate passed
the full-lifespan and durable notification smokes. The verifier
rejected a copy with changed wheel bytes. The installed candidate
wheels passed 178 contract tests in a dedicated virtual environment.
The full-lifespan smoke also passed through the extracted bridge
with the existing Python Brain configured for a real loopback Qwen3
provider and prompt caching enabled.

The optional Gemini adapter passed native HTTP/SSE wire fixtures
for role and image serialization, thought suppression, terminal
errors, and pre-output fallback. The Windows release passed
static health and six CLI configuration rejection checks. These
checks used synthetic keys. Live Gemini inference remains open.

The Windows Voice wheel passed the input cancellation and synthetic
device failure checks. The playback probe completed a silent clip on
the default output and returned 36.31 ms after interrupting a second
clip in one run. The probe left microphone input closed.

The extracted Windows listener also passed a stop and restart rehearsal.
The same FastAPI process served authenticated chat directly while the
Rust listener was down. After restarting Rust on the same port, the
bridge served readiness, chat and the same settings response. The
rehearsal passed with the offline fixture and a loopback Qwen3 model.

The refreshed a3701f2 archive includes the optimized Memory wheel.
Its extracted installation passed 187 Python contracts, the 38-route
authorization check, listener restart, notification recovery and the
six Gemini configuration checks. The transcript rehearsal preserved
all 1,052 original rows on a disposable online backup.

The Android suite passed all 496 JVM tests after correcting a fixture
that closed its WebSocket before testing the active-send guard.
Four baseline subprocess recovery tests used a hardcoded checkout path.
After deriving that path from the test file, all 22 tests in the agent
runtime module passed. The native-wheel recovery, Memory and Autonomy
group passed 35 tests. The remaining broad baseline failures have
not received a complete rerun after these fixture changes.

Native Brain can now load the existing static system and personality
assets directly from a prompt directory. Five Python-oracle cases passed
through REST and WebSocket on a Windows release, including Unicode,
universal newline conversion, missing assets and edits after startup.
Gemini's local fallback retains the primary's loaded prompt snapshot.
Dynamic persona, mood, context and tool behavior remain separate migration
work. The repository prompt assets currently identify the companion as Aura.

The optional native local persona path now derives the default pronoun style,
address preferences and context mode from each turn and completed history.
A 728-case seeded and curated Python comparison matched the full derived state
and rendered paragraph, including Unicode and Python-specific whitespace.
The Windows native model fixture passed 12 turns across REST, WebSocket,
two independent sessions and primary/fallback providers with exact Python
payloads. Runtime-configured pronoun defaults and dial ceilings remain open,
as do mood integration and the reply consistency guard.

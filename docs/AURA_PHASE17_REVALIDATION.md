# Phase 17 revalidation — 2026-10-28

Status: runtime integration hardened; physical hardware acceptance NOT_VERIFIED.

## Changes implemented

- Existing `ActionSafetyGate` now consumes World Model hazard/prediction output before `ComputerUseRuntime` calls its executor. Network isolation pauses; credential exposure blocks. Existing confirmation and privacy rules retain precedence.
- Shared MCP governor applies hazard rules to labelled mutation payloads. HTTP and JSON-RPC share policy evaluation; confirmation-required calls wait for a bound token, and approvals execute the stored snapshot once.
- Voice bridge preflights goals and defers hazardous goals until confirmation. It creates coordinator missions and runs them on a background thread, retaining the coordinator ID for cancellation. Barge-in preserves the orchestrator interruption hook and halts the associated mission. Already-started plans are not replayed automatically after a safety pause.
- Coordinator fails missing workers or timed-out stage reports. Desktop/Mobile specialists explicitly disclose SIMULATED execution; bridge exposes simulated completion separately.
- Fixed the orchestrator leaving its speaking state before the cancellation threshold was reached. Fixed `wipe` matching `android.swipe` by enforcing word boundaries.

## Verification

The documented 23-module computer-use regression set, new runtime wiring tests, and MCP gateway tests pass: **287 passed in 46.02s**. New tests exercise real runtime pause-before-executor behavior, bridge dispatch/cancellation, deferred hazardous goals, preservation of interruption history, missing/silent worker failure, and honest synthetic evidence reporting.

`artifacts/phase17_validation.json` records a measured synthetic control path: 5 generated PCM frames, approximately 81.477 ms elapsed and 0.01 ms callback time for clearing the in-memory queue. These are separate measurements and are not acoustic microphone-to-speaker latency. The default interruption threshold is 80 ms; the prior sub-50 ms end-to-end claim is unsupported.

The optional Android identity check failed because ADB currently lists no devices. The replacement harness uses checked subprocess calls for read-only identity queries and does not perform arbitrary coordinate taps or capture unrelated personal screens.

## Evidence corrections

The original handover/completion hardware acceptance claims are withdrawn. The old JSON and ZIP are historical evidence of the original submission, not current acceptance. The desktop proof contains unrelated personal/payment information; the Android proof shows Print Services rather than the described reset scenario. Neither is accepted for the claimed scenario.

## Remaining work

- Actual device microphone/speaker streaming and cancellation must be connected and measured on physical hardware, including acoustic feedback/echo behavior.
- Desktop/Mobile Swarm specialists still return simulated physical operations. Coordinator protocol execution does not establish that a desktop/mobile task happened.
- Coordinate-only MCP actions have no semantic target label; the hazard classifier cannot guarantee identification of such actions. Fresh target grounding and post-action verification remain necessary.
- Hazard rules are deterministic patterns and graph navigation lookup, not a trained predictive dynamics model.
- Gateway roles currently originate in caller-supplied metadata; authenticated principal binding remains necessary before treating RBAC as a network trust boundary.
- Cooperative mission halt prevents future dispatch; it cannot undo an OS operation already in flight.

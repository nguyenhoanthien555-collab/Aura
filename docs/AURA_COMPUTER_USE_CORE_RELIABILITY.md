# Aura Computer Use core reliability — 2026-10-30

This follow-up changes Computer Use runtime and input handling. It adds no business workflow, provider configuration, desktop overnight job, or new execution engine.

## Native input and uncertain effects

`WindowsInputSynthesizer._send` preserves the number of events accepted by native `SendInput` and stops submitting chunks at the first short return or exception. It never resubmits that batch through `mouse_event` or `keybd_event`.

The shared input tool count check raises `ToolExecutionUnknown` for an incomplete submission. The existing `ToolExecutor` converts it into an `UNKNOWN` outcome with a generic error message. The existing ComputerUseRuntime/DesktopSessionService uncertainty boundary stops the run and blocks a new task in that service. Inspect the receiving application and reconcile the session; never replay the old action automatically. A backend unavailable before submission remains an ordinary refusal.

## Observation history

When image history exceeds its configured budget, compaction favors distinct embedded observations and always retains the latest image message for a positive budget. Exact duplicate bundles are identified by a hash of their embedded payloads. Remote URLs remain distinct because their contents can change. Original text, tool calls, thought signatures and multi-image grouping remain intact.

The default DesktopSessionService budget remains one image message. This change benefits runtime callers already configured to retain multiple images; it does not pin a historical frame or enlarge the Desktop context. A zero budget removes every image payload; invalid budgets fail at construction. Captures, admission checks, consent and post-confirmation checks are unchanged.

## Verification and limits

New tests cover short native sends, exceptions after a successful chunk, no legacy replay, the real input-tool count check through executor/session composition, admission refusal after uncertainty, duplicate observations in both supported embedded formats, mutable remote URLs, grouped observations and image-budget boundaries. Native calls, pixels and model responses are simulated.

Regression results and source hashes are recorded separately in `artifacts/computer_use_core_verification.json`; raw test output is in `artifacts/computer_use_core_regression.log`. Physical Windows backend tests are explicitly excluded from this follow-up. No GUI action or model call is needed to rerun these checks.

This software verification does not establish a new physical Windows acceptance, typing-delivery fix for modern Notepad, performance improvement, or parity with another agent. The earlier Phase 18 scratch acceptance remains a historical checkpoint for its recorded source hashes. Business pilot files were removed from active source by reversible external archival at the owner's direction; interrupted trials are not acceptance evidence.

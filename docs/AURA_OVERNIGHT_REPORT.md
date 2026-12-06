# Aura Tasks Overnight — implementation report

Status: **bounded software milestone implemented and verified**. This is not a full-night soak, native-image/model acceptance or Windows/Android hardware acceptance.

The console now prepares durable tasks without executing them, schedules selected independent jobs in one finite window, shows progress and exports a report. One batch and one member are admitted at a time, with at most 50 jobs and a 12-hour window (eight hours by default in the UI). See [the runbook](AURA_OVERNIGHT_RUNBOOK.md) for startup, consent and reconciliation procedures.

## Execution and persistence

- `OvernightBatchService` coordinates existing TaskRuntime workers through AuraDaemon. It contains no mouse/keyboard driver, replacement planner or retry executor. The old experimental JSON/CognitiveLoop overnight runner remains separate and is not called by this service.
- Two additive SQLite tables hold batch schedules and server-owned membership. Action state, attempts, arguments, evidence and consent stay in existing TaskRuntime records. The existing SQLite backup covers these tables.
- Only validated inactive PAUSED plans with no executed attempts may be enrolled. `defer_execution: true` persists PAUSED at the initial task insert, closing the daemon race; synchronous `run_async: false` retains its previous meaning.
- Admission is checked during claims, each step/retry and inside the timeout helper immediately before ToolExecutor. Ordinary daemon scans and startup recovery skip members. No dynamic tool synthesis, implicit scope expansion or automatic confirmation occurs.
- Known failures consume the existing bounded step policy. A WAITING job is kept intact while other explicitly selected independent jobs can run. UNKNOWN pauses the whole batch. Tool policy is still enforced by the shared executor.
- Pausing, ending a window, stopping the daemon/server or emergency interruption revokes subsequent admission. A current side effect cannot be retracted. Executor threads that survive timeouts remain visible as active; unknown effects keep reports uncertain and prevent new batches even after cancellation.
- After an unclean process exit, interrupted dispatch/verification markers become UNKNOWN; other unfinished running jobs pause for explicit review. Pending/approved grants are invalidated, and an unexecuted step requests fresh consent after explicit resume. Completed effects are not replayed.
- Duplicate scheduling requests return the existing batch; changed payloads sharing an ID return 409. Reports distinguish verified step postconditions, completed execution without semantic-goal verification, blocked work and unresolved outcomes. They omit screenshots, raw arguments/results and credentials.

TaskRuntime now initializes the injected SQLite engine instead of initializing the production database during an isolated run. A duplicate caller no longer holds the execution-set lock while waiting for SQLite; a deterministic concurrency test covers that lock-order boundary. Server/daemon stop continues if overnight persistence fails, after in-memory admission has been revoked.

## Console and API

`/console` has a collapsible Tasks Overnight panel for preparation, selection, local-time scheduling, history, confirmation review, pause/resume/cancel and JSON export. It uses the existing bearer flow and exact console asset allowlist. Model/error/tool text remains inert DOM text. Lost responses preserve the scheduling request identity; refresh follows the saved batch ID, and polling has at most one outstanding status request. Stop acknowledgement is distinct from worker completion and unknown effects.

Authenticated endpoints live under `/api/agent/overnight`: readiness, prepared tasks, batch creation/history/status/report and pause/resume/cancel. Creation/resume require a running daemon; stopped schedules can still be inspected or cancelled. The existing task confirmation endpoint records consent for batch members without dispatching them outside batch admission.

## Verification evidence

| Checkpoint | Result | Evidence |
| --- | --- | --- |
| New overnight cases | 38 passed, included in final API suite | `tests/test_overnight_batches.py` |
| Expanded task/Desktop/recovery/settings checkpoint | 395 passed | `artifacts/overnight_regression_diagnostic.log` |
| Final runtime/recovery/daemon lifecycle checkpoint | 159 passed | `artifacts/overnight_final_core_test_run.log` |
| Settings/provider/auth/computer-use/safety/tool/interruption checkpoint | 288 passed | `artifacts/overnight_related_test_run.log` |
| Final API/Desktop/route checkpoint | 85 passed | `artifacts/overnight_final_api_test_run.log` |
| Chrome: lost responses, XSS, polling, history switching, consent, pause/unknown and actual refresh | 31 passed, explicit fake APIs on isolated console-only server | `artifacts/overnight_browser_checks.json` |
| Local SQLite + real scratch files + verifier + daemon ticks | Three consecutive batches, three jobs each, all verified once | `artifacts/overnight_local_acceptance.json` |
| Actual child process exits before/after a scratch-file effect | Two passed; UNKNOWN preserved, zero replay | Same local acceptance report |

The pytest checkpoints overlap and must not be summed. They were run as the implementation was hardened; the final focused checkpoint follows the last API/lifecycle changes. The local acceptance was rerun after runtime hardening. Source hashes and checkpoint summaries are recorded in `artifacts/overnight_acceptance_manifest.json`.

An initial expanded attempt was interrupted after two crash-fixture incompatibilities; the obsolete no-argument database-initializer shim was removed because TaskRuntime now honors the injected engine. Both crash cases and the completed subsequent suites passed. No skips/xfails or model-planner re-enablement were added. The earlier aborted log remains explicitly named `overnight_aborted_test_run.log`. No full-repository all-pass claim is made; previously documented legacy raw-planner incompatibilities remain separate.

Python compilation and tracked diff whitespace checks pass. UI checks never initialized the real Aura runtime. The temporary console-only server was stopped; no production queue was started. Existing unrelated dirty work and credentials were preserved.

## Remaining boundaries

- Requires one configured server process, daemon enabled, the PC awake and the relevant tool/device available. Scheduling is not a Windows service, power-management feature or recurring calendar.
- Serializes batch members only, not every independent OS-input client. Do not simultaneously drive the same app/device with another automation session.
- No full-night durability/soak measurement is claimed. Acceptance used a harness-only registered file tool and independent file reads, not desktop navigation.
- Natural-language preparation still depends on the configured typed planner/provider. No cloud model or credentials were substituted. Phase 18's configured Gemini HTTP 503 and real Windows app/form acceptance remain unresolved.
- Live ComputerUseRuntime Desktop sessions and simulated Swarm workers are not converted into unattended durable jobs here. Their model/device integration remains separate work.

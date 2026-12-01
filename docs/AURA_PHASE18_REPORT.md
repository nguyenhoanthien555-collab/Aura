> Historical checkpoint. Continuing Windows acceptance and its current status are recorded in [AURA_PHASE18_WINDOWS_ACCEPTANCE.md](AURA_PHASE18_WINDOWS_ACCEPTANCE.md). Earlier blocked/zero-action counts below describe that checkpoint only.

# Phase 18 — practical Windows Desktop

Latest follow-up (2026-10-30): stage measurements, Desktop image/context deduplication, normal scratch consent and conservative unknown-effect stops are implemented. Gemini / `gemini-flash-latest` now fails the synthetic probe with a timeout (61,438 ms); the earlier HTTP 503 evidence is retained. Physical acceptance remains BLOCKED. See [measurement and verification report](AURA_PHASE18_PERFORMANCE_REPORT.md) and the updated runbook. The dated results below describe the original 2026-10-28 checkpoint.

Date: 2026-10-28 (Asia/Saigon).

**Status: software implemented and tested; live acceptance BLOCKED. This phase is not signed off as complete.**

The configured Gemini image/native-tool probe returned **HTTP 503**. The live harness stopped before creating an execution service or issuing OS actions. No application, scratch-file or web-form success is claimed from synthetic tests. Authoritative live result: `artifacts/phase18_live_acceptance.json`.

## Delivered

- Desktop mode in the existing web console, separate from normal conversation. It includes provider/model/key configuration through existing Settings/provider APIs, explicit capture/cloud choices, synthetic visual probe, session progress, confirmation, cancellation and read-only reconciliation.
- `/console` serves only the UI and three explicitly allowed JavaScript assets. The previous repository-wide HTTP server is removed. The launcher now opens the Core API's console. Dynamic model/error content is rendered as text; hard-coded model/hardware/throughput claims are removed.
- Vision selection is configurable through `llm.task_models.vision`. Updating only this lane invalidates its cache while preserving the live chat provider. Probe pins one concrete API provider/model to a configuration/credential fingerprint. Changes invalidate the pin; there is no silent Desktop fallback to the Web bridge or another provider.
- Probe uses a random marker inside an actual encoded synthetic image and requires one correct native tool call. It never captures the real desktop or invokes an OS tool. A successful probe is capability evidence for that request, not physical-task acceptance.
- Desktop capture and `vision.send_screen_to_cloud` are checked before model requests and before dispatch. Existing tool policy/capability checks remain in ToolExecutor. Executor-required consent is surfaced as the same exact-call confirmation flow rather than enabling global auto-approval.
- WorkflowJournal records session identity, request binding, progress and a pre-dispatch marker. It does not persist images or raw input arguments by default. Journal writes must succeed before dispatch. Invalid snapshots block admission instead of becoming an empty history.
- Start retries with the same client request UUID return the original session. Reusing the UUID with a different goal/budget/mode returns conflict. Reloading the web page restores monitoring without starting a new task.
- After restart, unfinished/possibly in-flight records become `interrupted_unknown`; approvals are invalidated and no input is replayed. Reconciliation only observes locally and invokes a trusted host verifier if installed. An image hash or model statement alone cannot mark the goal verified. This is reporting/reconciliation, not durable execution recovery.
- Cancellation acknowledgement and driver completion are displayed separately. Lost connections remain unknown. Only one poll is outstanding, and polling ends after a terminal state with no active driver.

## API additions

Existing start/status/advance/confirm/cancel endpoints remain under `/api/agent/computer/sessions`.

| Interface | Contract |
|---|---|
| `GET /api/agent/computer/readiness` | Effective checks, selected provider/model and blocked prerequisites; no model request or screenshot |
| `POST /api/agent/computer/probe` | One synthetic image/native-tool probe; sanitized error category/status |
| `GET /api/agent/computer/sessions/current` | Live session, otherwise latest journal record, otherwise `run: null` |
| `POST /api/agent/computer/sessions/{run_id}/reconcile` | Read-only observation/postcondition check, `actions_replayed: 0` |
| Optional `client_request_id` on start | UUID bound to the normalized goal, budget and automatic/manual mode |

All action/state endpoints require the existing Bearer authentication. Desktop control remains unavailable in tokenless development mode. Status adds provider/model, latest action, outcome, journal and driver information; `durable` stays false because execution is not resumed from these records.

## Verification

- Broad related regression: **508 passed in 238.58 seconds** across 18 modules. Log: `artifacts/phase18_test_run.log`.
- After the final consent, reconciliation and malformed-journal changes: **159 passed in 13.07 seconds** across nine affected modules. Log: `artifacts/phase18_final_targeted_test_run.log`.
- After the vision-lane cache isolation change: **119 passed in 7.43 seconds** across four affected modules. Log: `artifacts/phase18_final_connection_test_run.log`.
- Google Chrome browser checks: **18 passed**, using explicitly fake API responses. Checks cover conversation/Desktop separation, inert model HTML, unresolved start response, same-ID retry, cancel-vs-stopped display, non-overlapping polling, hidden controls, and a real page refresh with no start mutation or persisted Bearer token. Evidence: `artifacts/phase18_browser_checks.json`.
- Actual child processes exit before dispatch and after a temporary-file effect. Restarted services never recreate a runtime, replay input, or repeat the effect. These are software crash tests with fake input, not Windows GUI acceptance.
- Rotation tests verify private backups, preservation of unrelated `.env` values, re-encryption of an existing provider store and refusal to change configuration when that store cannot be decrypted.

The two new Phase 18 pytest modules contain **55 cases**. Test totals overlap and must not be summed. The manifest records source hashes and the final verification checkpoints. No full-repository all-pass claim is made; previously documented raw-planner compatibility failures remain separate.

## Credential rotation

The embedded server token was removed from the main console, the old console backup and the launcher. The matching `.env` token was rotated. A separate credential encryption secret was configured; there was no existing encrypted provider store on this machine. The rotation utility also supports strict decrypt/reencrypt migration, tested with an isolated store.

Private configuration backup: `%LOCALAPPDATA%\Aura\phase18-backups\20261028T154254342216Z`. It is outside the repository and console-serving surface. No token or key is included in this report.

The launcher reads the new token from `.env`. External clients, including a previously paired Android Companion, must be paired with the replacement token. No connected external client was updated or claimed to be updated by these tests.

## Remaining acceptance

`scripts/verify_phase18_desktop_live.py --run --provider gemini` currently records BLOCKED/503 with no physical actions. Once the API probe works, the harness can run three consecutive trials each of application focus, scratch-text save and local web-form submission, with independent postconditions. It intentionally does not declare full acceptance from those positive cases alone.

Physical cancellation during an actual model request, actual screen drift during confirmation, and a real server crash during a physical Desktop task still require evidence. The test procedure and setup are in `docs/AURA_PHASE18_RUNBOOK.md`. Software tests and headless browser screenshots cannot substitute for these requirements.

Deployment remains one interactive Windows server process, one session and the primary monitor. Android/Swarm execution, video, voice, desktop avatars, a one-click installer, multiple-monitor acceptance and a general semantic goal verifier are outside this phase.

# AURA Recovery Phase — specification (2026-10-28)

Status: defined software scope implemented and accepted; see `docs/AURA_RECOVERY_PHASE_REPORT.md`. Owner authorized autonomous scope and implementation.

## Goal
Complete the existing durable recovery path for desktop/mobile tasks: detect interrupted execution, reconcile unknown effects, preserve retry/confirmation state, resume only safe work, and explain the next allowed action. Recovery never fabricates verification or replays a mutation with unresolved outcome.

## Existing authorities
TaskRuntime SQLite records own task/step state and retry counters. ToolExecutor owns policy and invocation execution. InvocationLedger owns duplicate protection. Android DeviceActionLifecycle owns device logical action budgets. RecoveryReflexEngine remains UI-anomaly detection. No new database, action lifecycle, generic execution engine, or model-generated repair command path is introduced.

## Deliverables
1. Reconcile RUNNING and VERIFYING steps after process loss. Restore bound arguments from completed dependencies before a read-only verification probe. Accept explicit verification only; unknown probes leave UNKNOWN.
2. Preserve WAITING_FOR_USER, human confirmation and clarification across restart. Skip live local workers. A caller resumes exactly one task without scanning/restarting unrelated tasks.
3. Keep bounded attempts and retry-not-before timestamps in existing step result data. Observe pause/cancellation/deadline during backoff and before every retry. Exhausted budgets terminate with a durable explicit reason.
4. Authenticated recovery status and per-task recovery endpoints use existing runtime and executor. Status inspection is read-only and redacts arguments/evidence payloads.
5. Fault tests cover verification interruption, ambiguous mutation, missing/unknown probes, dependency binding, cancellation/pause during retry, persistent backoff and budgets, user handoff, and real child-process crash/restart regression.

## Contracts and acceptance
- Existing task/step schema, identities, confirmations and result APIs remain compatible.
- Recovery status exposes task/step status, persisted attempts, retry due time, next action, and whether worker is active; it does not expose raw tool arguments or secrets.
- `recover_task(task_id, executor)` reconciles one inactive task and uses the existing execution claim. UNKNOWN remains blocked until settlement through existing evidence checks; terminal and paused tasks do not auto-resume.
- A successful repair requires observed/verified postconditions. Transport success and a screenshot unrelated to the action are insufficient.
- Tests use isolated SQLite and fake OS tools; process-crash tests terminate only children created by the test suite. Hardware acceptance is a separate evidence category and is not claimed by these tests.

## Non-goals
No factory reset, deleting user data, force-killing user applications, reinstallation, automatic approval of risky operations, speculative replay of external mutations, or training a world dynamics model. Physical audio integration and Omni-Vision remain separate phases.

# AURA Recovery Phase — completion report and runbook

Date: 2026-10-28. Status: software scope complete and verified. Hardware acceptance is not claimed.
Specification: `docs/AURA_RECOVERY_PHASE_SPEC.md`.
Machine-readable evidence: `artifacts/recovery_phase_acceptance.json`.

## Implemented behavior

| Situation | Recovery behavior |
|---|---|
| Crash during RUNNING mutation or VERIFYING | Resolve arguments from completed dependencies, run the registered verifier with a bounded wait; never execute the mutation to discover its outcome. |
| Verifier confirms postcondition | Persist completion/evidence and continue only unfinished steps. |
| Verifier explicitly rejects postcondition | Persist failure; no automatic mutation replay. |
| Verifier missing, unavailable, timed out or inconclusive | Persist UNKNOWN and require observation/postcondition settlement. |
| Safe repeatable step interrupted | Return to PENDING with its existing attempt count and retry due timestamp. |
| Budget exhausted | Persist RETRY_BUDGET_EXHAUSTED rather than resetting attempts or panicking. |
| Pause/cancel/deadline during retry wait | Stop before another dispatch; retain durable progress. |
| Pending user handoff or confirmation | Preserve the wait after restart; no automatic consent or repeated UI handoff. |
| Worker is still live | Return current state without probing, restarting, or duplicating the worker. |
| Worker panic during dispatch/verification | Preserve unresolved step as UNKNOWN; preserve a cancelled task as CANCELLED. Events reflect the durable state. |
| Step timeout while mutation may still be running | Stop waiting and mark UNKNOWN; no dependent steps or automatic replay. |
| Evidence settles one unknown step | Task becomes READY if the remaining work is safe to resume, or stays UNKNOWN if other steps remain unresolved. |

Normal execution now refuses unresolved RUNNING/VERIFYING/UNKNOWN step state even if a task record happens to be READY. Required verification returning None cannot produce completion. A typo in timeout handling that treated failed ToolResult objects as absent is corrected. Confirmation grants are scoped through the existing ContextVar instead of temporarily changing the shared executor callback.

## APIs

All endpoints use the existing `server.auth.verify_token` dependency and its existing bearer/dev-mode rules.

- `GET /api/agent/tasks/{task_id}/recovery`: inspect statuses, attempts, configured maximum, persisted retry time, worker activity and next action. No tool arguments or result payloads are returned.
- `POST /api/agent/tasks/{task_id}/recover`: reconcile exactly one inactive task and continue through the normal validated executor claim. Unrelated tasks are untouched; paused and terminal tasks are not automatically resumed.
- Existing `POST .../pause`, `.../resume`, `.../cancel`, `.../confirm`, `.../clarify` and `.../settle` remain the control/evidence interfaces.

Possible next actions: WAIT_FOR_ACTIVE_WORKER, RECONCILE_WITH_EVIDENCE, RESUME_EXPLICITLY, RETURN_FROM_USER_ACTION, RESOLVE_PENDING_INPUT, RECOVER, NONE.

## Operator procedure

1. Inspect the recovery endpoint. For an active worker, wait or cancel through the existing task control endpoint.
2. For an inactive interrupted task, request recovery. The runtime validates the saved plan and current policy before continuing safe work.
3. For UNKNOWN, obtain a fresh matching observation/postcondition. Submit the step verdict, source and reference through the existing settle endpoint. A bare success flag is rejected.
4. If settlement leaves safe unfinished work, call recover/resume. Completed effects are not replayed. A cancelled task remains cancelled even if late evidence reconciles a step.
5. For a user handoff, return through the existing resume endpoint. Completing a handoff is not proof that the requested device state changed; the next observation still verifies it.

## Verification

**331 tests passed in 61.07 seconds** across the new recovery suite and existing crash, typed-task, interactive confirmation, interruption, lifecycle, routing, reflex, safety and ToolExecutor suites. The new suite contains **36 fault cases**, including two fresh child-process exits at RUNNING and VERIFYING. A temporary file models an external effect and is observed after restart; no mutation is repeated.

The legacy `tests/test_phase5b5_nl_planner.py` suite was also inspected/run: 26 pass, 9 fail because they call `create_task(llm=...)`. The disabled raw-model executable planner API predates this phase. It was not re-enabled and these nine failures were not hidden with skips/xfails. Current typed-plan recovery tests pass.

Reproduce new fault cases:

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_recovery_phase.py
```

See the acceptance JSON and stored test log for source hashes, scope and final results. No dependencies or database schema were added. Existing uncommitted repository work is retained.

## Boundaries

Recovery coordinates existing TaskRuntime/SQLite, ToolExecutor, InvocationLedger and Android DeviceActionLifecycle authorities. It does not create a replacement logical-action state store.

This phase targets one configured Aura server process. It is not a multi-server recovery lease system. Tool verification methods are the existing trusted observation seam. The timeout helper can stop waiting, but Python cannot retract a side effect already running in another thread; those outcomes remain UNKNOWN until reconciled. Physical device reconnect/recovery must be accepted separately on actual configured hardware. Simulated Swarm workers and synthetic audio do not qualify as that evidence.

Legacy experimental in-memory Swarm and standalone ComputerUseRuntime sessions are not converted into durable tasks by this phase. Use the production TaskRuntime task endpoints for crash-resumable work; adapting those experimental paths is separate integration work.

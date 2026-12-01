# Overnight Results & Morning Review

Approved direction: explicit completion criteria, independent read-only artifact checks, morning review and evidence reconciliation. This extends the existing finite OvernightBatchService / TaskRuntime system. Budget controls, templates, dependent jobs, model-based quality judging and production overnight pilots remain later work.

## Contract and execution

- Preparation accepts optional `acceptance_criteria` (at most five) only with `defer_execution: true` and a concrete executable plan. Each criterion has a unique `id`, human `label`, literal `path`, `kind`, and optional `required` strings (at most 20).
- `file_exists` observes a regular file; `json_fields` checks strict UTF-8 JSON object top-level field presence; `text_sections` checks exact case-insensitive Markdown ATX headings outside fenced code. None proves factual accuracy, source quality or unrestricted semantic goal completion.
- `task_acceptance` is server-authored metadata bound to generated durable verification steps and the existing sealed manifest. Caller metadata cannot create this contract. Existing typed plan integrity remains authoritative for the original execution steps.
- Each artifact check is an ordinary read-only TaskRuntime step using `verify_artifact`. It depends on the original execution steps. Further checks run serially. Existing admission, consent, policy, timeout, crash recovery and no-replay rules apply. No second executor, model judge or implicit remediation is introduced.
- The verifier is registered only with explicitly configured filesystem read roots. Its SENSITIVE risk and exact tool allowlist are enforced by ToolExecutor. It reads at most 100,001 bytes and retains snapshots up to 100,000 bytes. Oversized, changing or unreadable content is INCONCLUSIVE.
- Observing a false criterion is a successful observation with NOT_MET, not an action retry. The original work is never replayed to satisfy an assertion.

## Results and review

- Reports retain execution `outcome` and add `goal_verification`: MET, NOT_MET, INCONCLUSIVE, PENDING, UNKNOWN or NOT_CONFIGURED. Scope is always DECLARED_CRITERIA_ONLY. An execution-completed task without criteria never becomes goal-verified.
- Each criterion exposes its verdict, bounded reason, observation timestamp and optional snapshot name/size/SHA-256. No live file reads occur during status polling, history, report export, artifact download or review.
- Report schema version 2 excludes snapshot content, raw tool arguments/results and credentials. Snapshot bytes are available only through an explicit authenticated artifact endpoint. They are validated against their stored digest and downloaded as an attachment by the console.
- One additive SQLite table, `overnight_reviews`, records append-only ACCEPTED / NEEDS_CHANGES decisions, server-owned `authenticated_operator` attribution and timestamps. Aura currently has bearer authentication, not separate operator identities. Review request IDs are idempotent; changed payloads return 409. A later decision preserves the earlier audit entries.
- Reviews require settled execution with no UNKNOWN/RUNNING/VERIFYING steps and no active executor. ACCEPTED requires COMPLETED execution. Human acceptance can differ from criteria but cannot rewrite their verdict, settle uncertainty, resume, rerun or repair a task.
- The existing recovery/settle API remains the reconciliation authority. The console requires a specific unknown step, explicit verdict and independent evidence reference. Active workers, including timeout helpers, block settlement. Manual settlement of a verifier step never injects an automatic goal verdict.

## API additions

Under `/api/agent/overnight/batches/{batch_id}/tasks/{task_id}`:

| Method / suffix | Behavior |
| --- | --- |
| POST `/review` | `{client_request_id, decision, note?}`; immutable decision; no dispatch |
| GET `/reviews` | Latest 100 decisions, newest first |
| GET `/artifacts/{criterion_id}` | Bounded observed snapshot JSON with base64 bytes, name, size and digest |

All additions use existing bearer authentication. Inspection, download and review remain available when the daemon is stopped. Batch creation/resume still require a running daemon.

## Verification

Use isolated SQLite databases and newly created scratch files. Cover structured and typed plans, no criteria, unmet criteria, malformed input, forged metadata, missing/revoked read policy, explicit verifier consent, pause-before-check, snapshot integrity, unknown/active worker rejection, immutable/idempotent review, authentication and daemon-independent inspection.

Use an isolated console-only server and a new headless Chrome profile for UI checks. Fake APIs must be explicitly labeled. Verify inert text, distinct execution/criteria/manual decisions, pending review identity, refresh recovery, history switching, single outstanding status poll and no implicit resume or settle. No production Aura runtime, real model, user queue or OS-input tool is started by these checks.

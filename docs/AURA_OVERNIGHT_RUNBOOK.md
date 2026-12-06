# Aura Tasks Overnight

Scope: finite batches of **prepared durable tasks** on one configured Aura server process. Windows may keep running while the browser is closed. Default UI window is eight hours; maximum is 12 hours and 50 independent tasks. This feature does not prevent Windows sleep, wake a powered-off PC, install a service or add recurring schedules.

## Use the console

1. Start Aura with its existing launcher and open `/console` on the API server. Enter the existing Bearer token locally. The HTML and URLs contain no token.
2. Expand **Tasks Overnight**, then **Kết nối / Tải hàng đợi**. Readiness must say the scheduler is running. If disabled, set `server.daemon.enabled: true` in the existing server configuration and restart **one** server process. No repository-wide web server is needed. Keep the PC awake and any required app/device connected.
3. Enter one concrete goal and choose **Chuẩn bị task — chưa chạy**. This calls the existing typed planner and persists its plan PAUSED from the initial insert. It does not operate the computer. An unavailable model/credential or ambiguous goal is reported; no fake plan is substituted. Structured plans using already registered tools can be supplied through the optional JSON field.
4. Select the prepared, independent tasks in the displayed order; choose the name, local start time (blank means now) and duration; click **Xếp lịch**. The browser converts local time to absolute Unix timestamps. One batch can remain active or awaiting attention at a time.
5. Follow progress or close the browser. Reopen `/console`, enter the token and reconnect to restore the saved batch ID/history. Refresh never resubmits the goals. A lost schedule response retains the original request ID and exact payload: use **Kiểm tra lại cùng mã yêu cầu**.
6. **Tạm dừng** revokes further admission and waits for the current worker to settle. **Hủy batch** cancels its members only. Already dispatched effects cannot be retracted. Loss of network is shown as unknown status. A surviving executor thread is still shown as active even after the task's timeout.
7. Download **Tải báo cáo JSON**. A completed queue is not proof of the semantic goal: each job distinguishes execution completion, verified step postconditions and unknown effects. Reports exclude screenshots, tool arguments/results and credentials; goals remain visible to the authenticated operator.

Do not run a separate interactive Desktop session or other automation against the same application/device while its overnight jobs run. The batch serializes its own members; it is not a global operating-system input lock.

## Confirmation, blocked tasks and failures

- Tasks that request confirmation or a user handoff remain WAITING. The coordinator can continue the other explicitly queued independent jobs. It never answers the confirmation or skips the waiting step.
- For pending confirmations use **Kiểm tra xác nhận**, review the tool/arguments, then approve or reject the specific confirmation. Approval records consent; use **Tiếp tục sau khi kiểm tra** to admit the task through its batch again. Existing task APIs handle clarification/user handoffs.
- A known failed task does not retry as an entire job. Existing TaskRuntime step retry budgets, due times, permissions and idempotency rules remain authoritative.
- UNKNOWN pauses the whole batch for review. Missing tools or policy revocation can also leave a plan blocked/UNKNOWN; the overnight coordinator does not synthesize tools or widen policy.
- Cancellation or expiry does not erase unresolved effects. A new batch is refused while a previous member has an UNKNOWN/RUNNING/VERIFYING step, even if its batch was cancelled. Obtain independent evidence; do not rerun an operation to discover what happened.

## Completion criteria and Morning Review

After upgrading/restarting Aura, expand **Tiêu chí đầu ra** while preparing a task. Add up to five explicitly reviewed conditions, each with a label, specific file path and check type:

| Check | What is established |
| --- | --- |
| File tồn tại | A regular file was read within the configured read roots |
| JSON có các trường bắt buộc | Valid UTF-8 JSON object with the named top-level fields; this checks presence, not field values |
| Văn bản có các tiêu đề Markdown | Exact case-insensitive ATX headings (`#` through `######`) outside fenced code |

Enter each required JSON field/heading on its own line. Preparation persists the criteria and read-only verification steps without executing them. The prepared queue shows the criteria for review before scheduling. Criteria cannot be silently added or changed after enrollment; prepare a new task for new requirements.

The `verify_artifact` tool must be explicitly allowed by the existing tool policy and have configured `tools.allowed_paths` read roots. With an exact tool allowlist, add just `verify_artifact` to it; do not replace the list with `*` or grant write permission for verification. No production configuration or grant is enabled automatically by this upgrade. Its SENSITIVE read risk still uses the existing consent flow. When confirmation is required, review the specific path/criterion, record consent and explicitly resume the batch. Original completed actions are not replayed.

Checks read at most 100,001 bytes and capture files up to 100,000 bytes. Oversized, changing or unreadable files are inconclusive. A missing file, invalid JSON, missing field or missing heading is a known unmet criterion. Neither case triggers repair or action replay. No criterion means the semantic goal remains unverified.

Under **Morning Review**:

1. Compare **Thực thi**, the declared-criteria verdict and any prior operator decision. MET proves only the selected criteria; it does not prove factual accuracy, source quality or the unrestricted semantic goal.
2. **Tải bản đã kiểm tra** downloads the bounded snapshot the verifier actually observed, with its recorded SHA-256 and timestamp. It does not reopen the live file. Later file edits do not change this snapshot. Snapshot content is omitted from the batch report export.
3. Record **Chấp nhận kết quả** or **Yêu cầu chỉnh sửa**, optionally with a note. These append an audit entry; they do not alter verification, resume work, rerun steps or launch repairs. Accepting a completed task with unmet/no criteria is explicitly a human decision, not an automatic verification success. Failed/cancelled work can be marked for changes but cannot be accepted as completed execution.
4. If the save response is lost, use **Kiểm tra lại quyết định chưa rõ**. The same request ID and payload survive actual page refresh. Do not submit a different decision until the pending request is resolved. **Lịch sử duyệt** preserves prior decisions in order.
5. UNKNOWN exposes **Kiểm tra đối soát**. Wait for every executor helper to stop, independently inspect the effect, then select the specific unknown step, explicit verdict and evidence reference. This calls the existing settlement API without replay. Manual settlement of a verifier step does not create an automatic goal verdict. Batch resume remains a separate explicit action within the original window.

Inspection, snapshot download and operator review remain available with a stopped daemon. Attribution is `authenticated_operator`: the existing bearer flow authenticates access but does not identify separate people.

## Restart and evidence reconciliation

Scheduled jobs that have never started may wait for their original window. A running batch becomes PAUSED_RESTART after an unclean restart; a graceful server shutdown pauses its schedules too. No member is dispatched by global startup recovery or the ordinary daemon task scan.

RUNNING/VERIFYING step markers across process death become UNKNOWN, including read-only calls. Pending/approved confirmations are invalidated. Explicit batch resume may issue a fresh confirmation for an unexecuted waiting step; it never reuses the old grant. Completed steps remain completed.

For unresolved effects use the existing authenticated interfaces:

1. `GET /api/agent/tasks/{task_id}/recovery` and batch report: inspect the step ID and wait for any active worker. Batch reports also account for executor helper threads that outlive timeouts.
2. Independently observe the postcondition. `POST /api/agent/tasks/{task_id}/settle` accepts a verdict with matching verified evidence/source/reference; a bare success flag is rejected. It does not replay the tool. Do not settle while an underlying operation is still live.
3. If settlement permits remaining work, explicitly resume the **batch** within its original window. A cancelled task remains cancelled; a completed effect is not repeated. Expired/cancelled batches cannot be revived. Prepare a fresh task for any new authorized work after reconciling old effects.

For a plan blocked before any dispatch, inspect its recovery state and correct the missing policy/tool configuration. Cancel that batch and prepare a fresh validated plan if required. Do not falsify step evidence to force it runnable.

## API

All routes use the existing bearer/auth policy. Task preparation: `POST /api/agent/tasks` with `defer_execution: true`; `run_async: false` by itself executes synchronously and is **not** deferral.

| Route under `/api/agent/overnight` | Purpose |
| --- | --- |
| `GET /readiness` | Scheduler status/limits, no model call |
| `GET /prepared` | Unexecuted PAUSED tasks outside any batch |
| `POST /batches` | `{task_ids, client_request_id, title, not_before, ends_at}` |
| `GET /batches` | Bounded history |
| `GET /batches/{id}` | Live task/evidence projection |
| `GET /batches/{id}/report` | Versioned report JSON |
| `POST /batches/{id}/tasks/{task_id}/review` | Append an idempotent operator decision; no execution |
| `GET /batches/{id}/tasks/{task_id}/reviews` | Latest 100 review entries, newest first |
| `GET /batches/{id}/tasks/{task_id}/artifacts/{criterion_id}` | Explicit authenticated snapshot download as base64 JSON |
| `POST /batches/{id}/pause` | Revoke further dispatch, preserve task progress |
| `POST /batches/{id}/resume` | Explicit admission after review, original window only |
| `POST /batches/{id}/cancel` | Cancel members only, preserve uncertainty |

Creation is idempotent by `client_request_id`; a changed payload using the same ID returns 409. Membership is server-owned, one batch per task. Only inactive PAUSED plans with zero executed attempts may be enrolled. Creation and resume fail with 503 if the daemon is not running; pause/cancel/report remain available.

The report is now schema version **2**. Existing execution outcomes remain; `goal_verification`, `operator_review` and `review_summary` are additive. Snapshot bytes and raw tool data are not part of reports. Preparation accepts optional `acceptance_criteria` only alongside `defer_execution: true` and a nonempty execution plan. Example criterion:

```json
{"id":"report","label":"Report contains summary and sources","kind":"json_fields","path":"D:/scratch/report.json","required":["summary","sources"]}
```

Review body: `{"client_request_id":"unique-request-id","decision":"ACCEPTED","note":"Reviewed"}`. `NEEDS_CHANGES` is the other decision. A changed payload sharing the same ID returns 409; the actor is server-owned. Unknown batch/task/criterion returns 404, unavailable snapshot or unresolved execution returns 409, invalid preparation/review input returns 422.

## Verification

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_overnight_batches.py
.venv\Scripts\python.exe scripts/verify_overnight_local.py
.venv\Scripts\python.exe -m pytest -q tests/test_overnight_results.py
.venv\Scripts\python.exe scripts/verify_overnight_results_local.py
.venv\Scripts\python.exe scripts/verify_overnight_results_browser.py
.venv\Scripts\python.exe scripts/verify_overnight_results_browser.py --scenario refresh
.venv\Scripts\python.exe scripts/verify_overnight_results_browser.py --width 390
```

The local acceptance creates a new directory under `artifacts/overnight_local/`, an isolated SQLite database and exclusive scratch files. It checks three sequential three-job batches plus real child-process exits immediately before/after an external file effect. It uses the actual TaskRuntime, ToolExecutor, verifier and daemon tick, with a harness-only file tool. It never loads a model, sends a screen, clicks a user app or reads a production queue.

The results acceptance uses a separate new directory under `artifacts/overnight_results_local/`. It checks three three-job batches with MET / NOT_MET / INCONCLUSIVE outcomes, immutable snapshots and persisted review, plus child exits before/after artifact observation and after the snapshot is durable but before task completion. Restart never replays actions/checks. Browser checks use installed Chrome, existing `websockets`, a fresh browser profile and an isolated console-only server with explicit fake APIs; they never start the production Aura runtime. See [the results report](AURA_OVERNIGHT_RESULTS_REPORT.md).

The experimental `agent/cognitive/overnight_runner.py` is not used by this service. Its JSON/CognitiveLoop experiments do not supply production scheduling or acceptance evidence. Phase 18's native-image Gemini HTTP 503 and Windows device acceptance remain separate blockers. A short software run is not a full-night soak.

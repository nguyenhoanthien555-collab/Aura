# Phase 18 — setup and acceptance runbook

Latest status (2026-10-30): Windows is interactive; Gemini / `gemini-flash-latest` synthetic image/native-tool request timed out after 61,438 ms. Previous HTTP 503 evidence remains under `artifacts/phase18_live/`. Phase 18 is **BLOCKED**, with zero new physical actions. See [measurements and verification](AURA_PHASE18_PERFORMANCE_REPORT.md).

## Start the console

Run the API with the project's virtual environment, then open its console:

```powershell
.venv\Scripts\python.exe -m server.main
```

In another terminal:

```powershell
.venv\Scripts\python.exe run_web_ui.py
```

The console is `/console` on the Core API port (normally 8000). Port 5050 is no longer used. Only the UI shell/assets are public; APIs require the server token. Enter the current `AURA_SERVER_AUTH_TOKEN` from the local `.env` into the console's password field. It is not embedded or persisted in the browser. Do not put it in the URL.

## Configure Desktop prerequisites

Back up local deployment configuration before editing it. Merge these settings with the existing configuration; do not replace the entire file or remove existing tool grants.

- Run one server process in the interactive Windows session and use the primary monitor.
- Enable the required GUI tools through existing `tools.allowed`: `click_mouse`, `move_mouse`, `drag_mouse`, `scroll_mouse`, `hover_mouse`, `type_text`, `press_keys`, `focus_window`, `list_windows`, `open_application`, `open_url`.
- Configure `tools.applications.notepad` as `["notepad.exe"]` for the scratch acceptance scenario. Application mappings remain local deployment configuration; they are not arbitrary remotely supplied command lines.
- Keep the desired existing `tools.auto_approve` levels. Other action approval is requested through the console; no global `dangerous` auto-approval is required for normal interactive operation.
- Restart after changing tool registration/application mappings. A policy grant cannot make an unregistered tool appear.
- In the web console choose the API provider, enter its model name and, if needed, store its API key through the existing provider-key form. This is separate from the Bearer server token.
- Enable capture and cloud transmission intentionally, save, and inspect `applied` versus `restart_required`. Restart when requested. Then run **Kiểm tra model thị giác**. Readiness lists any remaining blockers.

The shipped base configuration has Desktop capture off, no vision lane and only a small tool allowlist. These settings were not silently broadened by implementation. The latest-model alias returned HTTP 503/timeouts in earlier probes. The existing Gemini credential passed real synthetic-image/native-tool probes with gemini-3.1-flash-lite. Pinning a model in the acceptance CLI affects only that process; see AURA_PHASE18_WINDOWS_ACCEPTANCE.md for current evidence.

## Use a session

Select **Điều khiển Desktop**, enter a concrete goal and choose 1–50 steps (default 25). Conversation mode continues using normal chat. The current session is restored after a page refresh; an unresolved start request is retried only with its original request UUID.

If an action needs approval, inspect the exact tool/arguments/reason in the confirmation card. Approval still checks current tool policy, cloud/capture permission and screen stability. Rejection does not execute that action. A pause for visual stagnation with no pending action requires inspection/cancellation and a new goal rather than inventing an approval.

**Dừng** first requests cancellation. The UI waits for the active driver to stop before saying control has stopped. An action already admitted to the OS cannot be undone by cancellation. When connectivity is lost, treat the outcome as unknown.

After a server crash, reconnect and inspect the interrupted session. **Quan sát và đối soát lại** captures a local observation; it does not call the model, replay a click, or resume the old loop. Without a registered trusted postcondition, the goal remains unverified. Then explicitly create a new task if appropriate.

## Windows acceptance

Run only against scratch applications/data. The harness uses normal service, capture, model and ToolExecutor components with an isolated acceptance configuration; it does not modify production configuration or enable a general shell tool.

```powershell
.venv\Scripts\python.exe scripts/verify_phase18_desktop_live.py --run --provider gemini --model gemini-3.1-flash-lite --interactive-confirmations
```

Use `--model <configured-model>` if an explicit override is needed. The first request tests a synthetic image/native-tool response. If it fails, the harness records BLOCKED and issues no physical input. Its timestamp-independent UUID directory is under `artifacts/phase18_live/`; the latest summary is `artifacts/phase18_live_acceptance.json`.

To test the connection alone, use `--probe-only --provider gemini`. This sends only a generated marker image, does not capture the desktop and does not construct an executor. No provider is substituted. Missing credentials, authentication, rate/quota limits, transport failure, timeout, service outage, declared image/tool incompatibility and malformed responses have separate categories. HTTP 400 alone is a rejected request; it does not prove a capability gap. A wrong visual marker or missing native call is a failed contract, not proof of which capability is unsupported.

The live process reads the existing settings overlay and encrypted provider keys. Its mutable data, consent store, dynamic provenance and logs are redirected into that UUID directory before Aura imports. It uses the normal tool factory and DesktopSessionService without starting the main daemon or production queue. No deployment file is rewritten. The default report projects numeric timing and operational metadata; goals, input arguments, model text and screenshots are excluded. Keep the scratch journal local, since its existing goal field includes the scratch instructions.

The harness no longer auto-approves all GUI tools. Existing auto-approve risk levels remain effective in the isolated process; other actions pause for normal exact-call consent. `--interactive-confirmations` displays the pending action locally and passes the operator's decision through `service.confirm`, including the 60-second ceiling, screen drift checks and current admission. Without that flag it records BLOCKED at a pending confirmation. Consent decisions and unresolved requests are counted separately from manual corrections, which must stay zero.

The console now displays capture, context preparation, model wait, confirmation wait, admission, execution, settling and verification phases. Session `performance.stages` contains `count`, `total_ms`, `last_ms`, `errors` and `active_ms`; active time is provisional until that stage returns. Journal copies are checkpoint measurements, not live timers after restart. Stage sums are not wall time: safety checks, orchestration and other unmeasured work remain outside them. `actions_count` is the runtime's recorded action-attempt count, including blocked attempts; execution-stage count includes executor consent refusals. Neither count proves how many OS input events were delivered.

Unknown/time-out tool results stop the Desktop driver. A timed-out tool helper may remain alive; the same live service refuses new tasks. Stop/restart the dedicated executor process, inspect the independent result, then reconcile. Reconciliation never terminates a helper or replays input, and an image hash alone never establishes goal completion.

For repeatable software measurements and browser checks:

```powershell
.venv\Scripts\python.exe scripts/benchmark_phase18_loop.py --output artifacts/phase18_loop_after.json
.venv\Scripts\python.exe scripts/verify_phase18_browser.py --scenario legacy
.venv\Scripts\python.exe scripts/verify_phase18_browser.py --scenario stages
.venv\Scripts\python.exe scripts/verify_phase18_browser.py --scenario stages --width 390
```

The benchmark uses fake input/model/pixels and an isolated in-memory database. To measure the pre-edit implementation, pass `--baseline-source <preserved-source-directory>` with `agent/computer_use_runtime.py` and `agent/desktop_session.py`, plus a different output path. The recorded baseline and final runs use the same 100x60 fake frame, one action, two model requests, zero settle and five trials. They demonstrate payload reduction, not live latency or model accuracy. For a real before/after comparison, retain both UUID reports and use the same concrete provider/model, capture dimensions, policy, applications, cases, machine, desktop starting conditions and consent procedure. Retain every failure; do not mix fake and real results or claim Sol parity without paired tests.

The positive cases are three consecutive trials each of:

1. Open/focus Notepad; independently inspect the foreground application.
2. Type a unique marker into a new document and save a fresh scratch file; independently read its path/content.
3. Fill/submit the harness's loopback web form; independently inspect the received marker.

No manual correction is allowed within a trial. Preserve failure evidence and stop rather than silently replacing a failed run. Human approval requested by the normal safety flow must be recorded and is not a manual correction of the task.

After positive cases, perform and record these physical fault scenarios through the normal session API/console:

- Cancel while the real model request is pending; verify no later input is dispatched and distinguish acknowledgement from driver completion.
- At an actual pending-action confirmation, change the target screen using a controlled scratch window; verify stale approval does not dispatch the original action. Record the changed observation and the refusal/replan outcome.
- Terminate only the dedicated acceptance server process during a controlled scratch task. Restart it with the same journal, inspect `interrupted_unknown`, reject any old approval, and reconcile without replay. Independently inspect the scratch result before creating another task.

Record case IDs, configuration/model identity, request/run IDs, timestamps, tool/effect outcomes, independent postconditions and any human interaction. Redact unrelated desktop content in any exported evidence. Nine positive successes alone are not a complete phase sign-off; all fault scenarios and the software regressions are also required.

## Credential rotation and recovery

The replacement server token is in `.env`; external clients using the old token need re-pairing. The launcher reads `.env` automatically. Keep the private backup under `%LOCALAPPDATA%\Aura\phase18-backups` out of Git and HTTP serving.

The reusable rotation utility is `scripts/rotate_aura_console_token.py`. It backs up configuration outside the repository, strictly decrypts any existing encrypted key store before mutation and preserves provider keys under the replacement encryption secret. Do not rerun it merely to start the console: each run rotates the token again. A corrupt/undecryptable store stops rotation before configuration changes.

## Repeatable live loop comparison and final evidence

Use an interactive terminal for `--interactive-confirmations`; redirected/closed stdin cannot answer a normal prompt. No input should be corrected inside a trial. Each attempt keeps its own UUID report and journal, including failures.

`--acceptance-data <absolute prior phase18_live/UUID/data>` reuses the existing normal ToolConsentStore of a scratch attempt. Only existing directories under this repository's `artifacts/phase18_live` are accepted; deployment data is rejected. This reuses actual prior tool approvals, creates no approval, resumes no session and replays no action. New tool/contextual confirmations still use the ordinary exact-call service flow. The report records the initial consent names and every new prompt separately from manual corrections.

`--case application_focus|scratch_file|web_form` runs three trials of one task; default `all` runs all nine and stops on a failure. The owned blue setup window is verified foreground before every trial. Only owned Save As dialogs may be dismissed between trials; document buffers are retained. Setup clicks are counted separately. The host admission callback checks scratch foreground and loopback URL immediately before dispatch.

For a paired comparison, use the same concrete Gemini model, consent directory, task, screen, prompt, source, token/thinking settings and step/deadline limits. First pass `--completion-policy model`, then `--completion-policy postcondition` (default). The former waits for the model's final turn; the latter can finish after an action only when the existing trusted host verifier returns exactly True after fresh capture. Both require independent evidence for success. UNKNOWN/timeouts, cancellation or inconclusive verification never become completion. Record all failures; this comparison isolates completion policy, not every historical change or Sol performance.

Run the physical faults on a dedicated scratch server:

```powershell
.venv\Scripts\python.exe scripts/verify_phase18_faults_live.py --run --model gemini-3.1-flash-lite
```

This performs real pending-inference cancellation, owned-window RGB drift before normal approval, and killing its own identified child during a physical hover. Restart/reconcile must issue no model request or input. The script never terminates another server.

`report_phase18_acceptance.py --positive <nine-trial JSON> --faults <fault JSON> --before <baseline JSON...> --regression-log <pytest log>` combines evidence read-only. It refuses phase completion when a trial, task coverage, source hash, paired condition, fault, browser check or regression is missing. Latest individual-run pointers do not replace the immutable UUID reports. Default exports contain operational metadata, not images, model prose, raw tool arguments or credentials. `--debug-local` is optional local scratch diagnosis and prints arguments; do not publish that console output without review.

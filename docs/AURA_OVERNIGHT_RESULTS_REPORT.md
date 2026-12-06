# Overnight Results & Morning Review — implementation report

Status: **bounded software milestone implemented and verified**, 2026-10-29. This is not a real overnight soak, model acceptance or Windows/Android input acceptance.

The implementation extends the existing prepared-task overnight flow in `D:/AURA`. The `barnacle` checkout predates that implementation. Pre-existing dirty work in D:/AURA was preserved; targeted original source copies were saved outside the repository before editing. CodeGraph status failed with a schema error; no index was created or rebuilt.

## Behavior delivered

- Preparation optionally accepts up to five explicit artifact criteria: regular file observed, top-level JSON fields present, or Markdown headings present outside fenced code. Invalid criteria, duplicate IDs, dynamic references, empty plans and non-deferred creation are rejected before task insertion.
- Criteria create ordinary sealed read-only TaskRuntime verification steps after the original work. Typed semantic plans retain their existing integrity binding. The shared ToolExecutor, filesystem read roots, SENSITIVE consent, timeout helpers, finite-window admission and recovery remain authoritative. There is no second executor, model judge, implicit remediation or policy grant.
- Known unmet criteria do not replay or retry the original action. Unreadable/oversized/changing artifacts remain inconclusive. Interrupted verification remains UNKNOWN; completed action effects are never replayed to obtain evidence.
- A bounded snapshot and SHA-256 are stored in existing durable step results. Polling, reporting, downloading and reviewing read persisted evidence only. Corrupt snapshots or mismatched criterion bindings cannot claim success. Explicit authenticated download returns the observed bytes even after the live file changes.
- Report schema v2 separates execution outcome, declared-criteria verification and operator review. No-criteria tasks remain NOT_CONFIGURED. Automatic MET covers the declared conditions only, not factual accuracy or general semantic goal completion. Reports omit snapshots/raw tool arguments/results and system credentials.
- One additive SQLite review table provides append-only decisions with server-owned authenticated_operator attribution, ordered history and idempotent request IDs. A manual decision cannot change evidence, settle UNKNOWN, resume, replay or repair. Active workers and surviving timeout helpers block review/settlement.
- Morning Review supports snapshot download, review notes/history and explicit reconciliation through the existing recovery/settle API. Lost review responses retain their exact identity across page refresh. Manual settlement cannot inject an automatic goal verdict. Inspection/review remains available when the daemon is stopped.
- Runtime evidence persistence now retains evidence source and timestamp. An empty structured plan with criteria returns 422 rather than an uncaught runtime error.

## Verification evidence

| Checkpoint | Result | Artifact |
| --- | --- | --- |
| New results tests | 30 passed, included in focused and expanded checkpoints | `tests/test_overnight_results.py` |
| Runtime / overnight / recovery / API / filesystem / tools / typed pipeline / Desktop regression | 498 passed, 1 existing Windows symlink skip | `artifacts/overnight_results_final_tests.log` |
| Final API/runtime/results checkpoint after last validation fix | 105 passed | `artifacts/overnight_results_final_focused.log` |
| Chrome results UI, desktop viewport | 17 passed, explicit fake APIs | `artifacts/overnight_results_browser_results.json` |
| Same results checks, actual 390 px viewport | 17 passed | `artifacts/overnight_results_browser_results_mobile.json` |
| Actual page navigation / pending review restore | 8 passed | `artifacts/overnight_results_browser_refresh.json` |
| Existing overnight lost-response/consent/polling behavior | 19 passed | `artifacts/overnight_results_browser_legacy.json` |
| Existing history switching / unknown effects / XSS cases | 8 passed | `artifacts/overnight_results_browser_edges.json` |
| SQLite + scratch files + real verifier + daemon ticks | Three consecutive three-job batches; verdicts and review survive restart; no replay | `artifacts/overnight_results_local_acceptance.json` |
| Actual child-process exits around artifact verification | Three passed; UNKNOWN before durable evidence, explicit resume without replay after durable evidence | Same local acceptance artifact |

Pytest checkpoints overlap and must not be summed. The existing skipped filesystem symlink test requires a Windows privilege unavailable here (WinError 1314); it was not introduced or relaxed by this milestone. Browser counts repeat scenarios across viewports and are not unique test counts. Screenshots were visually checked. All UI verification servers and browser processes started by the harness were closed.

The local harness only writes newly created scratch directories, uses a harness-only registered file tool and never loads the production queue or model. Its six scenarios are software acceptance. No full-repository all-pass claim is made. The expanded checkpoint precedes the final empty-plan validation fix; the final focused checkpoint covers the changed API and runtime, and results/browser checks were rerun after final UI/parser cleanup.

See [the runbook](AURA_OVERNIGHT_RUNBOOK.md) and [the scope/API specification](AURA_OVERNIGHT_RESULTS_SPEC.md). `artifacts/overnight_results_acceptance_manifest.json` records source/evidence hashes; `artifacts/overnight_results_changes.patch` contains this milestone's source delta against the pre-edit dirty snapshot plus its new files.

## Remaining work

- Real user-workflow pilots and full-night soak: not run. The software harness supplies no measurement of overnight usefulness, spend or morning review duration.
- Semantic content judging, factual/source-quality checks, arbitrary test-command validators and automatic repair are outside this milestone.
- Batch budgets, reusable templates and dependent jobs remain next roadmap items. One batch/member admission, maximum 50 jobs / 12 hours and the one-process model remain unchanged.
- Original Phase 18 configured-model HTTP 503 / physical-device acceptance blockers remain separate. No credentials, production permissions, live tasks or deployment settings were changed here.

# Desktop computer-use integration — 2026-10-28

Aura now exposes a desktop session that can repeatedly observe the Windows screen, ask its configured model for one GUI action, execute it through the server's existing ToolExecutor, and observe the result. This integrates the previously script-facing ComputerUseRuntime into the server. It is a software integration milestone; it does not establish parity with any frontier model.

## Delivered behavior

- `agent/desktop_session.py` composes the existing runtime, local capture backend, coordinate transformer, model routing and shared executor. No second OS driver, permission store or planner is introduced.
- One session operates on the host at a time within the configured server process. Multiple server worker processes are unsupported. Automatic driving defaults to 25 steps, with a request ceiling of 50. A manual mode supports one round per API call. Concurrent operations return conflict; cancellation does not wait for the model call to return.
- The model receives only currently enabled GUI tools. Returning an unoffered tool or more than one call fails before dispatch. Session tools cannot switch the driver to Android. The executor remains the final capability/policy boundary.
- Actual local RGB frames set physical coordinate dimensions. There is no placeholder-image fallback in this service. Capture permissions are checked at observation and before dispatch. Remote Android vision is never reused as the desktop capture source. This delivery supports the primary monitor.
- A fresh observation precedes planning and follows execution. Model-declared completion is `model_reported_completion`, with `goal_verified=false`. A trusted, host-supplied completion verifier may explicitly establish `goal_verified`; this delivery does not install a general semantic verifier.
- Paused confirmation has a paired assistant tool request. Approval rechecks screen stability, current tool scope and capture permission, then observes the screen after dispatch. Missing/unreadable stability evidence blocks dispatch. Confirmation cannot be replayed. Action-specific approval is scoped through the existing ContextVar callback; it does not mutate global executor policy.
- Emergency interruption and server shutdown cancel the desktop session. Cancelling prevents later action dispatch once observed by the loop; it cannot undo an OS action already admitted or retract a network request already sent to the model.
- Provider routing reuses the existing vision lane, otherwise the chat lane. BrainRouter and configured fallback chains are resolved. The current `chatgpt_web` text bridge is excluded because it does not implement native image/tool turns. Unknown model vision capability remains subject to real acceptance; method presence alone is not proof that a configured model understands images.

## API use

All paths are under `/api/agent/computer/sessions`, use the existing Bearer authentication, and require a configured server token. Tokenless development mode cannot activate physical desktop control.

| Method / path | Purpose |
| --- | --- |
| `POST /api/agent/computer/sessions` | Start with `{ "goal": "…", "max_steps": 25, "auto_run": true }` |
| `GET /api/agent/computer/sessions/{run_id}` | Poll status, stop reason, verification flag and pending confirmation |
| `POST /api/agent/computer/sessions/{run_id}/advance` | Advance a running manual session |
| `POST /api/agent/computer/sessions/{run_id}/confirm` | Submit `{ "approved": true, "reason": "…" }` for the bound pending action |
| `POST /api/agent/computer/sessions/{run_id}/cancel` | Cancel the session |

The service exposes only the current session. It is volatile (`durable=false`); restarting Aura never replays mouse/keyboard input. Recovery Phase's durable TaskRuntime remains a separate authority. Do not present this desktop session as crash-resumable.

Runtime prerequisites are interactive Windows, `vision.enabled` not false, `vision.capture_screen=true`, `vision.monitor=1`, enabled desktop tools, a Bearer token, and a configured model/provider able to process images with native tool calling. Server-side HUD animation is disabled because the worker does not own the desktop GUI event loop.

## Verification and actual deployment status

**Final software result: 248 passed in 39.38 seconds across 13 related modules, including 35 desktop-session cases.**

The test suite and source hashes are recorded in `artifacts/desktop_computer_use_acceptance.json`; terminal output is in `artifacts/desktop_computer_use_test_run.log`. Tests use synthetic pixels, a deterministic model and recorded input. They test the real composition/runtime/executor/API boundary without moving the physical mouse or contacting a model provider.

The base repository configuration inspected during this work has `vision.capture_screen=false` and `llm.provider=chatgpt_web`. These values were not changed. Effective Control Hub settings and provider credentials were not deployed or validated. No screenshot was submitted to a live model, and no physical GUI task was executed as acceptance evidence.

## Remaining work toward the requested experience

1. Establish a working image + native-tool model connection and controlled real Windows acceptance: open/focus an application, edit a scratch document, navigate/search, detect an obstructed UI, and stop mid-task. Record observations and independently check the intended result.
2. Add chat/GUI session controls and visible progress so the user can issue and stop goals from Aura's interface. The current entry point is the API, not automatic natural-language chat dispatch.
3. Add task-specific goal postconditions and stronger target grounding. Current hazard rules and screen-difference checks are bounded heuristics, not a learned predictive world model or complete prompt-injection protection.
4. Connect real Desktop/Swarm work through durable task/lifecycle boundaries, preserving unknown outcomes and avoiding blind replay after crashes. Current specialist simulations remain explicitly simulated.
5. Validate DPI/multiple-monitor geometry and long-running real tasks before extending the supported monitor scope.

No physical-device acceptance, real-model success rate, full-repository test pass or Terra-equivalent capability is claimed by this report.

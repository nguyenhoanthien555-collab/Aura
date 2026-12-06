# Desktop computer-use integration — 2026-10-28

Goal: provide an explicit Aura desktop session that uses the configured model, actual screen capture and shared ToolExecutor. Reuse ComputerUseRuntime; do not introduce another planner, OS driver or permission store.

Acceptance:
- Authenticated start/status/advance/confirm/cancel APIs expose one desktop session on the host. Every action uses the shared executor and current policy.
- Only curated desktop tools are offered and callable. A returned tool outside the offered set is rejected before OS dispatch. Desktop sessions cannot silently switch to Android.
- Strict sessions allow one action decision per fresh observation. Invalid/missing capture blocks execution rather than substituting a mock image. Cancellation arriving during a model call prevents later dispatch.
- Model completion is labelled model-reported, not GOAL_VERIFIED. Independent completion verification is an injectable trusted seam; absent proof is explicitly unverified.
- Desktop capture obeys existing `vision.enabled` / `vision.capture_screen` configuration. Local desktop and remote Android observations cannot be confused.
- Tests use actual runtime + fake screen/input/model providers; hardware and real-model acceptance are reported separately.

First delivery is an explicit API session; natural-language chat selection, durable Swarm integration and general semantic goal verification remain later integration milestones. No claim of parity with a frontier model is made from passing unit tests.

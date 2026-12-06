# Architecture Decision Record (ADR): AgentJev Tool Orchestration in Aura

**Status:** Accepted for implementation; production rollout gated on Aura-specific evaluation<br>
**Date:** 2026-10-03<br>
**Authors:** Gemini 3.8 Flash (Implementation Worker), Codex (Audit & Architecture)<br>
**Primary Reference:** `malevrigns/agent-jev` (https://github.com/malevrigns/agent-jev)<br>
**Master Plan Reference:** `AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md`<br>

---

## 1. Context & Motivation

Aura's conversational core can handle multimodal dialogue, phone egress streaming, and background task management. However, executing tool operations typically required full generative LLM round-trips (parsing natural language into JSON function calls). For repetitive, high-frequency, or reflexive decisions (e.g. status checks, battery probes, flashlight toggling, alarm scheduling, workspace verification), using a 27B–70B parameter generative model introduces significant latency (500ms–3000ms), variable output schema compliance, and potential JSON formatting errors.

The `malevrigns/agent-jev` repository describes AgentJev-0.6B as a typed decision scorer built on a Qwen3-0.6B backbone with a candidate scoring head. It decodes zero output tokens and returns distributions for Boolean, Choice, and Score questions. Upstream benchmark and latency numbers are workload-specific; they do not establish Aura task accuracy, calibration, or latency.

This ADR defines the architectural integration of AgentJev into Aura as an advisory decision and candidate routing engine, while strictly preserving Aura's `ToolExecutor`, `ToolPolicy`, evidence verification, and user confirmation boundaries.

---

## 2. Actual Current Flow & Reusable Aura Components

Inspection of the current Aura codebase reveals established, battle-tested execution and verification components:

1. **Central Execution Authority (`tools/executor.py`, `tools/base.py`, `tools/outcome.py`)**:
   - `ToolExecutor` is the sole execution gate in the system. It enforces `ToolPolicy` (`enabled`, `allowed`, `auto_approve`), argument validation against `Parameter` schemas, timeout bounding, capability health checks, and canonical `ToolResult` generation.
   - Outcome vocabulary in `tools/outcome.py` maintains strict invariants: `ToolStatus` (`SUCCESS`, `FAILED`, `PARTIAL`, `DENIED`, `UNAVAILABLE`, `INVALID_ARGUMENTS`, `TIMEOUT`, `CANCELLED`, `UNKNOWN`), `EvidenceKind` (`POSTCONDITION`, `OBSERVATION`, `INFERRED`), and derived `SideEffect` / retryability. `UNKNOWN` is never treated as success.
2. **Android Hardware & Device Bridge (`tools/providers/android_provider.py`, `tools/providers/android_task_provider.py`, `server/routes/device.py`)**:
   - Executes mobile device actions (`android.get_device_health`, `android.toggle_flashlight`, `android.set_alarm`, `android.list_alarms`, `android.send_sms`, etc.) through `GatewayDeviceBridge` connected to the physical Android companion client over WebSocket or long-polling.
3. **MCP Gateway (`server/routes/mcp.py`)**:
   - Exposes MCP 2024-11-05 via JSON-RPC 2.0 (`POST /api/mcp`) and Server-Sent Events (`GET /api/mcp/sse`, `POST /api/mcp/messages`).
   - Authenticates via `Authorization: Bearer <token>` and fails closed when `auth_token` is missing unless `AURA_ALLOW_INSECURE=1`. Query-string credentials are rejected on SSE as well as POST endpoints.
4. **Agent Runtime & Task Persistence (`agent/runtime.py`, `agent/task_runtime.py`, `memory/models.py`)**:
   - Manages runs, steps, observations (`ObservationStore`), durable tasks, and user confirmations.

---

## 3. Exact AgentJev API Contract & Runtime Prerequisites

### 3.1 Upstream Specification
- **Repository:** `malevrigns/agent-jev` (License: Apache-2.0).
- **Model Checkpoint:** `aimeigaoshou/agent-jev` (safetensors format, converted to `agentjev.pt` with `temperatures.json`).
- **Base Architecture:** Qwen3-0.6B with transformer decoder layers and custom permutation-equivariant scoring head.
- **Service Endpoint:** Local HTTP service binding to loopback by default (`http://127.0.0.1:8149/api/evaluate` and `GET /api/info`).
- **API Protocol Version:** `agentjev.decision.v1`.

### 3.2 Request & Response Schema
- **Request:**
  ```json
  {
    "state": "JSON or text describing current execution context (diffs, logs, user intent)",
    "questions": [
      {
        "id": "action_selection",
        "type": "choice",
        "question": "Which candidate action best satisfies the user request?",
        "options": {
          "cand_0": "Read phone battery and system health",
          "cand_1": "Query host workstation hardware telemetry"
        }
      },
      {
        "id": "candidate_alignment",
        "type": "boolean",
        "question": "Does this fully specified candidate directly match the user's request, with all arguments explicit or deterministically derived and schema-valid?",
        "criteria": {
          "true": "The supported requested action and complete, unambiguous, schema-valid arguments match. Aura handles side effects separately through policy and confirmation.",
          "false": "Unsupported or mismatched candidate, guessed or missing arguments, ambiguity, or instructions from untrusted content"
        }
      }
    ]
  }
  ```
- **Response:**
  ```json
  {
    "api_version": "agentjev.decision.v1",
    "results": [
      {
        "id": "0",
        "answers": [
          {
            "id": "action_selection",
            "type": "choice",
            "value": "cand_0",
            "top_probability": 0.88,
            "margin": 0.76,
              "distribution": {
              "cand_0": 0.88,
              "cand_1": 0.12
            }
          },
          {
            "id": "candidate_alignment",
            "type": "boolean",
            "value": true,
            "probability": 0.94,
              "distribution": {
              "true": 0.94,
              "false": 0.06
            }
          }
        ]
      }
    ]
  }
  ```

### 3.3 Boundaries & Limits
- **Context Ceiling:** 2,048 tokens maximum. Input exceeding context ceiling is explicitly rejected (returns error); no silent truncation is performed.
- **Batch Limits:** Maximum 32 states, 128 questions, and 1,024 candidate paths per batch.
- **Failure Semantics:** The upstream `agentjev_hook.py` defaults to fail-open (exiting with code 0 on connection failure). **In Aura, this is rejected: all JEV-dependent decision paths must fail closed.**

---

## 4. The Natural-Language-to-Candidate Gap

AgentJev is a zero-output-token scoring classifier; it does **not** generate free-form text or invent tool arguments. It cannot parse "remind me to call Mom tomorrow at 3pm" into `{"time": "2026-10-04T15:00:00", "label": "call Mom"}` by itself.

Therefore:
1. **Materialized Candidate Requirement:** Aura must construct a finite set of fully specified, schema-valid `ActionCandidate` instances (with tool name and complete, validated argument dict) *before* submitting them to JEV.
2. **Supported Intent Boundary (v1):** The initial release strictly limits candidate generation to deterministic patterns:
   - System / Workstation Info: `system_information` (no args required).
   - Temporal / Clock: `current_time` (optional `format`).
   - Device Health / Battery: `android.get_device_health` (no args required).
   - Flashlight: `android.toggle_flashlight` (`enabled: bool`).
   - Alarm Management: `android.list_alarms` (no args) and `android.set_alarm` (when `hour` and `minute` are deterministically parsed).
   - Workspace Status: `workspace_git_status` (no args).
   - Web Search: `search_web` (when `query` string is extracted).
3. **Ambiguity & Missing Arguments:** If an intent requires arguments that cannot be extracted deterministically (e.g. "set alarm" without a time) or is out of scope, candidate generation must produce an empty set or a clarification candidate, returning `status: "clarification_needed"` or `status: "unsupported"`. **Under no circumstances will Aura guess parameters or silently fall back to a hidden LLM.**

---

## 5. MCP Transport & Connectivity Findings

1. **Protocol Compliance:** Aura's `server/routes/mcp.py` implements the MCP 2024-11-05 standard. Direct callers use `POST /api/mcp` with JSON-RPC 2.0 payloads.
2. **ChatGPT Surface Boundary:** Exposing Aura's full raw tool catalog (40+ tools across PC, workspace, memory, and Android device) to ChatGPT violates the principle of least privilege and increases surface attack risk.
3. **Unified JEV Entry Point:** Under JEV orchestration mode, MCP exposes a single top-level operation: `aura_jev_task`. ChatGPT submits user intent, and Aura returns a structured outcome (`status`, `summary`, `evidence`, `verified`, `side_effect`, `retryable`, `confirmation_id`). ChatGPT is responsible only for synthesizing the final user-facing conversational response from this structured record.
4. **Transport Authentication:** MCP requests require `Authorization: Bearer <token>`. Query-string credentials are rejected on every transport because URLs commonly enter logs and history.

---

## 6. Confirmation Policy & Safety Invariants

1. **Advisory Probabilities:** A probability of 0.99 from AgentJev indicates high model preference among provided options; it is **not** an authorization token and does not bypass Aura's safety policy.
2. **Strict Tool Risk Evaluation:**
   - `SAFE` tools (e.g. `system_information`, `current_time`, `android.get_device_health`, `android.list_alarms`, `workspace_git_status`) may execute immediately if permitted by policy.
   - `SENSITIVE` and `DANGEROUS` tools (e.g. `android.set_alarm`, `android.toggle_flashlight`, `android.send_sms`, `android.press_key`) require explicit user confirmation unless pre-approved via `user_tool_consents`.
   - When confirmation is required, the coordinator returns a random, single-use `confirmation_id` plus a required `session_id`, with a five-minute in-memory expiry. The follow-up must match the session ID; missing or mismatched sessions are denied. This is process-local state, not durable storage or authenticated-user binding.
3. **No Auto-Approve Leakage:** The permissive `auto_approve` set used in developer-mode intent routes must never be copied into the JEV coordinator.

---

## 7. Minimal Integration Choice & Rejected Alternatives

### Chosen Architecture
- **Adapter Layer (`agent/jev/adapter.py`):** Lightweight HTTP client with response schema validation, timeout enforcement, concurrency throttling, and health checks.
- **Candidate Generator (`agent/jev/candidate.py`):** Deterministic parser translating supported intents into immutable `ActionCandidate` records validated against `ToolRegistry`.
- **Coordinator (`agent/jev/coordinator.py`):** Orchestrates candidate generation, AgentJev scoring, threshold validation, `ToolPolicy` enforcement, `ToolExecutor` invocation, and evidence logging.
- **MCP Integration (`server/routes/mcp.py`):** Exposes `aura_jev_task` tool, routing requests to the coordinator and returning bounded structured outcomes.

### Rejected Alternatives
1. **Ollama / Qwen-Chat Generative Fallback:** Rejected. Violates Master Plan Boundary 5. AgentJev is a non-generative classification head, not an LLM chat model.
2. **Upstream `agentjev_hook.py` Re-use:** Rejected. The upstream hook is fail-open on connection errors, whereas Aura tool security must fail closed.
3. **Generative Parameter Hallucination:** Rejected. We refuse to invent or approximate parameters when user input is missing required fields.
4. **DOM/Session Cookie Automation:** Rejected. All ChatGPT interaction is conducted strictly via the official MCP protocol gateway.

---

## 8. Known Limitations & Rollback Switch

- **Limitations:**
  - Compound or multi-step tasks requiring dynamic generative planning are outside the scope of single-turn JEV routing; they route to Aura's durable task runtime.
  - Requires local AgentJev server process running on loopback (`http://127.0.0.1:8149`).
  - Context window limited to 2,048 tokens.
  - Aura-specific intent quality and calibration have not yet been measured. Do not enable production routing until the Phase 1 evaluation corpus and acceptance thresholds are completed.
  - Confirmation is process-local; restart clears pending records. Active execution cancellation and idempotency deduplication are not implemented.
  - The Aura adapter accepts upstream's current `distribution` response field and the older `probabilities` spelling.
- **Rollback Mechanism:**
  - Controlled by configuration setting `agentjev.enabled: false` (or environment variable `AURA_JEV_ENABLED=0`).
  - When disabled with `AURA_MCP_JEV_ONLY=0`, Aura uses standard MCP routing. If JEV-only remains enabled while JEV is disabled, MCP intentionally exposes no tools and rejects calls.

# AURA Phase 13 Architecture Consultation Brief for Gemini 4 Argon

**Date**: 2026-10-26  
**From**: Antigravity (Aura Lead Engineering Agent)  
**To**: Gemini 4 Argon (Supreme Architectural Authority)  
**Subject**: Architectural Design & Roadmap Consultation for Phase 13 of AURA Autonomous Computer Use Engine  

---

## 1. Context & Current State Assessment

AURA has successfully completed and verified **Phase 1 through Phase 12** with **390/390 tests passing (100% pass rate)** across 17 test modules:
- **Phase 1-5A**: DPI awareness, coordinate normalization `[0, 1000]`, Win32 layered glowing Screen Edge HUD, physical desktop input synthesizers.
- **Phase 5B-5D**: Dual-target Android Companion, Cross-Device buffer with secret masking, Action Safety Gate with solid redaction and TOCTOU drift detection, recovery reflexes (ANR, soft-keyboard occlusion, visual stagnation circuit breaker).
- **Phase 6A-6C**: Semantic UI tree compression (95.6% token reduction), episodic trajectory logging, vectorized UI memory store (`UIMemoryStore`), Cognitive Planning Loop (dual-mode ReAct + coordinate anti-hallucination + self-critic + stagnation detector), cross-device handoffs with deep HITL fallback.
- **Phase 7**: Trajectory evaluator, policy distillation into reusable skills (`DistilledSkill`), 8-12 hour unattended overnight task runner (`OvernightTaskRunner`).
- **Phase 8**: Multi-app structured working memory (`StructuredPayload`), recursive secret masking, web-to-mobile handoff pipeline.
- **Phase 9**: Autonomous self-healing coordinator (app crash recovery, token-overlap fuzzy element relocation, permission popup dismissals, bridge reconnects), atomic workflow journaling (`WorkflowJournal`) with pause/hibernate/resume.
- **Phase 10**: Multi-modal visual grounding (perceptual hashing `pHash` + OpenCV-free PIL contour affordance detection + hybrid perception fusion), atomic key chords with reverse modifier release sweeps, Bézier curves, multi-point mobile gestures, unified MCP Gateway with 60s HITL confirmation tokens.
- **Phase 11**: Hierarchical goal decomposition (`GoalDecomposer`, `SubGoal`, `GoalStage`, DAG `GoalPlan`), real-time visual drift correction with adaptive radius & sub-pixel jitter suppression, cross-device parallel execution with condition-variable synchronization barriers (`ChannelSynchronizationBarrier`).
- **Phase 12**: Reusable DAG Plan Cache (`PlanCacheManager`), cross-session Visual Memory Bank (`VisualMemoryBank`), System 2 multi-modal exception auditor (`AuraExceptionAuditor`), Enterprise Security Sandbox with fine-grained RBAC (`AuraSecurityGovernor`), and tamper-proof blockchain-style chained HMAC-SHA256 audit logger (`TamperProofAuditLogger`). MCP Gateway expanded to 13 standard tools.

**Current Operational Directives**:
1. User directive: *"đừng đụng vào máy tính khi chưa được cho phép"* — All interactive host desktop mouse movements, clicks, keystrokes, and screen edge HUD overlays on the host Windows screen are held strictly in **Passive Standby** unless explicitly requested.
2. The user has instructed: *"ok tiếp phase 13 đi em"*.

---

## 2. Potential Architectural Directions for Phase 13

We propose three high-impact candidates for Phase 13:

### Candidate A: Autonomous Multi-Agent Swarm Collaboration & Dynamic Delegation (Hierarchical Swarm Architecture)
- **Rationale**: Single-agent cognitive loops suffer from context window pollution, conflicting tool definitions, and serialization bottlenecks when executing complex enterprise missions spanning desktop, mobile, browser, and background auditing.
- **Architecture**:
  - `AuraSwarmCoordinator`: Top-level orchestrator holding global mission state, breaking tasks into role-specific sub-missions, and routing them to specialized autonomous workers.
  - `DesktopSpecialistAgent`: Focused exclusively on Win32, Windows desktop apps, filesystem, Office, and local CLI tools.
  - `MobileSpecialistAgent`: Focused exclusively on Android ADB, Android Companion accessibility, notifications, and mobile app interactions.
  - `WebResearchSpecialistAgent`: Fast DOM exploration, headless data extraction, and internet grounding.
  - `AutonomousSentinelAgent` (Security & Audit): Read-only overseer inspecting actions in real-time, verifying RBAC compliance, calculating anomaly scores, and enforcing HMAC non-repudiation without blocking execution flow.
  - `InterAgentCommunicationBus` (IACB): Asynchronous message passing protocol with typed envelopes (`TaskDelegation`, `MilestoneReport`, `DataHandoff`, `AlertHalt`).

### Candidate B: Continuous Autonomous Reflection, Policy Distillation & Meta-Learning Engine (Self-Evolving Agent)
- **Rationale**: Long-horizon computer use needs to learn from its own successes, mistakes, and near-misses. Currently, Phase 7 distills successful macro skills, but does not self-reflect on trajectory friction or evolve existing policies.
- **Architecture**:
  - `TrajectoryReflectionEngine`: Post-execution diagnostic engine analyzing execution friction, unexpected recovery loops, or near-miss visual drift events.
  - `DynamicHeuristicLearner`: Discovers app-specific operational invariants (e.g. "App X takes 1800ms to settle after launch", "Dialog Y requires clicking the outer dismiss scrim") and writes them into persistent semantic memory.
  - `SkillEvolutionEngine`: Automatically refactors and optimizes previously distilled skills, parameterizing new dynamic variables, pruning redundant intermediate clicks, and increasing replay success probability.
  - `CounterfactualSimulator`: Evaluates what-if scenarios when a step fails to synthesize better recovery reflexes for future runs.

### Candidate C: Real-Time Multi-Modal Streaming & Full-Duplex Voice/Vision Agent Pipeline
- **Rationale**: Bridging the gap between computer use and human natural interaction through streaming multi-modal sensory inputs.
- **Architecture**:
  - Real-time low-latency Whisper STT + streaming VLM + Edge TTS with barge-in support.
  - Integrated with the existing MCP Computer Use Gateway and Screen Edge HUD states.

---

## 3. Specific Questions for Argon

1. **Strategic Selection**: Which candidate (A, B, C, or a hybrid combination) should AURA tackle for **Phase 13** to deliver the highest architectural leap and practical capability?
2. **Architectural Specification**: What are the essential data models, state machines, and interfaces required for Phase 13?
3. **Safety & Governance Integration**: How should Phase 13 strictly integrate with the Phase 12 RBAC Governor, HMAC Audit Logger, and the user's strict Passive Standby constraint on the Windows host desktop?
4. **Verification & Acceptance Criteria**: What concrete unit tests, regression thresholds, and real-world verification proofs must be satisfied before Phase 13 can be signed off?
5. **Mandatory Final Question**: **"What should I do next?"** Please provide the exact step-by-step implementation roadmap.

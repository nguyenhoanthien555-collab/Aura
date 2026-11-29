"""
Handoff Pipeline & Cross-Device Workflow Coordinator.

Orchestrates seamless context extraction, multi-app structured payloads, and
cross-platform target switching between Windows Desktop and Android Companion
with active ScreenEdgeOverlay visual state transitions.

Phase 8: Long-Horizon Multi-App Workflows & Web-to-Mobile Handoff.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

from agent.cognitive.working_memory import WorkingMemoryBuffer, deep_mask_sensitive_data
from core.logger import logger

try:
    from agent.cognitive.self_healing import HealingResultStatus, HealingStrategyType, SelfHealingCoordinator
    from agent.cognitive.workflow_journal import WorkflowJournal, WorkflowSnapshot
except ImportError:
    SelfHealingCoordinator = None  # type: ignore
    WorkflowJournal = None  # type: ignore


class HandoffStage(str, Enum):
    """Execution stages of a cross-device handoff."""

    EXTRACT = "extract"
    SWITCH_TARGET = "switch_target"
    POPULATE = "populate"
    VERIFY = "verify"
    COMPLETE = "complete"


class HandoffState(str, Enum):
    """State machine lifecycle states."""

    IDLE = "IDLE"
    EXTRACTING = "EXTRACTING"
    SWITCHING_TARGET = "SWITCHING_TARGET"
    POPULATING = "POPULATING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass
class CrossDeviceWorkflowStep:
    """A single discrete step within a multi-platform workflow."""

    stage: HandoffStage
    target: str  # "desktop" or "mobile"
    action_type: str  # e.g. "extract_payload", "switch_target", "type", "click", "verify"
    app_identity: str = ""
    target_text: Optional[str] = None
    input_value: Optional[str] = None
    payload_key: Optional[str] = None
    timeout_ms: int = 2000  # Argon Refinement 1: 2000ms max timeout for settle/bridge
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage.value if isinstance(self.stage, HandoffStage) else str(self.stage),
            "target": self.target,
            "action_type": self.action_type,
            "app_identity": self.app_identity,
            "target_text": self.target_text,
            "input_value": self.input_value,
            "payload_key": self.payload_key,
            "timeout_ms": self.timeout_ms,
            "metadata": dict(self.metadata),
        }


@dataclass
class CrossDeviceWorkflow:
    """Full definition of a cross-platform composite workflow."""

    workflow_id: str
    goal: str
    steps: list[CrossDeviceWorkflowStep] = field(default_factory=list)
    current_step_index: int = 0
    extracted_payload_key: Optional[str] = None
    status: HandoffState = HandoffState.IDLE
    metadata: dict[str, Any] = field(default_factory=dict)

    def current_step(self) -> Optional[CrossDeviceWorkflowStep]:
        if 0 <= self.current_step_index < len(self.steps):
            return self.steps[self.current_step_index]
        return None

    def advance(self) -> bool:
        self.current_step_index += 1
        return self.current_step_index < len(self.steps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "goal": self.goal,
            "steps": [s.to_dict() for s in self.steps],
            "current_step_index": self.current_step_index,
            "extracted_payload_key": self.extracted_payload_key,
            "status": self.status.value if isinstance(self.status, HandoffState) else str(self.status),
            "metadata": dict(self.metadata),
        }


class HandoffCoordinator:
    """
    Coordinates context transfer, device target switching, variable interpolation,
    and visual feedback HUD transitions across platform boundaries.
    """

    DEFAULT_SETTLE_TIMEOUT_MS = 2000  # Argon Refinement 1

    def __init__(
        self,
        working_memory: Optional[WorkingMemoryBuffer] = None,
        overlay: Optional[Any] = None,
        settle_timeout_ms: int = DEFAULT_SETTLE_TIMEOUT_MS,
        journal: Optional[Any] = None,
        self_healing_coordinator: Optional[Any] = None,
    ):
        self.working_memory = working_memory or WorkingMemoryBuffer()
        self.overlay = overlay
        self.settle_timeout_ms = settle_timeout_ms
        self.journal = journal
        self.self_healing_coordinator = self_healing_coordinator
        self._state = HandoffState.IDLE

    @property
    def state(self) -> HandoffState:
        return self._state

    def prepare_handoff(
        self,
        from_target: str,
        to_target: str,
        payload_key: Optional[str] = None,
    ) -> bool:
        """
        Verify prerequisite conditions before triggering a device handoff.
        Checks payload existence and validates that secrets are sanitized for logging.
        """
        self._state = HandoffState.SWITCHING_TARGET
        logger.info("HandoffCoordinator: preparing handoff from '%s' to '%s'", from_target, to_target)

        if payload_key:
            clean_key = payload_key.strip().lower()
            if not self.working_memory.has_payload(clean_key) and not self.working_memory.has_variable(clean_key):
                logger.error("HandoffCoordinator: prerequisite payload/variable '%s' not found", clean_key)
                self._state = HandoffState.FAILED
                return False

            # Safe telemetry logging with deep masking (Argon Refinement 2)
            masked_payload = None
            if self.working_memory.has_payload(clean_key):
                masked_payload = self.working_memory.get_payload_entry(clean_key).masked_data()
            elif self.working_memory.has_variable(clean_key):
                masked_payload = self.working_memory.get_variable_entry(clean_key).masked_value()

            logger.info("HandoffCoordinator: handoff payload '%s' confirmed: %s", clean_key, masked_payload)

        return True

    def execute_target_switch(
        self,
        to_target: str,
        overlay: Optional[Any] = None,
        settle_delay_ms: Optional[int] = None,
    ) -> bool:
        """
        Execute target switch with visual feedback HUD adjustments and settle delay.

        - If to_target == "mobile": transitions HUD to Dimmed Mode (alpha=60..115)
          visually indicating focus shifted to mobile companion.
        - If to_target == "desktop": transitions HUD to full Cyber Purple prominence.
        - Enforces explicit settle delay (default 2000ms per Argon Refinement 1)
          to accommodate ADB command latency and window focus transitions.
        """
        active_overlay = overlay or self.overlay
        delay_ms = settle_delay_ms if settle_delay_ms is not None else self.settle_timeout_ms

        logger.info(
            "HandoffCoordinator: switching target to '%s' (settle_delay=%dms)",
            to_target,
            delay_ms,
        )

        if active_overlay:
            try:
                if to_target.lower() == "mobile":
                    # Companion active: gentle low-intensity breathing
                    active_overlay.set_dimmed(True)
                else:
                    # Desktop active: full intensity Cyber Purple
                    active_overlay.set_color_mode("purple")
                    active_overlay.set_dimmed(False)
            except Exception as e:
                logger.warning("HandoffCoordinator: overlay transition error: %s", e)

        # Enforce bridge & settle timeout (Argon Refinement 1)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)

        return True

    def populate_template(
        self,
        text_template: str,
        payload_key: Optional[str] = None,
        strict: bool = False,
    ) -> str:
        """
        Interpolate text template using active variables and structured payloads in working memory.
        Supports dotted paths (e.g. '{event.title} at {event.time} in {event.location}').
        """
        interpolated = self.working_memory.substitute_variables(text_template)
        if strict and "{" in interpolated and "}" in interpolated:
            raise ValueError(f"Template contains unresolved variables: {interpolated}")
        return interpolated

    def complete_workflow(
        self,
        success: bool = True,
        overlay: Optional[Any] = None,
    ) -> None:
        """
        Finalize workflow state and update Screen Edge HUD.
        - Success: Emerald Green (#10B981) at full brightness.
        - Failure: Warning Amber (#F59E0B) at full brightness.
        """
        active_overlay = overlay or self.overlay
        self._state = HandoffState.COMPLETED if success else HandoffState.FAILED
        logger.info("HandoffCoordinator: workflow completed (status=%s)", self._state.value)

        if active_overlay:
            try:
                if success:
                    active_overlay.set_color_mode("emerald")
                    active_overlay.set_dimmed(False)
                else:
                    active_overlay.set_color_mode("amber")
                    active_overlay.set_dimmed(False)
            except Exception as e:
                logger.warning("HandoffCoordinator: completion overlay transition error: %s", e)

    def execute_workflow(
        self,
        workflow: CrossDeviceWorkflow,
        execute_step_fn: Callable[[CrossDeviceWorkflowStep], bool],
        overlay: Optional[Any] = None,
        start_step_index: int = 0,
    ) -> bool:
        """
        Execute an end-to-end multi-platform workflow with state tracking,
        persistent journaling, autonomous self-healing, and HUD synchronization.
        """
        active_overlay = overlay or self.overlay
        workflow.status = HandoffState.EXTRACTING
        self._state = HandoffState.EXTRACTING
        logger.info("HandoffCoordinator: starting workflow '%s': %s (start_step=%d)", workflow.workflow_id, workflow.goal, start_step_index)

        completed_steps: list[int] = list(range(start_step_index))

        # Initial journal snapshot if journal is enabled
        if self.journal:
            try:
                from agent.cognitive.workflow_journal import WorkflowSnapshot
                snap = WorkflowSnapshot(
                    workflow_id=workflow.workflow_id,
                    name=workflow.workflow_id,
                    goal=workflow.goal,
                    status="RUNNING",
                    current_step_index=start_step_index,
                    completed_steps=completed_steps,
                    total_steps=len(workflow.steps),
                    target=workflow.steps[start_step_index].target if start_step_index < len(workflow.steps) else "desktop",
                    working_memory_payloads=self.working_memory.to_dict().get("payloads", {}),
                    working_memory_variables=self.working_memory.to_dict().get("variables", {}),
                )
                self.journal.save_snapshot(snap)
            except Exception as e:
                logger.debug("HandoffCoordinator: Initial journal save warning: %s", e)

        for step_idx in range(start_step_index, len(workflow.steps)):
            step = workflow.steps[step_idx]
            workflow.current_step_index = step_idx
            logger.info(
                "HandoffCoordinator: executing step %d/%d [stage=%s, target=%s, action=%s]",
                step_idx + 1,
                len(workflow.steps),
                step.stage.value,
                step.target,
                step.action_type,
            )

            # Stage-specific coordinator hooks
            if step.stage == HandoffStage.SWITCH_TARGET or step.action_type == "switch_target":
                self.prepare_handoff(
                    from_target="desktop" if step.target == "mobile" else "mobile",
                    to_target=step.target,
                    payload_key=step.payload_key or workflow.extracted_payload_key,
                )
                self.execute_target_switch(
                    to_target=step.target,
                    overlay=active_overlay,
                    settle_delay_ms=step.timeout_ms,
                )

            elif step.stage == HandoffStage.POPULATE:
                self._state = HandoffState.POPULATING
                # If input_value has template placeholders, interpolate them
                if step.input_value and "{" in step.input_value:
                    step.input_value = self.populate_template(step.input_value, step.payload_key)

            elif step.stage == HandoffStage.VERIFY:
                self._state = HandoffState.VERIFYING

            # Execute concrete action step callback
            ok = execute_step_fn(step)

            # Autonomous Self-Healing on Step Failure (Phase 9)
            if not ok and self.self_healing_coordinator:
                logger.warning(
                    "HandoffCoordinator: Step %d failed. Engaging SelfHealingCoordinator...",
                    step_idx + 1,
                )
                try:
                    from agent.cognitive.self_healing import HealingResultStatus, HealingStrategyType
                    heal_res = self.self_healing_coordinator.execute_healing_cycle(
                        strategy_type=HealingStrategyType.APP_CRASH if step.target == "mobile" else HealingStrategyType.ELEMENT_RELOCATION,
                        step_index=step_idx,
                        recovery_fn=lambda: self.self_healing_coordinator.app_crash_strategy.recover(
                            package_or_activity=step.app_identity or "android.settings.SETTINGS",
                            target=step.target,
                        ),
                        overlay=active_overlay,
                        target=step.target,
                    )
                    if heal_res.status == HealingResultStatus.SUCCESS:
                        logger.info("HandoffCoordinator: Self-healing reflex succeeded. Retrying step %d...", step_idx + 1)
                        ok = execute_step_fn(step)
                except Exception as e:
                    logger.error("HandoffCoordinator: Self-healing error: %s", e)

            if not ok:
                logger.error("HandoffCoordinator: step %d failed permanently", step_idx + 1)
                workflow.status = HandoffState.FAILED
                self.complete_workflow(success=False, overlay=active_overlay)
                if self.journal:
                    try:
                        from agent.cognitive.workflow_journal import WorkflowSnapshot
                        fail_snap = WorkflowSnapshot(
                            workflow_id=workflow.workflow_id,
                            name=workflow.workflow_id,
                            goal=workflow.goal,
                            status="FAILED",
                            current_step_index=step_idx,
                            completed_steps=completed_steps,
                            total_steps=len(workflow.steps),
                            target=step.target,
                            error_message=f"Step {step_idx + 1} failed",
                            working_memory_payloads=self.working_memory.to_dict().get("payloads", {}),
                            working_memory_variables=self.working_memory.to_dict().get("variables", {}),
                        )
                        self.journal.save_snapshot(fail_snap)
                    except Exception:
                        pass
                return False

            completed_steps.append(step_idx)

            # Persist step progress to journal
            if self.journal:
                try:
                    from agent.cognitive.workflow_journal import WorkflowSnapshot
                    step_snap = WorkflowSnapshot(
                        workflow_id=workflow.workflow_id,
                        name=workflow.workflow_id,
                        goal=workflow.goal,
                        status="RUNNING",
                        current_step_index=step_idx + 1,
                        completed_steps=completed_steps,
                        total_steps=len(workflow.steps),
                        target=step.target,
                        working_memory_payloads=self.working_memory.to_dict().get("payloads", {}),
                        working_memory_variables=self.working_memory.to_dict().get("variables", {}),
                    )
                    self.journal.save_snapshot(step_snap)
                except Exception as e:
                    logger.debug("HandoffCoordinator: Step journal save warning: %s", e)

        workflow.status = HandoffState.COMPLETED
        self.complete_workflow(success=True, overlay=active_overlay)

        # Final completion journal snapshot
        if self.journal:
            try:
                from agent.cognitive.workflow_journal import WorkflowSnapshot
                final_snap = WorkflowSnapshot(
                    workflow_id=workflow.workflow_id,
                    name=workflow.workflow_id,
                    goal=workflow.goal,
                    status="COMPLETED",
                    current_step_index=len(workflow.steps),
                    completed_steps=completed_steps,
                    total_steps=len(workflow.steps),
                    target=workflow.steps[-1].target if workflow.steps else "desktop",
                    working_memory_payloads=self.working_memory.to_dict().get("payloads", {}),
                    working_memory_variables=self.working_memory.to_dict().get("variables", {}),
                )
                self.journal.save_snapshot(final_snap)
            except Exception:
                pass

        return True

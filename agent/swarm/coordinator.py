"""
AURA Swarm Coordinator
Phase 13: Hierarchical Multi-Agent Swarm Collaboration & Autonomous Delegation

Top-level mission manager coordinating specialized workers across Desktop,
Mobile, Web, and Security Sentinel via the Inter-Agent Communication Bus (IACB).
"""

from __future__ import annotations

import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from agent.swarm.iacb import (
    InterAgentCommunicationBus,
    SwarmMessage,
    MessageType,
    TaskDelegation,
    MilestoneReport,
    DataHandoff,
    AlertHalt,
)
from agent.swarm.workers import SpecialistWorker, AutonomousSentinelAgent
from agent.cognitive.goal_decomposer import GoalPlan, GoalStage, SubGoal
from agent.cognitive.plan_cache import PlanCacheManager
from agent.cognitive.exception_auditor import AuraExceptionAuditor
from agent.security.governor import AuraSecurityGovernor
from agent.security.audit_logger import TamperProofAuditLogger

logger = logging.getLogger("AuraSwarmCoordinator")


@dataclass
class SubMission:
    submission_id: str
    target_worker: str
    sub_goal: Dict[str, Any]
    status: str = "PENDING"  # PENDING, RUNNING, COMPLETED, FAILED, HALTED
    result: Optional[Dict[str, Any]] = None
    progress_pct: float = 0.0
    error: Optional[str] = None


@dataclass
class MissionState:
    mission_id: str
    goal: str
    stages: List[List[SubMission]] = field(default_factory=list)
    status: str = "PENDING"  # PENDING, RUNNING, COMPLETED, FAILED, HALTED
    shared_context: Dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    halt_reason: Optional[str] = None

    def is_finished(self) -> bool:
        return self.status in {"COMPLETED", "FAILED", "HALTED"}


class AuraSwarmCoordinator:
    """
    Top-level orchestrator holding global mission state (MissionGraph),
    routing sub-goals to specialist agents, managing cross-agent handoffs,
    and enforcing security and resilience invariants.
    """

    def __init__(
        self,
        coordinator_id: str = "coordinator",
        bus: Optional[InterAgentCommunicationBus] = None,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
        plan_cache: Optional[PlanCacheManager] = None,
        exception_auditor: Optional[AuraExceptionAuditor] = None,
    ):
        self.coordinator_id = coordinator_id
        self.bus = bus or InterAgentCommunicationBus()
        self.governor = governor
        self.audit_logger = audit_logger
        self.plan_cache = plan_cache
        self.exception_auditor = exception_auditor

        self._lock = threading.RLock()
        self.workers: Dict[str, SpecialistWorker] = {}
        self.missions: Dict[str, MissionState] = {}
        self._completion_events: Dict[str, threading.Event] = {}

        self._subscribe_to_bus()

    def _subscribe_to_bus(self) -> None:
        self.bus.subscribe(self.coordinator_id, self.handle_message)

    def register_worker(self, worker: SpecialistWorker) -> None:
        with self._lock:
            self.workers[worker.agent_id] = worker
            logger.info(f"Registered swarm worker '{worker.agent_id}' (role: {worker.role})")

    def handle_message(self, message: SwarmMessage) -> None:
        with self._lock:
            if message.message_type == MessageType.MILESTONE_REPORT:
                self.on_milestone_report(message)
            elif message.message_type == MessageType.DATA_HANDOFF:
                self.on_data_handoff(message)
            elif message.message_type == MessageType.ALERT_HALT:
                self.on_alert_halt(message)

    def on_milestone_report(self, message: SwarmMessage) -> None:
        payload = message.payload
        task_id = payload.get("task_id")
        progress = payload.get("progress_pct", 0.0)
        results = payload.get("results", {})

        # Find matching submission across missions
        for mission in self.missions.values():
            for stage in mission.stages:
                for sub in stage:
                    if sub.submission_id == task_id or sub.sub_goal.get("task_id") == task_id:
                        sub.progress_pct = progress
                        if mission.status == "HALTED":
                            return
                        if "error" in results:
                            sub.status = "FAILED"
                            sub.error = results.get("error")
                            sub.result = results
                        elif progress >= 1.0:
                            sub.status = "COMPLETED"
                            sub.result = results
                        elif "error" in results:
                            sub.status = "FAILED"
                            sub.error = results.get("error")
                            sub.result = results
                        else:
                            sub.status = "RUNNING"
                        return

    def on_data_handoff(self, message: SwarmMessage) -> None:
        payload = message.payload
        key = payload.get("data_key")
        data = payload.get("data")
        corr_id = message.correlation_id

        # Update matching mission shared context
        for mission in self.missions.values():
            if mission.mission_id == corr_id or corr_id in mission.mission_id:
                mission.shared_context[key] = data
                return
        # If no correlation match, store globally in active missions
        for mission in self.missions.values():
            if mission.status == "RUNNING":
                mission.shared_context[key] = data

    def on_alert_halt(self, message: SwarmMessage) -> None:
        payload = message.payload
        reason = payload.get("reason", "Unknown alert halt")
        logger.error(f"[Coordinator] ALERT_HALT received: {reason}")

        for mission in self.missions.values():
            if mission.status == "RUNNING":
                mission.status = "HALTED"
                mission.halt_reason = reason
                mission.completed_at = time.time()
                event = self._completion_events.get(mission.mission_id)
                if event:
                    event.set()

    def route_subgoal_to_worker(self, channel: str) -> str:
        """Route a sub-goal channel string to the appropriate specialist worker ID."""
        c = (channel or "").lower()
        if "desktop" in c or "windows" in c or "win32" in c:
            for aid, w in self.workers.items():
                if w.role == "DESKTOP_SPECIALIST":
                    return aid
        elif "mobile" in c or "android" in c:
            for aid, w in self.workers.items():
                if w.role == "MOBILE_SPECIALIST":
                    return aid
        elif "web" in c or "research" in c or "search" in c:
            for aid, w in self.workers.items():
                if w.role == "WEB_RESEARCH_SPECIALIST":
                    return aid

        # Default fallback
        for aid, w in self.workers.items():
            if w.role != "SECURITY_SENTINEL":
                return aid
        return "worker_desktop"

    def create_mission_from_plan(self, goal: str, plan: GoalPlan) -> MissionState:
        """Construct a multi-stage MissionState from a GoalPlan DAG."""
        mission_id = f"mission_{uuid.uuid4().hex[:8]}"
        stages: List[List[SubMission]] = []

        for stage in plan.stages:
            stage_submissions: List[SubMission] = []
            for sg in stage.sub_goals:
                channel = getattr(sg, "channel", None) or getattr(sg, "target", "")
                worker_id = self.route_subgoal_to_worker(channel)
                action_type = getattr(sg, "action_type", None) or getattr(sg, "metadata", {}).get("action_type", "execute")
                tool_name = getattr(sg, "tool_name", None) or getattr(sg, "metadata", {}).get("tool_name", f"aura_{action_type}")
                sub_id = getattr(sg, "id", None) or getattr(sg, "sub_goal_id", f"sg_{uuid.uuid4().hex[:6]}")
                desc = getattr(sg, "description", None) or getattr(sg, "objective", getattr(sg, "title", ""))
                inputs = getattr(sg, "inputs", None) or getattr(sg, "metadata", {}).get("inputs", {})
                sub_goal_dict = {
                    "task_id": sub_id,
                    "action_type": action_type,
                    "tool_name": tool_name,
                    "arguments": inputs,
                    "description": desc,
                }
                if hasattr(sg, "metadata") and isinstance(sg.metadata, dict):
                    for k, v in sg.metadata.items():
                        if k not in sub_goal_dict:
                            sub_goal_dict[k] = v

                sub = SubMission(
                    submission_id=f"sub_{uuid.uuid4().hex[:8]}",
                    target_worker=worker_id,
                    sub_goal=sub_goal_dict,
                )
                stage_submissions.append(sub)
            stages.append(stage_submissions)

        mission = MissionState(
            mission_id=mission_id,
            goal=goal,
            stages=stages,
            status="PENDING",
        )
        with self._lock:
            self.missions[mission_id] = mission
            self._completion_events[mission_id] = threading.Event()
        return mission

    def execute_mission(self, mission: MissionState, timeout_s: float = 30.0) -> MissionState:
        """
        Execute all stages of a mission synchronously.
        Sub-missions within a stage execute concurrently across workers.
        """
        if mission.status == "HALTED":
            return mission
        mission.status = "RUNNING"
        mission.started_at = time.time()

        for stage_idx, stage in enumerate(mission.stages):
            if mission.status == "HALTED":
                break

            # Dispatch all sub-missions in this stage
            threads: List[threading.Thread] = []
            for sub in stage:
                if mission.status == "HALTED":
                    break
                if sub.target_worker not in self.workers:
                    sub.status = "FAILED"
                    sub.error = f"Worker '{sub.target_worker}' is not registered"
                    continue
                sub.status = "RUNNING"
                # Enrich with shared context
                enriched_payload = dict(sub.sub_goal)
                enriched_payload["task_id"] = sub.submission_id
                enriched_payload["sub_goal_id"] = sub.sub_goal.get("task_id")
                enriched_payload["correlation_id"] = mission.mission_id
                enriched_payload["shared_context"] = dict(mission.shared_context)

                delegation = TaskDelegation(
                    source_agent=self.coordinator_id,
                    target_agent=sub.target_worker,
                    correlation_id=mission.mission_id,
                    payload=enriched_payload,
                )

                def dispatch(del_msg: TaskDelegation, target: str):
                    self.bus.publish(del_msg)

                t = threading.Thread(target=dispatch, args=(delegation, sub.target_worker), daemon=True)
                threads.append(t)
                t.start()

            for t in threads:
                t.join(timeout=5.0)

            # Wait for all sub-missions in stage to complete
            start_stage = time.time()
            while time.time() - start_stage < timeout_s:
                if mission.status == "HALTED":
                    break
                stage_done = all(s.status in {"COMPLETED", "FAILED"} for s in stage)
                if stage_done:
                    break
                time.sleep(0.05)

            if mission.status == "HALTED":
                break
            for sub in stage:
                if sub.status not in {"COMPLETED", "FAILED"}:
                    sub.status = "FAILED"
                    sub.error = "Timed out waiting for a worker completion report"
            # Check if any sub-mission failed
            failed = [s for s in stage if s.status == "FAILED"]
            if failed:
                mission.status = "FAILED"
                mission.completed_at = time.time()
                return mission

        if mission.status != "HALTED":
            mission.status = "COMPLETED"
        if any(sub.result and sub.result.get("execution_mode") == "SIMULATED"
               for stage in mission.stages for sub in stage):
            mission.shared_context["execution_mode"] = "SIMULATED"
        mission.completed_at = time.time()
        return mission

    def halt_mission(self, mission_id: str, reason: str) -> None:
        """Stop future dispatch for one mission and notify its assigned workers."""
        with self._lock:
            mission = self.missions.get(mission_id)
            if mission is None or mission.is_finished():
                return
            mission.status = "HALTED"
            mission.halt_reason = reason
            mission.completed_at = time.time()
            targets = {sub.target_worker for stage in mission.stages for sub in stage}
            event = self._completion_events.get(mission_id)
            if event:
                event.set()
        for target in targets:
            self.bus.publish(AlertHalt(
                source_agent=self.coordinator_id, target_agent=target,
                correlation_id=mission_id, payload={"reason": reason},
            ))

    def get_swarm_telemetry(self) -> Dict[str, Any]:
        """Telemetry on registered workers and mission progress."""
        with self._lock:
            workers_info = {
                aid: {
                    "role": w.role,
                    "status": w.status,
                }
                for aid, w in self.workers.items()
            }
            missions_info = {
                mid: {
                    "goal": m.goal,
                    "status": m.status,
                    "stages_count": len(m.stages),
                    "context_keys": list(m.shared_context.keys()),
                }
                for mid, m in self.missions.items()
            }
            return {
                "coordinator_id": self.coordinator_id,
                "workers_count": len(self.workers),
                "workers": workers_info,
                "missions_count": len(self.missions),
                "missions": missions_info,
            }

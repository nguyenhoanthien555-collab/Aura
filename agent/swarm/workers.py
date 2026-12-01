"""
AURA Specialist Swarm Workers
Phase 13: Hierarchical Multi-Agent Swarm Collaboration & Autonomous Delegation

Implements role-specialized autonomous worker agents:
- DesktopSpecialistAgent (Hard-locked in Passive Standby on Windows host)
- MobileSpecialistAgent (Android Companion / ADB operations)
- WebResearchSpecialistAgent (Headless DOM, web retrieval, data extraction)
- AutonomousSentinelAgent (Independent security auditor & loop circuit breaker)
"""

from __future__ import annotations

import time
import logging
from abc import ABC, abstractmethod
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
from agent.security.governor import AuraSecurityGovernor, AuraRole, EvaluationResult
from agent.security.audit_logger import TamperProofAuditLogger

logger = logging.getLogger("AuraSwarmWorkers")


class PassiveStandbyViolationError(Exception):
    """Raised when host desktop synthesis is attempted while in passive standby mode."""
    pass


class SpecialistWorker(ABC):
    """Base class for an autonomous specialist worker in the AURA Swarm."""

    def __init__(
        self,
        agent_id: str,
        role: str,
        bus: InterAgentCommunicationBus,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
    ):
        self.agent_id = agent_id
        self.role = role
        self.bus = bus
        self.governor = governor
        self.audit_logger = audit_logger
        self.status: str = "IDLE"  # IDLE, BUSY, HALTED, ERROR
        self.active_task: Optional[TaskDelegation] = None
        self._subscribe_to_bus()

    def _subscribe_to_bus(self) -> None:
        self.bus.subscribe(self.agent_id, self.handle_message)

    def handle_message(self, message: SwarmMessage) -> None:
        """Route inbound messages."""
        if message.message_type == MessageType.TASK_DELEGATION:
            self.on_task_delegation(message)
        elif message.message_type == MessageType.ALERT_HALT:
            self.on_alert_halt(message)
        elif message.message_type == MessageType.DATA_HANDOFF:
            self.on_data_handoff(message)

    def on_task_delegation(self, message: SwarmMessage) -> None:
        if self.status == "HALTED":
            logger.warning(f"[{self.agent_id}] Refusing task while HALTED.")
            return

        self.status = "BUSY"
        self.active_task = message
        task_id = message.payload.get("task_id", message.message_id)

        try:
            result = self.execute_sub_goal(message.payload)
            self.emit_milestone(
                task_id=task_id,
                milestone_name="execution_complete",
                progress_pct=1.0,
                results=result,
                correlation_id=message.correlation_id,
            )
            self.status = "IDLE"
        except Exception as e:
            self.status = "ERROR"
            self.emit_milestone(
                task_id=task_id,
                milestone_name="execution_failed",
                progress_pct=0.0,
                results={"error": str(e), "exception_type": type(e).__name__},
                correlation_id=message.correlation_id,
            )

    def on_alert_halt(self, message: SwarmMessage) -> None:
        logger.warning(f"[{self.agent_id}] Received ALERT_HALT: {message.payload}")
        self.status = "HALTED"

    def on_data_handoff(self, message: SwarmMessage) -> None:
        """Hook for receiving shared data from peers."""
        pass

    @abstractmethod
    def execute_sub_goal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the assigned sub-goal."""
        pass

    def emit_milestone(
        self,
        task_id: str,
        milestone_name: str,
        progress_pct: float,
        results: Dict[str, Any],
        correlation_id: Optional[str] = None,
    ) -> None:
        report = MilestoneReport(
            source_agent=self.agent_id,
            target_agent="coordinator",
            correlation_id=correlation_id or "",
            payload={
                "task_id": task_id,
                "milestone": milestone_name,
                "progress_pct": progress_pct,
                "results": results,
            },
        )
        self.bus.publish(report)

    def emit_data_handoff(
        self,
        target_agent: str,
        data_key: str,
        payload: Any,
        correlation_id: Optional[str] = None,
    ) -> None:
        handoff = DataHandoff(
            source_agent=self.agent_id,
            target_agent=target_agent,
            correlation_id=correlation_id or "",
            payload={
                "data_key": data_key,
                "data": payload,
            },
        )
        self.bus.publish(handoff)


class DesktopSpecialistAgent(SpecialistWorker):
    """
    Specialist agent for Windows Desktop operations.
    Enforces STRICT PASSIVE STANDBY per user directive:
    'đừng đụng vào máy tính khi chưa được cho phép'.
    """

    def __init__(
        self,
        agent_id: str = "worker_desktop",
        bus: Optional[InterAgentCommunicationBus] = None,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
        passive_mode: bool = True,
    ):
        super().__init__(
            agent_id=agent_id,
            role="DESKTOP_SPECIALIST",
            bus=bus or InterAgentCommunicationBus(),
            governor=governor,
            audit_logger=audit_logger,
        )
        self.passive_mode = passive_mode

    def set_passive_mode(self, enabled: bool) -> None:
        self.passive_mode = enabled

    def execute_sub_goal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        action_type = payload.get("action_type", "inspect")
        tool_name = payload.get("tool_name", "desktop_inspect")
        arguments = payload.get("arguments", {})
        session_token = payload.get("session_token", "")

        # Guard against synthetic input when passive mode is active
        synthetic_actions = {"click", "drag", "type", "hotkey", "mouse_move", "aura_mouse_click", "aura_keyboard_type"}
        if action_type in synthetic_actions or tool_name in synthetic_actions:
            if self.passive_mode and not session_token.startswith("AUTH_USER_OVERRIDE_"):
                # Raise or log violation per user directive
                if self.audit_logger:
                    self.audit_logger.log_event(
                        session_id="swarm_desktop",
                        actor_id=self.agent_id,
                        actor_role=AuraRole.OPERATOR.value,
                        tool_name=tool_name,
                        arguments=arguments,
                        target_device="desktop",
                        verdict="BLOCKED_PASSIVE_STANDBY",
                        execution_status="REJECTED",
                    )
                raise PassiveStandbyViolationError(
                    f"Action '{tool_name}' blocked: Windows host desktop is in STRICT PASSIVE STANDBY per user directive."
                )

        # Check RBAC Governor if present
        if self.governor:
            eval_res = self.governor.evaluate_action(
                session_id="swarm_eval",
                actor_id=self.agent_id,
                role=AuraRole.OPERATOR,
                tool_name=tool_name,
                arguments=arguments,
                target_device="desktop",
            )
            if eval_res.verdict == "BLOCK":
                raise PermissionError(f"Desktop action blocked by RBAC Governor: {eval_res.reason}")

        # Simulated or read-only execution
        return {
            "status": "SUCCESS",
            "executed_by": self.agent_id,
            "action_type": action_type,
            "passive_mode": self.passive_mode,
            "details": f"Desktop task '{tool_name}' completed safely.",
            "execution_mode": "SIMULATED",
            "physical_action_executed": False,
        }


class MobileSpecialistAgent(SpecialistWorker):
    """
    Specialist agent for Android Mobile Companion operations.
    Controls Android AVD / Physical Companion via ADB & Accessibility.
    """

    def __init__(
        self,
        agent_id: str = "worker_mobile",
        bus: Optional[InterAgentCommunicationBus] = None,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
        device_serial: str = "emulator-5554",
    ):
        super().__init__(
            agent_id=agent_id,
            role="MOBILE_SPECIALIST",
            bus=bus or InterAgentCommunicationBus(),
            governor=governor,
            audit_logger=audit_logger,
        )
        self.device_serial = device_serial

    def execute_sub_goal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        action_type = payload.get("action_type", "tap")
        tool_name = payload.get("tool_name", "aura_mobile_gesture")
        arguments = payload.get("arguments", {})

        if self.governor:
            eval_res = self.governor.evaluate_action(
                session_id="swarm_eval",
                actor_id=self.agent_id,
                role=AuraRole.OPERATOR,
                tool_name=tool_name,
                arguments=arguments,
                target_device="mobile",
            )
            if eval_res.verdict == "BLOCK":
                raise PermissionError(f"Mobile action blocked by RBAC Governor: {eval_res.reason}")

        return {
            "status": "SUCCESS",
            "executed_by": self.agent_id,
            "target_device": self.device_serial,
            "action_type": action_type,
            "details": f"Simulated mobile action '{action_type}' for {self.device_serial}.",
            "execution_mode": "SIMULATED",
            "physical_action_executed": False,
        }


class WebResearchSpecialistAgent(SpecialistWorker):
    """
    Specialist agent for Web scraping, headless DOM extraction, and API retrieval.
    Operates safely in sandbox without desktop GUI interference.
    """

    def __init__(
        self,
        agent_id: str = "worker_web",
        bus: Optional[InterAgentCommunicationBus] = None,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
    ):
        super().__init__(
            agent_id=agent_id,
            role="WEB_RESEARCH_SPECIALIST",
            bus=bus or InterAgentCommunicationBus(),
            governor=governor,
            audit_logger=audit_logger,
        )

    def execute_sub_goal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        query = payload.get("query", "")
        url = payload.get("url", "")
        mode = payload.get("mode", "extract")

        # Emulated web extraction result
        extracted_data = {
            "query": query,
            "url": url or "https://internal.research.aura",
            "content": f"Structured web telemetry for '{query}' extracted successfully.",
            "timestamp": time.time(),
        }

        # Automatically share data back if correlation_id present
        corr_id = payload.get("correlation_id")
        self.emit_data_handoff(
            target_agent="coordinator",
            data_key=f"web_extract_{query[:10]}",
            payload=extracted_data,
            correlation_id=corr_id,
        )

        return {
            "status": "SUCCESS",
            "executed_by": self.agent_id,
            "extracted_items_count": 1,
            "data": extracted_data,
        }


class AutonomousSentinelAgent(SpecialistWorker):
    """
    Autonomous Security & Audit Sentinel.
    Monitors IACB in real-time, inspects message flow, verifies RBAC,
    detects circular delegation loops, blocks exfiltration, and logs to HMAC ledger.
    """

    def __init__(
        self,
        agent_id: str = "sentinel_security",
        bus: Optional[InterAgentCommunicationBus] = None,
        governor: Optional[AuraSecurityGovernor] = None,
        audit_logger: Optional[TamperProofAuditLogger] = None,
    ):
        super().__init__(
            agent_id=agent_id,
            role="SECURITY_SENTINEL",
            bus=bus or InterAgentCommunicationBus(),
            governor=governor,
            audit_logger=audit_logger,
        )
        self.anomalies_detected: List[Dict[str, Any]] = []
        self._delegation_graph: Dict[str, List[str]] = {}  # task_id -> [worker_ids]

    def _subscribe_to_bus(self) -> None:
        # Sentinel subscribes to ALL inbound messages via wildcard broadcast
        self.bus.subscribe(self.agent_id, self.handle_message)
        self.bus.subscribe("*", self.inspect_traffic)

    def inspect_traffic(self, message: SwarmMessage) -> None:
        """Real-time inspection of all messages traversing the bus."""
        # Never re-inspect self-emitted messages or AlertHalt messages to prevent recursion loops
        if message.source_agent == self.agent_id or message.message_type == MessageType.ALERT_HALT:
            return

        # 1. Log to cryptographic HMAC audit logger
        if self.audit_logger:
            self.audit_logger.log_event(
                session_id=message.correlation_id,
                actor_id=message.source_agent,
                actor_role=AuraRole.OPERATOR.value,
                tool_name=f"iacb_{message.message_type.lower()}",
                arguments=message.payload,
                target_device="swarm_bus",
                verdict="OBSERVED_BY_SENTINEL",
                execution_status="LOGGED",
            )

        # 2. Check for circular delegation loops
        if message.message_type == MessageType.TASK_DELEGATION:
            corr_id = message.correlation_id
            chain = self._delegation_graph.setdefault(corr_id, [])
            if message.target_agent in chain:
                # Cycle detected!
                anomaly = {
                    "type": "CIRCULAR_DELEGATION_LOOP",
                    "correlation_id": corr_id,
                    "target_agent": message.target_agent,
                    "chain": list(chain),
                    "timestamp": time.time(),
                }
                self.anomalies_detected.append(anomaly)
                self.emit_alert_halt(
                    reason=f"Circular delegation loop detected on agent '{message.target_agent}'",
                    severity="CRITICAL",
                    correlation_id=corr_id,
                )
            chain.append(message.target_agent)

        # 3. Check for dangerous destructive payloads
        payload_str = str(message.payload).lower()
        forbidden_patterns = ["rm -rf", "format c:", "drop database", "shutdown /s", "drop table"]
        for pattern in forbidden_patterns:
            if pattern in payload_str:
                anomaly = {
                    "type": "DANGEROUS_PAYLOAD_DETECTED",
                    "pattern": pattern,
                    "source_agent": message.source_agent,
                    "timestamp": time.time(),
                }
                self.anomalies_detected.append(anomaly)
                self.emit_alert_halt(
                    reason=f"Destructive pattern '{pattern}' detected in message payload from '{message.source_agent}'",
                    severity="CRITICAL",
                    correlation_id=message.correlation_id,
                )
                break

    def emit_alert_halt(self, reason: str, severity: str, correlation_id: Optional[str] = None) -> None:
        alert = AlertHalt(
            source_agent=self.agent_id,
            target_agent="*",
            correlation_id=correlation_id or "",
            payload={
                "reason": reason,
                "severity": severity,
                "sentinel": self.agent_id,
                "timestamp": time.time(),
            },
        )
        self.bus.publish(alert)

    def execute_sub_goal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Sentinel audit query sub-goal."""
        return {
            "status": "SUCCESS",
            "anomalies_count": len(self.anomalies_detected),
            "anomalies": list(self.anomalies_detected),
        }

"""
AURA Persistent Workflow Journal & Resumption State Machine (Phase 9).

Provides atomic disk serialization and crash-proof recovery for long-horizon
cross-device workflows spanning Windows Desktop and Android Companion:
1. WorkflowSnapshot: Complete dataclass representing serialized execution progress.
2. WorkflowJournal: Thread-safe atomic disk persistence (.tmp -> os.replace) in data/checkpoints/workflows/.
3. WorkflowLifecycleManager: Supports pause, hibernate, and clean resume with WorkingMemoryBuffer re-hydration.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logger import logger

DEFAULT_JOURNAL_DIR = os.path.join("data", "checkpoints", "workflows")


@dataclass
class WorkflowSnapshot:
    """
    Serializable execution state of a multi-stage, cross-device workflow.
    """
    workflow_id: str
    name: str
    goal: str
    status: str  # "IDLE", "RUNNING", "HEALING", "PAUSED", "HIBERNATED", "COMPLETED", "FAILED"
    current_step_index: int
    completed_steps: List[int] = field(default_factory=list)
    total_steps: int = 0
    target: str = "desktop"
    working_memory_payloads: Dict[str, Any] = field(default_factory=dict)
    working_memory_variables: Dict[str, str] = field(default_factory=dict)
    recovery_events: List[Dict[str, Any]] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "name": self.name,
            "goal": self.goal,
            "status": self.status,
            "current_step_index": self.current_step_index,
            "completed_steps": list(self.completed_steps),
            "total_steps": self.total_steps,
            "target": self.target,
            "working_memory_payloads": self.working_memory_payloads,
            "working_memory_variables": self.working_memory_variables,
            "recovery_events": self.recovery_events,
            "timestamp": self.timestamp,
            "error_message": self.error_message,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WorkflowSnapshot:
        return cls(
            workflow_id=data["workflow_id"],
            name=data.get("name", "Unnamed Workflow"),
            goal=data.get("goal", ""),
            status=data.get("status", "IDLE"),
            current_step_index=data.get("current_step_index", 0),
            completed_steps=data.get("completed_steps", []),
            total_steps=data.get("total_steps", 0),
            target=data.get("target", "desktop"),
            working_memory_payloads=data.get("working_memory_payloads", {}),
            working_memory_variables=data.get("working_memory_variables", {}),
            recovery_events=data.get("recovery_events", []),
            timestamp=data.get("timestamp", time.time()),
            error_message=data.get("error_message"),
            metadata=data.get("metadata", {}),
        )


class WorkflowJournal:
    """
    Thread-safe, crash-proof disk journal for storing and loading WorkflowSnapshots.
    Uses atomic temporary file writes followed by atomic replace (os.replace).
    """

    def __init__(self, journal_dir: str = DEFAULT_JOURNAL_DIR):
        self.journal_dir = journal_dir
        self._lock = threading.RLock()
        self._ensure_dir()

    def _ensure_dir(self) -> None:
        with self._lock:
            if not os.path.exists(self.journal_dir):
                os.makedirs(self.journal_dir, exist_ok=True)

    def _get_path(self, workflow_id: str) -> str:
        safe_id = "".join(c for c in workflow_id if c.isalnum() or c in ("-", "_"))
        return os.path.join(self.journal_dir, f"wf_{safe_id}.json")

    def save_snapshot(self, snapshot: WorkflowSnapshot) -> str:
        """
        Atomically write WorkflowSnapshot to disk via .tmp file.
        """
        with self._lock:
            self._ensure_dir()
            target_path = self._get_path(snapshot.workflow_id)
            tmp_path = target_path + f".tmp_{time.time_ns()}"

            data = snapshot.to_dict()
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())

                os.replace(tmp_path, target_path)
                logger.debug(
                    "WorkflowJournal: Saved snapshot for '%s' (step %d/%d, status=%s)",
                    snapshot.workflow_id,
                    snapshot.current_step_index,
                    snapshot.total_steps,
                    snapshot.status,
                )
                return target_path
            except Exception as e:
                logger.error("WorkflowJournal: Error writing snapshot '%s': %s", snapshot.workflow_id, e)
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                raise

    def load_snapshot(self, workflow_id: str) -> Optional[WorkflowSnapshot]:
        """
        Load WorkflowSnapshot from disk by workflow ID.
        """
        with self._lock:
            target_path = self._get_path(workflow_id)
            if not os.path.exists(target_path):
                return None

            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return WorkflowSnapshot.from_dict(data)
            except Exception as e:
                logger.error("WorkflowJournal: Failed reading snapshot '%s': %s", target_path, e)
                return None

    def delete_snapshot(self, workflow_id: str) -> bool:
        """Delete workflow snapshot once workflow concludes or is cleaned up."""
        with self._lock:
            target_path = self._get_path(workflow_id)
            if os.path.exists(target_path):
                try:
                    os.remove(target_path)
                    logger.debug("WorkflowJournal: Deleted snapshot '%s'", target_path)
                    return True
                except Exception as e:
                    logger.error("WorkflowJournal: Error deleting snapshot: %s", e)
            return False

    def list_snapshots(self, *, strict: bool = False) -> List[WorkflowSnapshot]:
        """List all active snapshots ordered by latest timestamp."""
        with self._lock:
            snapshots = []
            if not os.path.exists(self.journal_dir):
                return snapshots

            for fname in os.listdir(self.journal_dir):
                if fname.startswith("wf_") and fname.endswith(".json"):
                    fpath = os.path.join(self.journal_dir, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            snapshots.append(WorkflowSnapshot.from_dict(data))
                    except Exception:
                        if strict:
                            raise ValueError("Workflow journal contains an unreadable snapshot") from None
                        continue

            return sorted(snapshots, key=lambda s: s.timestamp, reverse=True)


class WorkflowLifecycleManager:
    """
    Manages pausing, hibernating, and safely resuming workflows with WorkingMemoryBuffer re-hydration.
    """

    def __init__(self, journal: Optional[WorkflowJournal] = None):
        self.journal = journal or WorkflowJournal()

    def pause_workflow(
        self,
        snapshot: WorkflowSnapshot,
        overlay: Optional[Any] = None,
    ) -> WorkflowSnapshot:
        """
        Pause an in-progress workflow, save snapshot, and transition HUD.
        """
        snapshot.status = "PAUSED"
        snapshot.timestamp = time.time()
        self.journal.save_snapshot(snapshot)

        if overlay is not None:
            try:
                if hasattr(overlay, "set_color_mode"):
                    overlay.set_color_mode("amber")
                elif hasattr(overlay, "set_palette_amber"):
                    overlay.set_palette_amber()
                if hasattr(overlay, "set_dimmed"):
                    overlay.set_dimmed(False)
            except Exception:
                pass

        logger.info(
            "WorkflowLifecycleManager: Workflow '%s' PAUSED at step %d",
            snapshot.workflow_id,
            snapshot.current_step_index,
        )
        return snapshot

    def hibernate_workflow(
        self,
        snapshot: WorkflowSnapshot,
        overlay: Optional[Any] = None,
    ) -> WorkflowSnapshot:
        """
        Hibernate workflow before host shutdown or overnight sleep.
        """
        snapshot.status = "HIBERNATED"
        snapshot.timestamp = time.time()
        self.journal.save_snapshot(snapshot)

        if overlay is not None:
            try:
                overlay.stop()
            except Exception:
                pass

        logger.info(
            "WorkflowLifecycleManager: Workflow '%s' HIBERNATED cleanly.",
            snapshot.workflow_id,
        )
        return snapshot

    def resume_workflow(
        self,
        workflow_id: str,
        working_memory: Optional[Any] = None,
        overlay: Optional[Any] = None,
    ) -> Tuple[Optional[WorkflowSnapshot], int]:
        """
        Resume an interrupted/paused workflow from disk:
        1. Loads snapshot from journal.
        2. Re-hydrates WorkingMemoryBuffer structured payloads and variables.
        3. Restores Screen Edge HUD state (Cyber Purple or Dimmed mode).
        4. Returns (snapshot, start_step_index) pointing to the next uncompleted step.
        """
        snapshot = self.journal.load_snapshot(workflow_id)
        if not snapshot:
            logger.error("WorkflowLifecycleManager: Cannot resume missing workflow '%s'", workflow_id)
            return None, 0

        logger.info(
            "WorkflowLifecycleManager: Resuming workflow '%s' (step %d/%d, previous status=%s)...",
            snapshot.workflow_id,
            snapshot.current_step_index,
            snapshot.total_steps,
            snapshot.status,
        )

        # 1. Re-hydrate WorkingMemoryBuffer
        if working_memory is not None:
            # Re-hydrate variables
            for k, v in snapshot.working_memory_variables.items():
                working_memory.set_variable(k, v)

            # Re-hydrate structured payloads
            for key, pdata in snapshot.working_memory_payloads.items():
                data = pdata.get("data", pdata) if isinstance(pdata, dict) else pdata
                src_app = pdata.get("source_app", "") if isinstance(pdata, dict) else ""
                src_target = pdata.get("source_target", "desktop") if isinstance(pdata, dict) else "desktop"
                working_memory.set_payload(
                    key=key,
                    data=data,
                    source_app=src_app,
                    source_target=src_target,
                    source_step=snapshot.current_step_index,
                )
            logger.info("WorkflowLifecycleManager: Re-hydrated WorkingMemoryBuffer payloads & variables.")

        # 2. Synchronize Screen Edge HUD
        if overlay is not None:
            try:
                if snapshot.target == "mobile":
                    if hasattr(overlay, "set_dimmed"):
                        overlay.set_dimmed(True)
                else:
                    if hasattr(overlay, "set_color_mode"):
                        overlay.set_color_mode("purple")
                    elif hasattr(overlay, "set_palette_purple"):
                        overlay.set_palette_purple()
                    if hasattr(overlay, "set_dimmed"):
                        overlay.set_dimmed(False)
            except Exception as e:
                logger.debug("WorkflowLifecycleManager: HUD sync warning: %s", e)

        # 3. Determine resume step pointer
        resume_step = snapshot.current_step_index
        # If the step was already recorded in completed_steps, advance to next
        if resume_step in snapshot.completed_steps:
            resume_step += 1

        snapshot.status = "RUNNING"
        self.journal.save_snapshot(snapshot)

        return snapshot, resume_step

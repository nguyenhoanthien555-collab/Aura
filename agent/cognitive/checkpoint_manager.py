"""
State Checkpointing & Environmental Resiliency for Long-Running Overnight Workflows.

Provides atomic, crash-proof state serialization and environmental supervision
(screen wake, sleep handling, ADB reconnect) across Windows Desktop and Android Companion.

Phase 7: Autonomous Self-Evaluation, Policy Distillation & Long-Running Overnight Workflows.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from core.logger import logger


@dataclass
class CheckpointState:
    """Serialized execution state for crash recovery and overnight resume."""

    run_id: str
    goal: str
    target: str
    step_index: int
    working_memory_vars: dict[str, Any]
    trajectory_id: str
    timestamp: float = field(default_factory=time.time)
    task_queue_index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "goal": self.goal,
            "target": self.target,
            "step_index": self.step_index,
            "working_memory_vars": dict(self.working_memory_vars),
            "trajectory_id": self.trajectory_id,
            "timestamp": self.timestamp,
            "task_queue_index": self.task_queue_index,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CheckpointState:
        return cls(
            run_id=data["run_id"],
            goal=data["goal"],
            target=data.get("target", "mobile"),
            step_index=data.get("step_index", 0),
            working_memory_vars=data.get("working_memory_vars", {}),
            trajectory_id=data.get("trajectory_id", ""),
            timestamp=data.get("timestamp", time.time()),
            task_queue_index=data.get("task_queue_index", 0),
            metadata=data.get("metadata", {}),
        )


class CheckpointManager:
    """
    Manages atomic serialization and restoration of cognitive loop state.
    """

    def __init__(self, checkpoint_dir: str = "data/checkpoints"):
        self.checkpoint_dir = checkpoint_dir
        self._lock = threading.RLock()
        self._ensure_dir()

    def _ensure_dir(self) -> None:
        if not os.path.exists(self.checkpoint_dir):
            os.makedirs(self.checkpoint_dir, exist_ok=True)

    def _get_path(self, run_id: str) -> str:
        safe_id = "".join(c for c in run_id if c.isalnum() or c in ("-", "_"))
        return os.path.join(self.checkpoint_dir, f"checkpoint_{safe_id}.json")

    def save_checkpoint(self, state: CheckpointState) -> str:
        """
        Atomically write state to disk using a temporary file and rename.
        Prevents corrupt files if power or process terminates mid-write.
        """
        with self._lock:
            target_path = self._get_path(state.run_id)
            temp_path = target_path + ".tmp"
            try:
                with open(temp_path, "w", encoding="utf-8") as f:
                    json.dump(state.to_dict(), f, indent=2, ensure_ascii=False)
                os.replace(temp_path, target_path)
                logger.debug("CheckpointManager: saved checkpoint for run %s (step %d)", state.run_id, state.step_index)
                return target_path
            except Exception as e:
                logger.error("CheckpointManager: failed to save checkpoint: %s", e)
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass
                raise

    def load_checkpoint(self, run_id: str) -> Optional[CheckpointState]:
        """Load checkpoint state by run_id if present."""
        with self._lock:
            target_path = self._get_path(run_id)
            if not os.path.exists(target_path):
                return None
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return CheckpointState.from_dict(data)
            except Exception as e:
                logger.error("CheckpointManager: error reading checkpoint %s: %s", target_path, e)
                return None

    def delete_checkpoint(self, run_id: str) -> bool:
        """Delete checkpoint once run completes successfully."""
        with self._lock:
            target_path = self._get_path(run_id)
            if os.path.exists(target_path):
                try:
                    os.remove(target_path)
                    logger.debug("CheckpointManager: deleted checkpoint %s", target_path)
                    return True
                except Exception as e:
                    logger.error("CheckpointManager: error deleting checkpoint: %s", e)
            return False

    def list_active_checkpoints(self) -> list[CheckpointState]:
        """List all uncompleted checkpoints pending resumption."""
        with self._lock:
            results = []
            if not os.path.exists(self.checkpoint_dir):
                return results
            for fname in os.listdir(self.checkpoint_dir):
                if fname.startswith("checkpoint_") and fname.endswith(".json"):
                    fpath = os.path.join(self.checkpoint_dir, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            results.append(CheckpointState.from_dict(data))
                    except Exception:
                        continue
            return sorted(results, key=lambda c: c.timestamp, reverse=True)


class EnvironmentManager:
    """
    Supervises display, sleep, and network/ADB state across overnight runs.
    """

    def __init__(self, adb_device: str = "127.0.0.1:5555"):
        self.adb_device = adb_device

    def check_desktop_environment(self) -> dict[str, Any]:
        """Check if Windows desktop session is active and interactive."""
        if os.name != "nt":
            return {"is_ready": True, "status": "non_windows"}

        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        is_locked = (hwnd == 0)

        return {
            "is_ready": not is_locked,
            "status": "locked" if is_locked else "active",
            "foreground_hwnd": hwnd,
        }

    def check_mobile_environment(self) -> dict[str, Any]:
        """Check ADB connectivity and screen power status for Android target."""
        try:
            # 1. Check connection
            cmd = ["adb", "devices"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
            connected = any(self.adb_device in l and "device" in l for l in lines)

            if not connected:
                return {
                    "is_ready": False,
                    "adb_connected": False,
                    "is_screen_on": False,
                    "status": "disconnected",
                }

            # 2. Check screen wake state
            pcmd = ["adb", "-s", self.adb_device, "shell", "dumpsys", "power"]
            pres = subprocess.run(pcmd, capture_output=True, text=True, timeout=5)
            screen_on = ("mHoldingDisplaySuspendBlocker=true" in pres.stdout) or (
                "Display Power: state=ON" in pres.stdout
            )

            return {
                "is_ready": connected and screen_on,
                "adb_connected": connected,
                "is_screen_on": screen_on,
                "status": "ready" if (connected and screen_on) else "sleeping",
            }
        except Exception as e:
            return {
                "is_ready": False,
                "adb_connected": False,
                "is_screen_on": False,
                "status": f"error: {e}",
            }

    def wake_mobile(self) -> bool:
        """Wake up Android screen and unlock keyguard."""
        try:
            # Send KEYCODE_WAKEUP (224)
            subprocess.run(["adb", "-s", self.adb_device, "shell", "input", "keyevent", "224"], timeout=5)
            time.sleep(0.5)
            # Send KEYCODE_MENU (82) to dismiss lockscreen if present
            subprocess.run(["adb", "-s", self.adb_device, "shell", "input", "keyevent", "82"], timeout=5)
            time.sleep(0.5)
            logger.info("EnvironmentManager: dispatched wake & unlock keyevents to %s", self.adb_device)
            return True
        except Exception as e:
            logger.error("EnvironmentManager: failed to wake mobile device: %s", e)
            return False

    def reconnect_mobile(self) -> bool:
        """Attempt to reconnect dropped ADB loopback connection."""
        try:
            res = subprocess.run(["adb", "connect", self.adb_device], capture_output=True, text=True, timeout=5)
            logger.info("EnvironmentManager: adb connect result: %s", res.stdout.strip())
            return "connected" in res.stdout.lower() or "already connected" in res.stdout.lower()
        except Exception as e:
            logger.error("EnvironmentManager: error reconnecting ADB: %s", e)
            return False

    def ensure_environment_ready(
        self,
        target: str = "mobile",
        max_retries: int = 3,
        retry_delay: float = 1.5,
    ) -> bool:
        """
        Guarantees that the target environment is awake, interactive, and connected.
        Automatically applies wake and reconnect routines with backoff retries.
        """
        for attempt in range(max_retries):
            if target == "desktop":
                d_stat = self.check_desktop_environment()
                if d_stat["is_ready"]:
                    return True
                logger.warning("EnvironmentManager: desktop locked/inactive (attempt %d/%d). Waiting...", attempt + 1, max_retries)
            elif target == "mobile":
                m_stat = self.check_mobile_environment()
                if m_stat["is_ready"]:
                    return True
                if not m_stat["adb_connected"]:
                    logger.warning("EnvironmentManager: ADB disconnected. Reconnecting...")
                    self.reconnect_mobile()
                if not m_stat["is_screen_on"]:
                    logger.warning("EnvironmentManager: Android display sleeping. Waking...")
                    self.wake_mobile()
            else:
                return True

            time.sleep(retry_delay * (attempt + 1))

        # Final check
        if target == "mobile":
            return self.check_mobile_environment()["is_ready"]
        elif target == "desktop":
            return self.check_desktop_environment()["is_ready"]
        return True

"""
AURA Autonomous Self-Healing & Dynamic Repair Loops
Phase 14: The Synaptic Nexus

Generates and applies dynamic runtime patches when application layouts break,
accessibility trees change, or elements drift beyond standard tolerances.
"""

from __future__ import annotations

import os
import json
import time
import uuid
import logging
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AuraAutonomousSelfHealer")


@dataclass
class DynamicActionPatch:
    patch_id: str = field(default_factory=lambda: f"patch_{uuid.uuid4().hex[:8]}")
    app_id: str = "unknown"
    broken_locator: str = ""
    repaired_locator: str = ""
    patch_strategy: str = "CONTOUR_INTERPOLATION"  # OCR_FALLBACK, CONTOUR_INTERPOLATION, ANCESTOR_DESCENT
    confidence: float = 0.90
    ttl_seconds: float = 86400.0  # 24 hours
    applied_count: int = 0
    created_at: float = field(default_factory=time.time)

    def is_expired(self) -> bool:
        return (time.time() - self.created_at) > self.ttl_seconds

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> DynamicActionPatch:
        return cls(**data)


class AutonomousSelfHealer:
    """
    Synthesizes and caches dynamic runtime repairs for broken action targets,
    allowing long-horizon execution to self-heal without human intervention.
    """

    DEFAULT_PATCH_STORE = Path("data/reflection/dynamic_patches.json")

    def __init__(self, store_path: Optional[Path] = None):
        self.store_path = store_path or self.DEFAULT_PATCH_STORE
        self.patches: Dict[str, DynamicActionPatch] = {}  # key: f"{app_id}::{broken_locator}"
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data:
                patch = DynamicActionPatch.from_dict(item)
                if not patch.is_expired():
                    key = f"{patch.app_id}::{patch.broken_locator}"
                    self.patches[key] = patch
        except Exception as e:
            logger.warning(f"Failed to load dynamic patches: {e}")

    def persist(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.store_path.with_suffix(".tmp")
            out_data = [p.to_dict() for p in self.patches.values() if not p.is_expired()]
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(out_data, f, indent=2)
            os.replace(tmp_path, self.store_path)
        except Exception as e:
            logger.error(f"Failed to persist dynamic patches: {e}")

    def synthesize_patch(
        self,
        app_id: str,
        broken_locator: str,
        surrogate_element: Optional[Dict[str, Any]] = None,
        strategy: str = "CONTOUR_INTERPOLATION",
        confidence: float = 0.92,
    ) -> DynamicActionPatch:
        """Create and register a dynamic repair patch."""
        # Derive repaired locator
        if surrogate_element and "center_coord" in surrogate_element:
            coords = surrogate_element["center_coord"]
            repaired = f"coords:{coords[0]},{coords[1]}"
        elif surrogate_element and "resource_id" in surrogate_element:
            repaired = f"id:{surrogate_element['resource_id']}"
        elif surrogate_element and "text" in surrogate_element:
            repaired = f"text:{surrogate_element['text']}"
        else:
            repaired = f"fallback:{broken_locator}"

        patch = DynamicActionPatch(
            app_id=app_id,
            broken_locator=broken_locator,
            repaired_locator=repaired,
            patch_strategy=strategy,
            confidence=confidence,
        )
        key = f"{app_id}::{broken_locator}"
        self.patches[key] = patch
        self.persist()
        logger.info(f"Synthesized dynamic repair patch '{patch.patch_id}' for '{key}' -> '{repaired}'")
        return patch

    def apply_patch(self, app_id: str, locator: str) -> Optional[str]:
        """Check if an active dynamic patch exists for the given locator."""
        key = f"{app_id}::{locator}"
        patch = self.patches.get(key)
        if patch:
            if patch.is_expired():
                del self.patches[key]
                self.persist()
                return None
            patch.applied_count += 1
            return patch.repaired_locator
        return None

    def get_active_patches(self) -> List[DynamicActionPatch]:
        return [p for p in self.patches.values() if not p.is_expired()]

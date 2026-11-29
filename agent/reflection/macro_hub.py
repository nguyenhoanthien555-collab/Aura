"""
AURA Decentralized Macro Hub & Template Marketplace
Phase 16: Project "Omni-Mesh"

Provides a cryptographically signed, versioned repository of reusable workflow macros
shared across distributed AURA Swarm Specialist nodes. Supports semantic search,
author verification, SemVer versioning, and package export/import.
"""

from __future__ import annotations

import os
import hmac
import json
import time
import hashlib
import logging
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from agent.reflection.macro_recorder import WorkflowMacro, WorkflowMacroStep
from agent.swarm.sync_relay import DEFAULT_HMAC_SECRET

logger = logging.getLogger("AuraMacroHub")


@dataclass
class MacroPackageManifest:
    package_id: str
    macro_id: str
    title: str
    description: str
    version: str = "1.0.0"
    author_id: str = "aura_developer"
    tags: List[str] = field(default_factory=list)
    target_apps: List[str] = field(default_factory=list)
    quality_score: float = 0.95
    created_at: float = field(default_factory=time.time)
    author_signature: str = ""
    macro_data: Dict[str, Any] = field(default_factory=dict)

    def compute_signature(self, secret: bytes = DEFAULT_HMAC_SECRET) -> str:
        payload = {
            "package_id": self.package_id,
            "macro_id": self.macro_id,
            "title": self.title,
            "version": self.version,
            "author_id": self.author_id,
            "macro_data": self.macro_data,
        }
        serialized = json.dumps(payload, sort_keys=True)
        return hmac.new(secret, serialized.encode("utf-8"), hashlib.sha256).hexdigest()

    def verify_signature(self, secret: bytes = DEFAULT_HMAC_SECRET) -> bool:
        if not self.author_signature:
            return False
        expected = self.compute_signature(secret)
        return hmac.compare_digest(self.author_signature, expected)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MacroPackageManifest:
        return cls(**data)


class MacroMarketplaceHub:
    """
    Centralized / mesh-shared registry managing versioned macro packages.
    """

    DEFAULT_HUB_PATH = Path("data/macros/macro_hub_registry.json")

    def __init__(self, storage_path: Optional[Path] = None, hmac_secret: bytes = DEFAULT_HMAC_SECRET):
        self.storage_path = storage_path or self.DEFAULT_HUB_PATH
        self.hmac_secret = hmac_secret
        self.packages: Dict[str, MacroPackageManifest] = {}  # key: package_id
        self._load()

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data:
                manifest = MacroPackageManifest.from_dict(item)
                if manifest.verify_signature(self.hmac_secret):
                    self.packages[manifest.package_id] = manifest
                else:
                    logger.warning(f"Rejected tampered macro package '{manifest.package_id}'")
        except Exception as e:
            logger.warning(f"Failed to load macro hub registry: {e}")

    def persist(self) -> None:
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.storage_path.with_suffix(".tmp")
            out = [m.to_dict() for m in self.packages.values()]
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=2)
            os.replace(tmp, self.storage_path)
        except Exception as e:
            logger.error(f"Failed to persist macro hub registry: {e}")

    def publish_macro(
        self,
        macro: WorkflowMacro,
        version: str = "1.0.0",
        author_id: str = "aura_specialist",
        tags: Optional[List[str]] = None,
        description: str = "",
    ) -> MacroPackageManifest:
        """Publishes and signs a macro into the marketplace hub."""
        pkg_id = f"pkg_{macro.macro_id}_{version.replace('.', '_')}"
        manifest = MacroPackageManifest(
            package_id=pkg_id,
            macro_id=macro.macro_id,
            title=macro.title,
            description=description or macro.description,
            version=version,
            author_id=author_id,
            tags=tags or ["automation", "settings"],
            target_apps=[macro.target_app],
            quality_score=0.98,
            macro_data=macro.to_dict(),
        )
        manifest.author_signature = manifest.compute_signature(self.hmac_secret)
        self.packages[pkg_id] = manifest
        self.persist()
        logger.info(f"Published Macro Package '{pkg_id}' ({macro.title} v{version}) to Macro Hub")
        return manifest

    def search_macros(
        self,
        query: str = "",
        tag: Optional[str] = None,
        target_app: Optional[str] = None,
    ) -> List[MacroPackageManifest]:
        """Queries published macros by keyword, tag, or target app."""
        results: List[MacroPackageManifest] = []
        q_lower = query.lower()

        for pkg in self.packages.values():
            if query and not (q_lower in pkg.title.lower() or q_lower in pkg.description.lower()):
                continue
            if tag and tag.lower() not in [t.lower() for t in pkg.tags]:
                continue
            if target_app and target_app not in pkg.target_apps:
                continue
            results.append(pkg)

        return sorted(results, key=lambda p: p.quality_score, reverse=True)

    def import_macro(self, package_id: str) -> Optional[WorkflowMacro]:
        """Retrieves and reconstructs a WorkflowMacro instance from a published package."""
        pkg = self.packages.get(package_id)
        if not pkg:
            return None
        if not pkg.verify_signature(self.hmac_secret):
            logger.error(f"Cannot import tampered package '{package_id}'")
            return None
        return WorkflowMacro.from_dict(pkg.macro_data)

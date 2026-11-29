"""Read-only artifact observation, executed exclusively through ToolExecutor."""
import base64
import hashlib
import json
import os
import re
import stat

from core.task_acceptance import ArtifactCriterion, MAX_ARTIFACT_BYTES, criterion_fingerprint
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.builtins.filesystem import _contained, _resolve_roots
from tools.outcome import Evidence, EvidenceKind, SideEffect


def _reject_json_constant(_value):
    raise ValueError("non-finite JSON number")


class VerifyArtifactTool(Tool):
    name = "verify_artifact"
    description = "Read one allowed file and check explicitly supplied artifact criteria; never changes files"
    capability = "filesystem.read"
    risk = ToolRisk.SENSITIVE
    side_effect = SideEffect.READ_ONLY
    parameters = (Parameter(name="criterion", type="object", description="Explicit artifact criterion"),)

    def __init__(self, roots):
        # No fallback roots: absence of an owner's read grant grants nothing.
        self.roots = _resolve_roots(roots)

    def execute(self, criterion):
        c = ArtifactCriterion.model_validate(criterion).model_dump()
        fingerprint = criterion_fingerprint(c)
        observation = {"schema_version": 1, "criterion_fingerprint": fingerprint,
                       "status": "INCONCLUSIVE", "reason": "READ_UNAVAILABLE", "snapshot": None}
        try:
            target = _contained(c["path"], self.roots)
            if not stat.S_ISREG(target.stat().st_mode):
                observation.update(status="NOT_MET", reason="FILE_NOT_FOUND_OR_NOT_REGULAR")
            else:
                with target.open("rb") as stream:
                    before = os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode):
                        return self._result(observation)
                    data = stream.read(MAX_ARTIFACT_BYTES + 1)
                    after = os.fstat(stream.fileno())
                if len(data) > MAX_ARTIFACT_BYTES:
                    observation["reason"] = "ARTIFACT_TOO_LARGE"
                elif (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    observation["reason"] = "ARTIFACT_CHANGED_DURING_READ"
                else:
                    observation["snapshot"] = {
                        "name": target.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                        "content_base64": base64.b64encode(data).decode("ascii"),
                    }
                    passed, reason = self._check(c, data)
                    observation.update(status="MET" if passed else "NOT_MET", reason=reason)
        except FileNotFoundError:
            observation.update(status="NOT_MET", reason="FILE_NOT_FOUND_OR_NOT_REGULAR")
        except PermissionError:
            observation["reason"] = "READ_NOT_PERMITTED"
        except (OSError, RuntimeError, ValueError):
            # Exception strings can contain file contents, paths or credentials.
            observation["reason"] = "READ_UNAVAILABLE"
        return self._result(observation)

    def _result(self, observation):
        verdict = {"MET": True, "NOT_MET": False}.get(observation["status"])
        return ToolResult(ok=True, tool=self.name, output="Artifact criteria: " + observation["status"],
            side_effect=self.side_effect.value, data={"acceptance": observation}, evidence=(Evidence(
                kind=EvidenceKind.POSTCONDITION, source="verify_artifact.v1", verified=verdict,
                reference=observation["criterion_fingerprint"], detail=observation["reason"],
            ),))

    @staticmethod
    def _check(c, data):
        if c["kind"] == "file_exists":
            return True, "FILE_OBSERVED"
        try:
            text = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError:
            return False, "EXPECTED_UTF8_TEXT"
        if c["kind"] == "json_fields":
            try:
                document = json.loads(text, parse_constant=_reject_json_constant)
            except (ValueError, RecursionError):
                return False, "INVALID_JSON"
            passed = isinstance(document, dict) and all(k in document for k in c["required"])
            return passed, "JSON_FIELDS_PRESENT" if passed else "JSON_FIELDS_MISSING"
        headings, fence = set(), None
        for line in text.splitlines():
            boundary = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if boundary:
                marker = boundary.group(1)
                if fence is None:
                    fence = marker
                elif marker[0] == fence[0] and len(marker) >= len(fence):
                    fence = None
                continue
            heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line) if fence is None else None
            if heading:
                headings.add(heading.group(1).strip().casefold())
        passed = all(k.strip().casefold() in headings for k in c["required"])
        return passed, "TEXT_SECTIONS_PRESENT" if passed else "TEXT_SECTIONS_MISSING"

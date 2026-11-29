"""Explicit, bounded artifact criteria. No model verdicts or executable predicates."""
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

VERIFIER_TOOL = "verify_artifact"
MAX_ARTIFACT_BYTES = 100_000
ACCEPTANCE_KEY = "task_acceptance"


class ArtifactCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")
    label: str = Field(min_length=1, max_length=160)
    kind: Literal["file_exists", "json_fields", "text_sections"]
    path: str = Field(min_length=1, max_length=2000)
    required: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("label", "path")
    @classmethod
    def literal_text(cls, value):
        if not value.strip() or "${" in value or any(ord(c) < 32 for c in value):
            raise ValueError("criterion text must be nonempty literal text without control characters or references")
        return value

    @model_validator(mode="after")
    def valid_requirements(self):
        if any(not value.strip() or len(value) > 200 or "${" in value
               or any(ord(c) < 32 for c in value) for value in self.required):
            raise ValueError("required fields/headings must be literal nonempty strings up to 200 characters")
        comparable = [v.strip().casefold() if self.kind == "text_sections" else v for v in self.required]
        if len(set(comparable)) != len(comparable):
            raise ValueError("required fields/headings must be unique")
        if self.kind == "file_exists" and self.required:
            raise ValueError("file_exists does not accept required fields")
        if self.kind != "file_exists" and not self.required:
            raise ValueError("json_fields/text_sections require at least one field/heading")
        return self


def validate_criteria(criteria):
    if not isinstance(criteria, list) or len(criteria) > 5:
        raise ValueError("acceptance_criteria must contain at most five criteria")
    result = [ArtifactCriterion.model_validate(c).model_dump() for c in criteria]
    if len({c["id"] for c in result}) != len(result):
        raise ValueError("criterion IDs must be unique")
    return result


def criterion_fingerprint(criterion):
    return hashlib.sha256(json.dumps(criterion, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def acceptance_steps(task, steps):
    """Bind a server-authored contract to the sealed suffix of ordinary runtime steps."""
    contract = task.metadata.get(ACCEPTANCE_KEY)
    if contract is None:
        return [], steps
    if not isinstance(contract, dict) or set(contract) != {"schema_version", "criteria", "step_ids"}:
        raise ValueError("invalid task acceptance contract")
    if type(contract["schema_version"]) is not int or contract["schema_version"] != 1:
        raise ValueError("unsupported acceptance schema")
    criteria = validate_criteria(contract["criteria"])
    ids = contract["step_ids"]
    if not criteria or not isinstance(ids, list) or len(ids) != len(criteria):
        raise ValueError("acceptance step binding is missing")
    if len(steps) <= len(criteria):
        raise ValueError("acceptance requires an execution plan")
    main, checks = steps[:-len(criteria)], steps[-len(criteria):]
    dependencies = [s.step_id for s in main]
    for c, step, expected_id in zip(criteria, checks, ids):
        if (step.step_id != expected_id or step.tool != VERIFIER_TOOL
                or step.name != "acceptance:" + c["id"]
                or step.arguments != {"criterion": c} or step.side_effect != "READ_ONLY"
                or list(step.depends_on) != dependencies or step.verification_required):
            raise ValueError("acceptance contract does not match its sealed verification steps")
        dependencies = [step.step_id]
    return list(zip(criteria, checks)), main

"""Safe projections of existing runtime evidence; never executes or replays work."""
import base64
import hashlib

from core.task_acceptance import MAX_ARTIFACT_BYTES, acceptance_steps, criterion_fingerprint


def observed_result(criterion, step):
    data = step.result.get("data", {})
    result = data.get("acceptance", {}) if isinstance(data, dict) else {}
    fingerprint = criterion_fingerprint(criterion)
    if (step.status != "COMPLETED" or not isinstance(result, dict)
            or result.get("schema_version") != 1
            or result.get("criterion_fingerprint") != fingerprint
            or result.get("status") not in {"MET", "NOT_MET", "INCONCLUSIVE"}):
        return None
    verdict = {"MET": True, "NOT_MET": False}.get(result["status"])
    if not any(e.get("kind") == "POSTCONDITION" and e.get("source") == "verify_artifact.v1"
               and e.get("reference") == fingerprint and e.get("verified") is verdict
               for e in step.evidence):
        return None
    if (result.get("snapshot") is not None or result["status"] == "MET") and snapshot_bytes(result) is None:
        return None
    return result


def snapshot_bytes(result):
    snapshot = result.get("snapshot") if result else None
    if not isinstance(snapshot, dict):
        return None
    encoded = snapshot.get("content_base64")
    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_ARTIFACT_BYTES + 2) // 3):
        return None
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        return None
    if (len(content) > MAX_ARTIFACT_BYTES or len(content) != snapshot.get("bytes")
            or hashlib.sha256(content).hexdigest() != snapshot.get("sha256")):
        return None
    return content


def goal_verification(task, steps, *, worker_active=False):
    projection = {"status": "NOT_CONFIGURED", "scope": "DECLARED_CRITERIA_ONLY", "criteria": []}
    if task is None:
        return {**projection, "status": "UNKNOWN"}
    try:
        checks, _ = acceptance_steps(task, steps)
    except ValueError:
        return {**projection, "status": "INCONCLUSIVE", "reason": "ACCEPTANCE_BINDING_INVALID"}
    for criterion, step in checks:
        observed = observed_result(criterion, step)
        state = observed["status"] if observed else (
            "INCONCLUSIVE" if step.status in {"COMPLETED", "FAILED", "CANCELLED", "UNKNOWN", "SKIPPED"}
            else "PENDING")
        snapshot = observed.get("snapshot") if observed else None
        available = snapshot is not None  # observed_result already validated its bytes and digest
        projection["criteria"].append({
            "id": criterion["id"], "label": criterion["label"], "kind": criterion["kind"],
            "status": state, "reason": observed["reason"] if observed else "VERIFICATION_NOT_COMPLETED",
            "observed_at": step.updated_at if observed else None,
            "step_id": step.step_id, "snapshot_available": available,
            "artifact": ({k: snapshot.get(k) for k in ("name", "bytes", "sha256")} if available else None),
        })
    if task.status == "UNKNOWN" or any(s.status in {"UNKNOWN", "RUNNING", "VERIFYING"} for s in steps):
        projection["status"] = "UNKNOWN" if task.status == "UNKNOWN" or any(s.status == "UNKNOWN" for s in steps) else "PENDING"
    elif worker_active:
        projection["status"] = "PENDING"
    elif checks:
        states = {c["status"] for c in projection["criteria"]}
        projection["status"] = ("NOT_MET" if "NOT_MET" in states else
                                "INCONCLUSIVE" if "INCONCLUSIVE" in states else
                                "MET" if states == {"MET"} and task.status == "COMPLETED" else "PENDING")
    return projection


def review_summary(tasks):
    return {
        "total": len(tasks),
        "criteria_met": sum(t["goal_verification"]["status"] == "MET" for t in tasks),
        "criteria_not_met": sum(t["goal_verification"]["status"] == "NOT_MET" for t in tasks),
        "unresolved": sum(t["outcome"] == "UNKNOWN" for t in tasks),
        "blocked": sum(t["outcome"] == "BLOCKED" for t in tasks),
        "needs_review": sum(not t["operator_review"] and not t["worker_active"] and t["status"] in
                            {"COMPLETED", "FAILED", "CANCELLED"} and t["outcome"] != "UNKNOWN" for t in tasks),
    }

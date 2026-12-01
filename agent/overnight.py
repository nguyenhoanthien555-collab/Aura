"""Finite, durable batches of prepared TaskRuntime jobs. No action executor here.

One server process owns admission. A fresh process must explicitly construct this
service before a persisted member can execute; startup never replays its actions.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
import uuid

try:
    import sync_rs as _rust_sync
except ImportError:
    _rust_sync = None

from memory.models import (
    DurableConfirmationRecord, DurableTaskRecord, DurableStepRecord, OvernightBatchRecord,
    OvernightMemberRecord, OvernightReviewRecord, timestamp_now,
)
from memory.sqlite import db_lock

TERMINAL_TASKS = {"COMPLETED", "FAILED", "UNKNOWN", "CANCELLED"}
OPEN_BATCHES = {"SCHEDULED", "RUNNING", "PAUSING", "PAUSED", "PAUSED_RESTART", "NEEDS_ATTENTION", "CANCELLING"}
FINAL_BATCHES = {"COMPLETED", "FINISHED_WITH_ISSUES", "CANCELLED", "EXPIRED"}
MAX_WINDOW_SECONDS = 12 * 60 * 60


class OvernightConflict(ValueError):
    pass


def membership(runtime, task_id):
    with db_lock, runtime._session_factory() as session:
        member = session.get(OvernightMemberRecord, task_id)
        return member.batch_id if member else None


def admission(runtime, task_id):
    """Fail closed even for direct execution/recovery before service startup."""
    batch_id = membership(runtime, task_id)
    if batch_id is None:
        return True
    owner = getattr(runtime, "_overnight_service", None)
    if owner is None or owner._closed:
        return False
    with db_lock, runtime._session_factory() as session:
        batch = session.get(OvernightBatchRecord, batch_id)
        now = time.time()
        return bool(batch and batch.status == "RUNNING" and batch.active_task_id == task_id
                    and batch.not_before <= now < batch.ends_at)


def dispatch_deadline(runtime, task_id):
    batch_id = membership(runtime, task_id)
    if batch_id is None:
        return None
    with db_lock, runtime._session_factory() as session:
        batch = session.get(OvernightBatchRecord, batch_id)
        if batch is None:
            raise RuntimeError("overnight batch record is missing")
        return batch.ends_at


class OvernightBatchService:
    def __init__(self, runtime, executor):
        self.runtime = runtime
        self.executor = executor
        self._lock = threading.RLock()
        self._dispatch_lock = threading.Lock()
        self._dispatch_threads = set()
        self._closed = False
        previous = getattr(runtime, "_overnight_service", None)
        if previous is not None and not previous._closed:
            raise OvernightConflict("TaskRuntime already has an overnight coordinator")
        if previous is not None and any(b["worker_active"] for b in previous.list(limit=100)):
            raise OvernightConflict("previous overnight workers are still active")
        # Admission remains disabled until restart state is durably settled.
        self._settle_restart()
        runtime._overnight_service = self

    def _settle_restart(self):
        with db_lock, self.runtime._session_factory() as session:
            batches = session.query(OvernightBatchRecord).filter(
                OvernightBatchRecord.status.in_(OPEN_BATCHES)).all()
            for batch in batches:
                if batch.status in {"RUNNING", "PAUSING", "CANCELLING"}:
                    batch.status = "PAUSED_RESTART"
                    batch.reason = "SERVER_RESTART_REQUIRES_REVIEW"
                members = session.query(OvernightMemberRecord).filter_by(batch_id=batch.batch_id).all()
                for member in members:
                    task = session.get(DurableTaskRecord, member.task_id)
                    if not task:
                        batch.status, batch.reason = "NEEDS_ATTENTION", "TASK_MISSING"
                        continue
                    steps = self.runtime.list_steps(member.task_id)
                    inflight = [s for s in steps if s.status in {"RUNNING", "VERIFYING"}]
                    if inflight:
                        for step in inflight:
                            row = session.get(DurableStepRecord, step.step_id)
                            row.status = "UNKNOWN"
                            row.result_json = json.dumps({
                                "ok": False, "status": "UNKNOWN", "error_code": "OVERNIGHT_RESTART",
                                "error": "Server stopped across a dispatch boundary; evidence reconciliation required.",
                            })
                        task.status = "UNKNOWN"
                        task.recovery_state = "OVERNIGHT_RESTART_UNKNOWN"
                        member.disposition = "UNKNOWN"
                        batch.status, batch.reason = "NEEDS_ATTENTION", "INTERRUPTED_EFFECT_UNKNOWN"
                    elif task.status not in TERMINAL_TASKS | {"WAITING"}:
                        task.status = "PAUSED"
                    # Approvals never survive a process boundary for this batch.
                    confirmations = session.query(DurableConfirmationRecord).filter(
                        DurableConfirmationRecord.task_id == member.task_id,
                        DurableConfirmationRecord.status.in_({"PENDING", "APPROVED"}),
                    ).all()
                    for confirmation in confirmations:
                        confirmation.status, confirmation.decision = "INVALIDATED", "OVERNIGHT_RESTART"
                        step = session.get(DurableStepRecord, confirmation.step_id)
                        if not inflight and task.status not in TERMINAL_TASKS and step and step.status == "WAITING":
                            step.status = "PENDING"
                            task.status, task.recovery_state = "PAUSED", "CONFIRMATION_INVALIDATED_RESTART"
                            member.disposition = "QUEUED"
                batch.updated_at = timestamp_now()
            session.commit()

    def create(self, task_ids, *, client_request_id, title="Overnight", not_before, ends_at):
        if not isinstance(task_ids, list) or not 1 <= len(task_ids) <= 50:
            raise ValueError("choose 1 to 50 prepared tasks")
        if any(not isinstance(x, str) or not x or len(x) > 64 for x in task_ids) or len(set(task_ids)) != len(task_ids):
            raise ValueError("task IDs must be unique")
        if not isinstance(client_request_id, str) or not 1 <= len(client_request_id) <= 128:
            raise ValueError("client_request_id is required (1..128 characters)")
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
            raise ValueError("title must contain 1..200 characters")
        try:
            finite_window = all(type(x) in (int, float) and math.isfinite(x) for x in (not_before, ends_at))
        except OverflowError:
            finite_window = False
        if not finite_window:
            raise ValueError("window must contain finite Unix timestamps")
        if not 0 < ends_at - not_before <= MAX_WINDOW_SECONDS:
            raise ValueError("window must be positive and at most 12 hours")
        canonical = json.dumps([task_ids, title.strip(), float(not_before), float(ends_at)], separators=(",", ":"), ensure_ascii=False)
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        with self._lock, db_lock, self.runtime._session_factory() as session:
            old = session.query(OvernightBatchRecord).filter_by(client_request_id=client_request_id).first()
            if old:
                if old.request_fingerprint != fingerprint:
                    raise OvernightConflict("request ID already belongs to a different batch")
                return self.status(old.batch_id)
            if self._closed:
                raise OvernightConflict("coordinator is shutting down")
            if ends_at <= time.time():
                raise ValueError("window has already ended")
            if session.query(OvernightBatchRecord).filter(OvernightBatchRecord.status.in_(OPEN_BATCHES)).first():
                raise OvernightConflict("an overnight batch already needs attention or is active")
            unresolved = session.query(OvernightMemberRecord).join(
                DurableStepRecord, DurableStepRecord.task_id == OvernightMemberRecord.task_id
            ).filter(DurableStepRecord.status.in_({"RUNNING", "VERIFYING", "UNKNOWN"})).first()
            if unresolved:
                raise OvernightConflict("a previous batch has an unresolved effect; reconcile it first")
            for task_id in task_ids:
                task = self.runtime.get_task(task_id)
                if not task:
                    raise ValueError("prepared task was not found")
                if session.get(OvernightMemberRecord, task_id):
                    raise OvernightConflict("task already belongs to a batch")
                if task.status != "PAUSED" or self.runtime._is_locally_active(task_id):
                    raise OvernightConflict("only inactive PAUSED tasks can be enrolled")
                steps = self.runtime.list_steps(task_id)
                if not steps or any(s.status != "PENDING" or s.attempt for s in steps):
                    raise OvernightConflict("only unexecuted prepared plans can be enrolled")
                state, _ = self.runtime._validate_task_for_execution(task, steps, self.executor)
                if state != "ready":
                    raise ValueError("prepared plan failed current tool/schema preflight")
            batch_id = "night_" + uuid.uuid4().hex
            session.add(OvernightBatchRecord(
                batch_id=batch_id, client_request_id=client_request_id, request_fingerprint=fingerprint,
                title=title.strip(), not_before=float(not_before), ends_at=float(ends_at), status="SCHEDULED",
            ))
            session.flush()
            for pos, task_id in enumerate(task_ids):
                session.add(OvernightMemberRecord(task_id=task_id, batch_id=batch_id, position=pos, disposition="QUEUED"))
            session.commit()
        return self.status(batch_id)

    def _batch(self, session, batch_id):
        batch = session.get(OvernightBatchRecord, batch_id)
        if batch is None:
            raise KeyError(batch_id)
        return batch

    def dispatch_started(self, task_id):
        with self._dispatch_lock:
            self._dispatch_threads.add(task_id)

    def dispatch_finished(self, task_id):
        with self._dispatch_lock:
            self._dispatch_threads.discard(task_id)

    def worker_active(self, task_id):
        with self._dispatch_lock:
            inflight = task_id in self._dispatch_threads
        return inflight or self.runtime._is_locally_active(task_id)

    def list(self, limit=20):
        with db_lock, self.runtime._session_factory() as session:
            ids = [b.batch_id for b in session.query(OvernightBatchRecord).order_by(
                OvernightBatchRecord.created_at.desc(), OvernightBatchRecord.batch_id.desc()).limit(max(1, min(limit, 100)))]
        return [self.status(x) for x in ids]

    def prepared(self):
        result = []
        for task in self.runtime.list_tasks(status="PAUSED", limit=100):
            if membership(self.runtime, task.task_id) is not None or self.runtime._is_locally_active(task.task_id):
                continue
            steps = self.runtime.list_steps(task.task_id)
            if steps and all(s.status == "PENDING" and not s.attempt for s in steps):
                from core.task_acceptance import ACCEPTANCE_KEY
                result.append({"task_id": task.task_id, "goal": task.goal, "steps": len(steps),
                               "acceptance_criteria": task.metadata.get(ACCEPTANCE_KEY, {}).get("criteria", [])})
        return result

    def status(self, batch_id):
        from agent.overnight_results import goal_verification, review_summary
        with db_lock, self.runtime._session_factory() as session:
            batch = self._batch(session, batch_id)
            members = session.query(OvernightMemberRecord).filter_by(batch_id=batch_id).order_by(OvernightMemberRecord.position).all()
            report = {k: getattr(batch, k) for k in (
                "batch_id", "client_request_id", "title", "status", "not_before", "ends_at",
                "active_task_id", "reason", "created_at", "updated_at",
            )}
            report["tasks"] = []
            for member in members:
                task = self.runtime.get_task(member.task_id)
                steps = self.runtime.list_steps(member.task_id) if task else []
                verified = bool(steps) and all(s.status == "COMPLETED" and any(
                    e.get("kind") == "POSTCONDITION" and e.get("verified") is True for e in (s.evidence or [])
                ) for s in steps)
                uncertain = not task or task.status == "UNKNOWN" or any(s.status == "UNKNOWN" for s in steps)
                worker_active = self.worker_active(member.task_id)
                latest_review = session.query(OvernightReviewRecord).filter_by(
                    batch_id=batch_id, task_id=member.task_id).order_by(
                        OvernightReviewRecord.id.desc()).first()
                report["tasks"].append({
                    "task_id": member.task_id, "position": member.position, "disposition": member.disposition,
                    "goal": task.goal if task else "", "status": task.status if task else "MISSING",
                    "outcome": ("UNKNOWN" if uncertain else
                                "VERIFIED" if verified and task and task.status == "COMPLETED" else
                                "EXECUTION_COMPLETED_UNVERIFIED" if task and task.status == "COMPLETED" else
                                "BLOCKED" if task.status == "WAITING" else task.status),
                    "worker_active": worker_active,
                    "goal_verification": goal_verification(task, steps, worker_active=worker_active),
                    "operator_review": self._review_dict(latest_review) if latest_review else None,
                    "current_step_id": task.current_step_id if task else "",
                    "completed_steps": sum(s.status == "COMPLETED" for s in steps), "total_steps": len(steps),
                    "attempts": sum(s.attempt for s in steps),
                    "recovery_state": task.recovery_state if task else "TASK_MISSING",
                })
            report["worker_active"] = any(t["worker_active"] for t in report["tasks"])
            report["effect_uncertain"] = any(t["outcome"] == "UNKNOWN" for t in report["tasks"])
            report["dispatch_stopped"] = batch.status not in {"SCHEDULED", "RUNNING"} and not report["worker_active"]
            report["stopped"] = report["dispatch_stopped"] and not report["effect_uncertain"]
            report["review_summary"] = review_summary(report["tasks"])
            # No screenshots, raw input arguments, tool outputs or credentials in reports.
            return report

    @staticmethod
    def _review_dict(record):
        return {k: getattr(record, k) for k in (
            "review_id", "client_request_id", "task_id", "decision", "note", "actor", "created_at")}

    def _member(self, session, batch_id, task_id):
        self._batch(session, batch_id)
        member = session.get(OvernightMemberRecord, task_id)
        if member is None or member.batch_id != batch_id:
            raise KeyError(task_id)
        return member

    def review(self, batch_id, task_id, *, client_request_id, decision, note=""):
        if (not isinstance(client_request_id, str) or not client_request_id.strip() or len(client_request_id) > 128
                or decision not in {"ACCEPTED", "NEEDS_CHANGES"} or not isinstance(note, str) or len(note) > 1000):
            raise ValueError("invalid operator review")
        payload = {"batch_id": batch_id, "task_id": task_id, "decision": decision, "note": note}
        if _rust_sync is not None:
            fingerprint = _rust_sync.compute_payload_hash(payload)
        else:
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self._lock, db_lock, self.runtime._session_factory() as session:
            self._member(session, batch_id, task_id)
            existing = session.query(OvernightReviewRecord).filter_by(client_request_id=client_request_id).first()
            if existing:
                if existing.request_fingerprint != fingerprint:
                    raise OvernightConflict("review request ID has a different payload")
                return self._review_dict(existing)
            task = self.runtime.get_task(task_id)
            steps = self.runtime.list_steps(task_id)
            if (not task or self.worker_active(task_id) or task.status not in {"COMPLETED", "FAILED", "CANCELLED"}
                    or any(s.status in {"UNKNOWN", "RUNNING", "VERIFYING"} for s in steps)):
                raise OvernightConflict("wait for workers and reconcile unresolved effects before reviewing")
            if decision == "ACCEPTED" and task.status != "COMPLETED":
                raise OvernightConflict("only completed execution can be accepted")
            record = OvernightReviewRecord(review_id="review_" + uuid.uuid4().hex,
                client_request_id=client_request_id, request_fingerprint=fingerprint,
                batch_id=batch_id, task_id=task_id, decision=decision, note=note)
            session.add(record)
            session.commit()
            return self._review_dict(record)

    def artifact(self, batch_id, task_id, criterion_id):
        """Return the bounded snapshot observed by the verifier, never read a live path."""
        from core.task_acceptance import acceptance_steps
        from agent.overnight_results import observed_result, snapshot_bytes
        with db_lock, self.runtime._session_factory() as session:
            self._member(session, batch_id, task_id)
            task = self.runtime.get_task(task_id)
            if task is None:
                raise KeyError(task_id)
            checks, _ = acceptance_steps(task, self.runtime.list_steps(task_id))
            for criterion, step in checks:
                if criterion["id"] == criterion_id:
                    observed = observed_result(criterion, step)
                    content = snapshot_bytes(observed)
                    if content is None:
                        raise OvernightConflict("no intact artifact snapshot was captured")
                    return {"content": content, "name": observed["snapshot"]["name"],
                            "sha256": observed["snapshot"]["sha256"]}
            raise KeyError(criterion_id)

    def reviews(self, batch_id, task_id):
        with db_lock, self.runtime._session_factory() as session:
            self._member(session, batch_id, task_id)
            records = session.query(OvernightReviewRecord).filter_by(
                batch_id=batch_id, task_id=task_id).order_by(OvernightReviewRecord.id.desc()).limit(100)
            return [self._review_dict(row) for row in records]

    def pause(self, batch_id, *, cancel=False, reason="OPERATOR_PAUSE"):
        with self._lock, db_lock, self.runtime._session_factory() as session:
            batch = self._batch(session, batch_id)
            if batch.status in FINAL_BATCHES:
                return self.status(batch_id)
            batch.status = "CANCELLING" if cancel else "PAUSING"
            batch.reason = "OPERATOR_CANCEL" if cancel else reason
            batch.updated_at = timestamp_now()
            session.commit()  # revoke admission before touching tasks
            members = session.query(OvernightMemberRecord).filter_by(batch_id=batch_id).all()
            for member in members:
                task = self.runtime.get_task(member.task_id)
                if task and task.status not in TERMINAL_TASKS:
                    if cancel:
                        self.runtime.cancel_task(member.task_id)
                    elif task.status != "WAITING":
                        self.runtime.pause_task(member.task_id)
            self._settle_stop(batch_id)
        return self.status(batch_id)

    def _settle_stop(self, batch_id):
        with db_lock, self.runtime._session_factory() as session:
            batch = self._batch(session, batch_id)
            members = session.query(OvernightMemberRecord).filter_by(batch_id=batch_id).all()
            if any(self.worker_active(m.task_id) for m in members):
                return
            if batch.status == "CANCELLING":
                batch.status = "CANCELLED"
            elif batch.status == "PAUSING":
                batch.status = "EXPIRED" if batch.reason == "WINDOW_ENDED" else "PAUSED"
            batch.updated_at = timestamp_now()
            session.commit()

    def resume(self, batch_id):
        with self._lock, db_lock, self.runtime._session_factory() as session:
            batch = self._batch(session, batch_id)
            if self._closed or batch.status not in {"PAUSED", "PAUSED_RESTART", "NEEDS_ATTENTION"}:
                raise OvernightConflict("batch cannot be resumed in its current state")
            if time.time() >= batch.ends_at:
                raise OvernightConflict("window has ended")
            members = session.query(OvernightMemberRecord).filter_by(batch_id=batch_id).all()
            for member in members:
                task = self.runtime.get_task(member.task_id)
                steps = self.runtime.list_steps(member.task_id)
                if not task or self.worker_active(member.task_id) or task.status == "UNKNOWN" or any(
                    s.status in {"UNKNOWN", "RUNNING", "VERIFYING"} for s in steps
                ):
                    raise OvernightConflict("unresolved execution requires evidence reconciliation first")
                if task.status in {"PAUSED", "READY", "PENDING"}:
                    member.disposition = "QUEUED"
                elif task.status in TERMINAL_TASKS:
                    member.disposition = task.status
                elif task.status == "WAITING":
                    member.disposition = "BLOCKED"
            batch.active_task_id = ""
            batch.status, batch.reason = "SCHEDULED", "EXPLICIT_RESUME"
            batch.updated_at = timestamp_now()
            session.commit()
        return self.status(batch_id)

    def tick(self):
        """Short daemon tick; actual work stays in TaskRuntime's worker manager."""
        with self._lock:
            if self._closed:
                return
            with db_lock, self.runtime._session_factory() as session:
                batches = session.query(OvernightBatchRecord).filter(
                    OvernightBatchRecord.status.in_({"SCHEDULED", "RUNNING", "PAUSING", "CANCELLING"})).all()
                ids = [b.batch_id for b in batches]
            for batch_id in ids:
                self._tick_batch(batch_id)

    def _tick_batch(self, batch_id):
        with db_lock, self.runtime._session_factory() as session:
            batch = self._batch(session, batch_id)
            if batch.status in {"PAUSING", "CANCELLING"}:
                self._settle_stop(batch_id)
                return
            now = time.time()
            if now >= batch.ends_at:
                self.pause(batch_id, reason="WINDOW_ENDED")
                return
            if now < batch.not_before:
                return
            members = session.query(OvernightMemberRecord).filter_by(batch_id=batch_id).order_by(OvernightMemberRecord.position).all()
            if batch.active_task_id:
                task = self.runtime.get_task(batch.active_task_id)
                member = next((m for m in members if m.task_id == batch.active_task_id), None)
                if not task or task.status == "UNKNOWN":
                    if member:
                        member.disposition = "UNKNOWN"
                    batch.status, batch.reason = "NEEDS_ATTENTION", "EXECUTION_OUTCOME_UNKNOWN"
                    session.commit()
                    return
                if self.worker_active(task.task_id):
                    return
                if task.status in TERMINAL_TASKS | {"WAITING"}:
                    member.disposition = "BLOCKED" if task.status == "WAITING" else task.status
                    batch.active_task_id = ""
                elif task.status == "PAUSED":
                    batch.status, batch.reason = "PAUSED", "TASK_PAUSED"
                    session.commit()
                    return
                elif task.status == "READY":
                    batch.status, batch.reason = "PAUSED", "INPUT_RESOLVED_RESUME_REQUIRED"
                    session.commit()
                    return
                else:
                    # A worker disappeared without reaching a known boundary.
                    batch.status, batch.reason = "NEEDS_ATTENTION", "WORKER_STOPPED_UNSETTLED"
                    session.commit()
                    return
            queued = next((m for m in members if m.disposition == "QUEUED"), None)
            if queued is None:
                dispositions = {m.disposition for m in members}
                batch.status = ("NEEDS_ATTENTION" if "BLOCKED" in dispositions else
                                "COMPLETED" if dispositions == {"COMPLETED"} else "FINISHED_WITH_ISSUES")
                batch.reason = "INPUT_REQUIRED" if "BLOCKED" in dispositions else "QUEUE_FINISHED"
                batch.updated_at = timestamp_now()
                session.commit()
                return
            task = self.runtime.get_task(queued.task_id)
            if not task or task.status not in {"PAUSED", "PENDING", "READY"}:
                batch.status, batch.reason = "NEEDS_ATTENTION", "PREPARED_TASK_CHANGED"
                session.commit()
                return
            # Commit the exclusive admission before making the durable task READY.
            batch.active_task_id, batch.status, batch.reason = queued.task_id, "RUNNING", ""
            batch.updated_at = timestamp_now()
            queued.disposition = "ACTIVE"
            session.commit()
        self.runtime.resume_task(queued.task_id)
        self.runtime.execute_compound_task_async(queued.task_id, self.executor, interactive=True)

    def shutdown(self):
        with self._lock:
            self._closed = True  # revokes admission even if persistence fails
            for batch in self.list(limit=100):
                if batch["status"] in {"RUNNING", "SCHEDULED", "PAUSING"}:
                    self.pause(batch["batch_id"], reason="SERVER_SHUTDOWN")

    def interrupt(self):
        try:
            with self._lock:
                for batch in self.list(limit=100):
                    if batch["status"] in OPEN_BATCHES:
                        self.pause(batch["batch_id"], cancel=True)
        except Exception:
            self._closed = True  # emergency stop must fail closed on disk errors
            raise

"""Actual scratch files/SQLite/daemon ticks/process exits; no user queue or model."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.overnight import OvernightConflict
from core.capabilities import Capability, registry as caps
from scripts.verify_overnight_local import build, enqueue, wait
from tools.base import ToolRisk
from tools.builtins.artifact_verifier import VerifyArtifactTool


class CrashVerifier(VerifyArtifactTool):
    def __init__(self, roots, crash=""):
        super().__init__(roots)
        self.crash = crash
        self.calls = 0

    def execute(self, criterion):
        self.calls += 1
        if self.crash == "before":
            os._exit(81)
        result = super().execute(criterion)
        if self.crash == "after":
            os._exit(82)
        return result


def setup(directory, crash=""):
    runtime, writer, executor, service, daemon, engine = build(directory)
    caps.register(Capability(capability_id="filesystem.read", name="Scratch read",
                             description="Local acceptance only", category="test"))
    verifier = CrashVerifier([str(directory)], crash)
    executor.registry.register(verifier)
    executor.policy = replace(executor.policy, auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE}))
    if crash == "durable":
        runtime._complete_task_if_running = lambda _task_id: os._exit(83)
    return runtime, writer, verifier, executor, service, daemon, engine


def prepare(runtime, writer, executor, directory, note, *, kind="file_exists", required=None, path=None):
    steps = runtime.preflight_caller_steps([{
        "tool": writer.name, "arguments": {"note": note}, "verification_required": True,
        "retry_policy": {"max_attempts": 1, "backoff": 0},
    }], executor, task_id="scratch-preflight")
    return runtime.create_task(goal="Create and inspect scratch " + note, initially_paused=True, steps=steps,
        acceptance_criteria=[{"id":"output","label":"Scratch output", "kind":kind,
                              "path":str(path or (directory / (note + ".txt"))), "required":required or []}])


def child(directory, stage):
    runtime, writer, _, executor, service, daemon, _ = setup(directory, stage)
    task = prepare(runtime, writer, executor, directory, "crash")
    batch = enqueue(service, [task], "crash-" + stage)
    (directory / "identity.json").write_text(json.dumps({"task_id":task.task_id, "batch_id":batch["batch_id"]}), encoding="utf-8")
    wait(service, daemon, batch["batch_id"])
    raise RuntimeError("expected child exit did not occur")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        child(Path(sys.argv[2]), sys.argv[3]); return
    base = ROOT / "artifacts" / "overnight_results_local" / uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=False)
    cases = []
    for trial in range(1, 4):
        directory = base / f"trial-{trial}"; directory.mkdir()
        runtime, writer, verifier, executor, service, daemon, engine = setup(directory)
        options = {}
        if trial == 2:
            options = {"kind":"text_sections", "required":["Summary"]}
        if trial == 3:
            oversized = directory / "oversized.txt"
            oversized.write_bytes(b"x" * 100001)
            options = {"path":oversized}
        tasks = [prepare(runtime, writer, executor, directory, note, **(options if i == 0 else {}))
                 for i, note in enumerate(("one", "two", "three"))]
        batch = enqueue(service, tasks, f"results-{trial}")
        state = wait(service, daemon, batch["batch_id"])
        expected = {1:"MET", 2:"NOT_MET", 3:"INCONCLUSIVE"}[trial]
        assert state["status"] == "COMPLETED"
        assert writer.calls == ["one", "two", "three"] and verifier.calls == 3
        assert [job["goal_verification"]["status"] for job in state["tasks"]] == [expected,"MET","MET"]
        review = service.review(batch["batch_id"], tasks[0].task_id, client_request_id=f"review-{trial}",
                                decision="ACCEPTED" if trial == 1 else "NEEDS_CHANGES", note="Local scratch acceptance")
        if trial != 3:
            snapshot = service.artifact(batch["batch_id"], tasks[0].task_id, "output")
            observed = snapshot["content"]
            (directory / "one.txt").write_text("changed after verification", encoding="utf-8")
            assert service.artifact(batch["batch_id"], tasks[0].task_id, "output")["content"] == observed
        service.shutdown(); engine.dispose()
        runtime, writer, verifier, executor, service, daemon, engine = setup(directory)
        restored = service.status(batch["batch_id"])
        assert restored["tasks"][0]["operator_review"] == review
        assert restored["tasks"][0]["goal_verification"]["status"] == expected
        for _ in range(3): daemon.step_once()
        assert not writer.calls and verifier.calls == 0
        cases.append({"case":"scratch_batch", "trial":trial,"passed":True,"report":restored,"replayed":False})
        service.shutdown(); engine.dispose()
    for stage in ("before", "after", "durable"):
        directory = base / ("crash-" + stage); directory.mkdir()
        process = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", str(directory), stage],
                                 cwd=ROOT, capture_output=True, timeout=25)
        assert process.returncode == {"before":81, "after":82, "durable":83}[stage], process.stderr.decode(errors="replace")[-500:]
        identity = json.loads((directory / "identity.json").read_text(encoding="utf-8"))
        runtime, writer, verifier, executor, service, daemon, engine = setup(directory)
        for _ in range(3): daemon.step_once()
        state = service.status(identity["batch_id"])
        assert (directory / "crash.txt").read_text(encoding="utf-8") == "overnight acceptance: crash"
        assert not writer.calls and verifier.calls == 0
        if stage == "durable":
            assert state["status"] == "PAUSED_RESTART" and not state["effect_uncertain"]
            service.resume(identity["batch_id"])
            state = wait(service, daemon, identity["batch_id"])
            assert state["tasks"][0]["goal_verification"]["status"] == "MET"
            assert not writer.calls and verifier.calls == 0
        else:
            assert state["effect_uncertain"] and state["tasks"][0]["goal_verification"]["status"] == "UNKNOWN"
            try:
                service.review(identity["batch_id"], identity["task_id"], client_request_id="unknown-review", decision="ACCEPTED")
            except OvernightConflict:
                pass
            else:
                raise AssertionError("uncertain verification was accepted")
            try:
                service.resume(identity["batch_id"])
            except OvernightConflict:
                pass
            else:
                raise AssertionError("interrupted verification was replayed")
        cases.append({"case":"child_exit_"+stage+"_verification", "passed":True,
                      "returncode":process.returncode,"replayed":False,"report":state})
        service.shutdown(); engine.dispose()
    report = {"schema_version":1,"software_acceptance":True,"physical_acceptance":False,"overnight_soak_hours":0,
              "evidence_directory":str(base),"passed":len(cases),"cases":cases}
    target = ROOT / "artifacts" / "overnight_results_local_acceptance.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"passed":len(cases),"report":str(target),"physical_acceptance":False}))


if __name__ == "__main__":
    main()

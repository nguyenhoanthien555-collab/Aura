"""Bounded local acceptance, real SQLite/files/child exits; no cloud or OS input.

Run with .venv\Scripts\python.exe scripts/verify_overnight_local.py.
All writes stay in a newly created artifacts/overnight_local/<id> directory.
This is software acceptance, not a 12-hour soak or Desktop model acceptance.
"""
from __future__ import annotations

import hashlib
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

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from agent.overnight import OvernightBatchService, OvernightConflict
from agent.task_runtime import TaskRuntime
from core.capabilities import Capability, registry as caps
from daemon.supervisor import AuraDaemon
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import SideEffect
from tools.registry import ToolRegistry


class ScratchWrite(Tool):
    name = "acceptance.overnight_write"
    capability = "acceptance.overnight_file"
    side_effect = SideEffect.NON_IDEMPOTENT
    risk = ToolRisk.SAFE
    parameters = (Parameter(name="note", type="string", required=True),)

    def __init__(self, directory, crash=""):
        self.directory, self.crash = Path(directory).resolve(), crash
        self.calls = []
        super().__init__()

    def _path(self, note):
        # Harness-only: no caller-selected paths or shell capability.
        if note not in {"one", "two", "three", "crash"}:
            raise ValueError("unknown acceptance note")
        return self.directory / (note + ".txt")

    def execute(self, note):
        self.calls.append(note)
        if self.crash == "before":
            os._exit(79)
        with self._path(note).open("x", encoding="utf-8") as stream:
            stream.write("overnight acceptance: " + note)
            stream.flush(); os.fsync(stream.fileno())
        if self.crash == "after":
            os._exit(80)
        return ToolResult(ok=True, tool=self.name, output="scratch file written", side_effect=self.side_effect.value)

    def verify(self, note):
        path = self._path(note)
        return path.is_file() and path.read_text(encoding="utf-8") == "overnight acceptance: " + note


def build(directory, crash=""):
    directory = Path(directory)
    engine = create_engine(f"sqlite:///{directory / 'night.db'}", connect_args={"check_same_thread": False})
    runtime = TaskRuntime(session_factory=sessionmaker(bind=engine, expire_on_commit=False))
    caps.register(Capability(capability_id=ScratchWrite.capability, name="Scratch acceptance", description="Harness only", category="test"))
    tool = ScratchWrite(directory, crash)
    executor = ToolExecutor(registry=ToolRegistry([tool]), policy=ToolPolicy(
        enabled=True, allow_all=True, auto_approve=frozenset({ToolRisk.SAFE})))
    service = OvernightBatchService(runtime, executor)
    daemon = AuraDaemon(task_runtime=runtime, tool_executor=executor, overnight_service=service,
                        backup_interval=0, prune_interval=0)
    return runtime, tool, executor, service, daemon, engine


def prepare(runtime, tool, note):
    steps = runtime.preflight_caller_steps([{
        "tool": tool.name, "arguments": {"note": note}, "verification_required": True,
        "retry_policy": {"max_attempts": 2, "backoff": 0},
    }], ToolExecutor(registry=ToolRegistry([tool]), policy=ToolPolicy(enabled=True, allow_all=True)), task_id="preflight")
    return runtime.create_task(goal="Write and independently verify scratch note " + note,
                               steps=steps, initially_paused=True)


def enqueue(service, tasks, request):
    return service.create([t.task_id for t in tasks], client_request_id=request,
                          not_before=time.time()-1, ends_at=time.time()+120)


def wait(service, daemon, batch_id):
    end = time.monotonic()+15
    while time.monotonic()<end:
        daemon.step_once()
        state = service.status(batch_id)
        if state["status"] not in {"RUNNING", "SCHEDULED"} and not state["worker_active"]:
            return state
        time.sleep(.02)
    raise RuntimeError("acceptance batch did not settle")


def crash_child(directory, mode):
    runtime, tool, _, service, daemon, _ = build(directory, crash=mode)
    task = prepare(runtime, tool, "crash")
    batch = enqueue(service, [task], "crash-"+mode)
    (Path(directory)/"identity.json").write_text(json.dumps({"task_id":task.task_id,"batch_id":batch["batch_id"]}), encoding="utf-8")
    wait(service, daemon, batch["batch_id"])
    raise RuntimeError("child failed to exit across requested crash boundary")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--crash-child":
        crash_child(sys.argv[2], sys.argv[3]); return
    base = ROOT/"artifacts"/"overnight_local"/uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=False)
    cases=[]
    for trial in range(1,4):
        directory=base/f"trial-{trial}"; directory.mkdir()
        runtime, tool, _, service, daemon, engine=build(directory)
        batch=enqueue(service,[prepare(runtime,tool,note) for note in ("one","two","three")],f"trial-{trial}")
        state=wait(service,daemon,batch["batch_id"])
        assert state["status"]=="COMPLETED" and tool.calls==["one","two","three"]
        assert all(job["outcome"]=="VERIFIED" and job["attempts"]==1 for job in state["tasks"])
        files={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in directory.glob("*.txt")}
        assert len(files)==3
        cases.append({"case":"scratch_batch", "trial":trial,"passed":True,"report":state,"files_sha256":files})
        service.shutdown(); engine.dispose()
    for mode in ("before","after"):
        directory=base/("crash-"+mode); directory.mkdir()
        child=subprocess.run([sys.executable,str(Path(__file__).resolve()),"--crash-child",str(directory),mode],
                             cwd=ROOT,capture_output=True,timeout=25)
        assert child.returncode=={"before":79,"after":80}[mode], child.stderr.decode(errors="replace")[-500:]
        identity=json.loads((directory/"identity.json").read_text(encoding="utf-8"))
        runtime, tool, executor, service, daemon, engine=build(directory)
        runtime.resume_all_active(executor)
        for _ in range(3): daemon.step_once()
        state=service.status(identity["batch_id"])
        assert state["status"]=="NEEDS_ATTENTION" and state["effect_uncertain"]
        assert runtime.get_task(identity["task_id"]).status=="UNKNOWN" and not tool.calls
        assert (directory/"crash.txt").exists()==(mode=="after")
        try: service.resume(identity["batch_id"])
        except OvernightConflict: pass
        else: raise AssertionError("unknown effects were admitted for replay")
        cases.append({"case":"child_exit_"+mode+"_effect","passed":True,"returncode":child.returncode,
                      "effect_exists":(directory/"crash.txt").exists(),"replayed":False,"report":state})
        service.shutdown(); engine.dispose()
    report={"schema_version":1,"software_acceptance":True,"physical_acceptance":False,
            "overnight_soak_hours":0,"evidence_directory":str(base),"passed":len(cases),"cases":cases}
    target=ROOT/"artifacts"/"overnight_local_acceptance.json"
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"passed":len(cases),"report":str(target),"physical_acceptance":False}))


if __name__=="__main__": main()

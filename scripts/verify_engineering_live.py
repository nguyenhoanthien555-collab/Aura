"""Owned scratch-project acceptance: real data-only model, durable review and pytest.

Never reads or edits the owner's configured projects. Keeps the scratch directory
and evidence for inspection, including backups and the complete proposed patch.
"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from agent.overnight_templates import prepare_engineering_job
    from agent.task_runtime import TaskRuntime
    from brain.router import BrainRouter
    from core.capabilities.factory import register_core_capabilities
    from memory.models import Base
    from tools.base import ToolRisk
    from tools.builtins.commands import RunCommandTool
    from tools.builtins.engineering import EngineeringApplyPatchTool,EngineeringProposePatchTool
    from tools.executor import ToolExecutor,ToolPolicy
    from tools.registry import ToolRegistry
    root=Path(tempfile.mkdtemp(prefix="aura-engineering-acceptance-"))
    source="def clamp(value, low, high):\n    if low > high:\n        raise ValueError('low exceeds high')\n    return min(max(value, low), high)\n"
    (root/"maths.py").write_text(source,encoding="utf-8")
    (root/"tests").mkdir()
    commands={"project_tests":{"argv":[sys.executable,"-m","pytest","-q"],"cwd":str(root)}}
    register_core_capabilities()
    executor=ToolExecutor(registry=ToolRegistry([
        EngineeringProposePatchTool([str(root)],[str(root)],llm=BrainRouter()),
        EngineeringApplyPatchTool([str(root)]),RunCommandTool(commands)]),
        policy=ToolPolicy(enabled=True,allow_all=True,auto_approve=frozenset({ToolRisk.SAFE,ToolRisk.SENSITIVE})))
    engine=create_engine(f"sqlite:///{root/'task.db'}")
    Base.metadata.create_all(engine);sessions=sessionmaker(bind=engine,expire_on_commit=False)
    evidence={"scratch_root":str(root),"real_model":True,"data_only":True,"production_files_modified":False,"started_at":time.time()}
    try:
        runtime=TaskRuntime(session_factory=sessions)
        task=prepare_engineering_job(runtime,executor,commands,str(root),["maths.py"],["tests/test_clamp.py"],
            "Write pytest tests for clamp covering below, within and above the interval, both endpoints, negative bounds, equal bounds, and reversed bounds raising ValueError. Import clamp from maths. Only tests, no subprocess, filesystem, network or mocks.","tests",600)
        evidence.update(task_id=task.task_id,prepared_status=task.status)
        runtime.resume_task(task.task_id)
        result=runtime.execute_compound_task(task.task_id,executor,interactive=True)
        approvals=[]
        for _ in range(2):
            if result.status!="WAITING":break
            confirmation=runtime.get_pending_confirmation_for_task(task.task_id)
            if confirmation.tool=="engineering.apply_patch":
                patch=json.loads(confirmation.arguments["patch_json"])
                assert len(patch["files"])==1 and patch["files"][0]["path"]=="tests/test_clamp.py"
                content=patch["files"][0]["content"]
                # This narrow reviewer is appropriate only for this owned smoke
                # fixture. Production approvals remain normal Console decisions.
                import ast
                tree=ast.parse(content)
                assert all(not isinstance(node,ast.Import) or all(alias.name=="pytest" for alias in node.names) for node in ast.walk(tree))
                assert all(not isinstance(node,ast.ImportFrom) or node.module in {"maths","pytest"} for node in ast.walk(tree))
                assert not any(isinstance(node,ast.Name) and node.id in {"open","exec","eval","__import__","compile","globals","getattr","setattr"} for node in ast.walk(tree))
                assert sum(isinstance(node,ast.Assert) for node in ast.walk(tree))>=4
                (root/"reviewed_patch.json").write_text(json.dumps(patch,indent=2),encoding="utf-8")
                evidence["reviewed_patch_sha256"]=hashlib.sha256(content.encode()).hexdigest()
            else:
                assert confirmation.tool=="run_command" and confirmation.arguments=={"name":"project_tests"}
            approvals.append(confirmation.tool)
            runtime.resolve_confirmation(task.task_id,"APPROVED",confirmation.confirmation_id)
            result=runtime.execute_compound_task(task.task_id,executor,interactive=True)
        evidence.update(status=result.status,approvals=approvals,
            steps=[{"tool":step.tool,"status":step.status,"result":step.result} for step in runtime.list_steps(task.task_id)])
        assert result.status=="COMPLETED"
        assert (root/"maths.py").read_text()==source
        restarted=TaskRuntime(session_factory=sessions)
        assert restarted.execute_compound_task(task.task_id,executor).status=="COMPLETED"
        evidence["restart_no_replay"]=True
        evidence["passed"]=True
    except Exception as error:
        evidence.update(passed=False,error_type=type(error).__name__,error=str(error)[:500])
    finally:
        engine.dispose();evidence["elapsed_seconds"]=round(time.time()-evidence["started_at"],2)
        (ROOT/"artifacts/engineering_live_acceptance.json").write_text(json.dumps(evidence,indent=2,default=str),encoding="utf-8")
    print(json.dumps({key:value for key,value in evidence.items() if key!="steps"},default=str))
    return 0 if evidence.get("passed") else 1


if __name__=="__main__":raise SystemExit(main())

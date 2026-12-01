"""Generated source is data; named commands and TaskRuntime remain execution authorities."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest


def engineering():
    path = Path(__file__).resolve().parents[1]/"tools/builtins/engineering.py"
    assert path.is_file(), "Scoped engineering patch tools are not implemented"
    spec = importlib.util.spec_from_file_location("aura_engineering_test_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def project(tmp_path):
    (tmp_path/"tests").mkdir()
    (tmp_path/"maths.py").write_text("def add(a, b):\n    return a + b\n")
    return tmp_path


def proposal(module, project, files):
    model = Mock()
    model.generate.return_value = json.dumps({"files": files})
    tool = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model)
    result = tool.execute(str(project), ["maths.py"], [item["path"] for item in files], "Add meaningful tests", "tests")
    assert result.ok
    return result.data["patch_json"], model


def test_model_can_only_propose_explicit_destinations_and_does_not_write(project):
    module = engineering()
    patch, model = proposal(module, project, [{"path": "tests/test_add.py", "content": "from maths import add\ndef test_add():\n    assert add(1, 2) == 3\n"}])
    assert not (project/"tests/test_add.py").exists()
    assert json.loads(patch)["files"][0]["expected_sha256"] is None
    assert "def add" in model.generate.call_args.args[0]
    assert model.generate.call_args.kwargs["context"]["data_only"] is True
    model.generate.return_value = '{"files":[{"path":"other.py","content":"pass"}]}'
    tool = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model)
    with pytest.raises(ValueError): tool.execute(str(project), ["maths.py"], ["tests/test_add.py"], "Write tests", "tests")


def test_apply_preserves_original_backup_and_refuses_a_stale_source(project):
    module = engineering()
    model = Mock(); model.generate.return_value = json.dumps({"files": [{"path":"maths.py","content":"def add(a, b):\n    return sum((a, b))\n"}]})
    propose = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model)
    patch = propose.execute(str(project), ["maths.py"], ["maths.py"], "Refactor without behavior changes", "refactor").data["patch_json"]
    apply = module.EngineeringApplyPatchTool([str(project)])
    original = (project/"maths.py").read_bytes()
    result = apply.execute(str(project), ["maths.py"], patch)
    assert result.ok
    assert (project/result.data["backups"]["maths.py"]).read_bytes() == original
    assert apply.verify(str(project), ["maths.py"], patch)
    (project/"maths.py").write_text("# An owner's newer edit\n")
    with pytest.raises(ValueError): apply.execute(str(project), ["maths.py"], patch)
    assert (project/"maths.py").read_text() == "# An owner's newer edit\n"


def test_noop_replay_never_overwrites_a_later_edit(project):
    module = engineering()
    patch, _ = proposal(module, project, [{"path":"tests/test_add.py", "content":"from maths import add\ndef test_add():\n    assert add(0, 0) == 0\n"}])
    tool = module.EngineeringApplyPatchTool([str(project)])
    first = tool.execute(str(project), ["tests/test_add.py"], patch)
    assert first.ok
    assert tool.execute(str(project), ["tests/test_add.py"], patch).data["already_applied"] is True
    (project/"tests/test_add.py").write_text("# A newer owner's test\n")
    with pytest.raises(ValueError): tool.execute(str(project), ["tests/test_add.py"], patch)


def test_paths_secrets_and_executable_plan_fields_are_refused(project):
    module = engineering(); model = Mock()
    tool = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model)
    with pytest.raises((PermissionError, ValueError)): tool.execute(str(project), ["../outside.py"], ["tests/test_add.py"], "Test", "tests")
    (project/"secret.py").write_text('auth_token = "private-token-not-for-the-model-123456"\n')
    with pytest.raises(ValueError): tool.execute(str(project), ["secret.py"], ["tests/test_add.py"], "Test", "tests")
    model.generate.assert_not_called()
    model.generate.return_value = '{"tool":"run_command","arguments":{"name":"untrusted"}}'
    with pytest.raises(ValueError): tool.execute(str(project), ["maths.py"], ["tests/test_add.py"], "Test", "tests")


def test_all_hashes_are_checked_before_any_file_changes(project):
    module = engineering()
    patch, _ = proposal(module, project, [
        {"path":"tests/test_one.py","content":"def test_one():\n    assert 1 == 1\n"},
        {"path":"tests/test_two.py","content":"def test_two():\n    assert 2 == 2\n"}])
    (project/"tests/test_two.py").write_text("# Owner created it meanwhile\n")
    with pytest.raises(ValueError): module.EngineeringApplyPatchTool([str(project)]).execute(str(project),
        ["tests/test_one.py", "tests/test_two.py"], patch)
    assert not (project/"tests/test_one.py").exists()


def test_invalid_python_and_widened_destination_scope_never_apply(project):
    module = engineering(); model = Mock()
    model.generate.return_value = '{"files":[{"path":"tests/test_add.py","content":"def invalid syntax"}]}'
    with pytest.raises(ValueError): module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model).execute(
        str(project), ["maths.py"], ["tests/test_add.py"], "Test", "tests")
    patch, _ = proposal(module, project, [{"path":"tests/test_add.py","content":"def test_valid():\n    assert True\n"}])
    with pytest.raises(ValueError): module.EngineeringApplyPatchTool([str(project)]).execute(str(project), ["other.py"], patch)


def test_test_only_write_grant_does_not_require_permission_to_write_project_root(project):
    module = engineering(); model = Mock()
    model.generate.return_value = json.dumps({"files":[{"path":"tests/test_scoped.py","content":"def test_scoped():\n    assert True\n"}]})
    patch = module.EngineeringProposePatchTool([str(project)], [str(project/"tests")], llm=model).execute(
        str(project), ["maths.py"], ["tests/test_scoped.py"], "Write tests", "tests").data["patch_json"]
    assert module.EngineeringApplyPatchTool([str(project/"tests")]).execute(str(project), ["tests/test_scoped.py"], patch).ok


def test_an_edit_during_generation_cannot_become_the_expected_original(project):
    module = engineering(); model = Mock()
    def generate(_prompt, **_kwargs):
        (project/"maths.py").write_text("# Owner edit while model is thinking\n")
        return json.dumps({"files":[{"path":"maths.py","content":"def add(a, b):\n    return a+b\n"}]})
    model.generate.side_effect = generate
    patch = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model).execute(
        str(project), ["maths.py"], ["maths.py"], "Refactor", "refactor").data["patch_json"]
    with pytest.raises(ValueError): module.EngineeringApplyPatchTool([str(project)]).execute(str(project), ["maths.py"], patch)


def test_partial_failure_returns_unknown_with_durable_backup_locations(project):
    module = engineering(); model = Mock()
    model.generate.return_value = json.dumps({"files":[{"path":"maths.py","content":"def add(a, b):\n    return a+b\n"}]})
    patch = module.EngineeringProposePatchTool([str(project)], [str(project)], llm=model).execute(
        str(project), ["maths.py"], ["maths.py"], "Refactor", "refactor").data["patch_json"]
    apply = module.EngineeringApplyPatchTool([str(project)])
    apply.writer.execute = Mock(side_effect=OSError("Disk fault during dispatch"))
    from core.capabilities.factory import register_core_capabilities
    from tools.executor import ToolExecutor, ToolPolicy
    from tools.registry import ToolRegistry
    register_core_capabilities()
    executor = ToolExecutor(registry=ToolRegistry([apply]), policy=ToolPolicy(enabled=True,allow_all=True),confirm=lambda *_: True)
    result = executor.execute(apply.name, {"project_root":str(project),"destinations":["maths.py"],"patch_json":patch})
    assert result.status == "UNKNOWN"
    assert result.data["backups"]["maths.py"].endswith(".backup")
    assert (project/result.data["backups"]["maths.py"]).is_file()


def test_data_only_contract_survives_router_and_fallback_retry():
    from brain.router import BrainRouter
    from brain.providers.fallback import FallbackProvider
    from brain.providers.errors import ProviderUnavailableError
    class TextProvider:
        provider_name = "text-only-fixture"
        calls = 0
        def generate(self, prompt):
            raise AssertionError("Unrestricted inference must never be called")
        def generate_data(self, prompt):
            self.calls += 1
            if self.calls == 1: raise ProviderUnavailableError("Transient data request")
            return "data result"
    provider = TextProvider()
    router = BrainRouter(provider=FallbackProvider([provider], "fixture"))
    assert router.generate_data("source payload") == "data result"
    assert provider.calls == 2


def test_prepared_engineering_job_runs_author_apply_and_named_tests_then_never_replays(project):
    import sys
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from agent import overnight_templates
    from agent.task_runtime import TaskRuntime
    from core.capabilities.factory import register_core_capabilities
    from memory.models import Base
    from tools.builtins.commands import RunCommandTool
    from tools.executor import ToolExecutor, ToolPolicy
    from tools.registry import ToolRegistry
    from tools.base import ToolRisk
    prepare = getattr(overnight_templates, "prepare_engineering_job", None)
    assert callable(prepare), "Engineering job compilation is not implemented"
    module = engineering(); model = Mock()
    model.generate.return_value = json.dumps({"files":[{"path":"tests/test_add.py","content":"from maths import add\ndef test_add():\n    assert add(1,2) == 3\n    assert add(-2,2) == 0\n"}]})
    register_core_capabilities()
    commands = {"project_tests":{"argv":[sys.executable,"-m","pytest","-q"],"cwd":str(project)}}
    executor = ToolExecutor(registry=ToolRegistry([
        module.EngineeringProposePatchTool([str(project)],[str(project)],llm=model),
        module.EngineeringApplyPatchTool([str(project)]),RunCommandTool(commands)]),
        policy=ToolPolicy(enabled=True,allow_all=True,auto_approve=frozenset({ToolRisk.SAFE,ToolRisk.SENSITIVE,ToolRisk.DANGEROUS})))
    engine = create_engine(f"sqlite:///{project/'job.db'}")
    Base.metadata.create_all(engine);sessions=sessionmaker(bind=engine,expire_on_commit=False)
    try:
        runtime=TaskRuntime(session_factory=sessions)
        task=prepare(runtime,executor,commands,str(project),["maths.py"],["tests/test_add.py"],"Write edge-case tests","tests",600)
        assert task.status == "PAUSED"
        assert "task_deadline_at" not in task.metadata, "A future overnight job must not expire while still prepared"
        assert model.generate.call_count == 0
        runtime.resume_task(task.task_id)
        result=runtime.execute_compound_task(task.task_id,executor,interactive=True)
        first_deadline=runtime.get_task(task.task_id).metadata["task_deadline_at"]
        # Existing TaskRuntime owns dangerous-step consent even under an
        # auto-approve executor. Review the concrete generated patch first.
        for _ in range(2):
            assert result.status == "WAITING"
            confirmation=runtime.get_pending_confirmation_for_task(task.task_id)
            assert confirmation.tool in {"engineering.apply_patch","run_command"}
            if confirmation.tool == "engineering.apply_patch":
                assert not (project/"tests/test_add.py").exists()
                assert json.loads(confirmation.arguments["patch_json"])["files"][0]["path"] == "tests/test_add.py"
            runtime.resolve_confirmation(task.task_id,"APPROVED",confirmation.confirmation_id)
            result=runtime.execute_compound_task(task.task_id,executor,interactive=True)
        assert result.status == "COMPLETED", result
        assert all(step.status == "COMPLETED" for step in runtime.list_steps(task.task_id))
        assert (project/"tests/test_add.py").is_file()
        assert "passed" in runtime.list_steps(task.task_id)[-1].result["output"]
        fresh=TaskRuntime(session_factory=sessions)
        assert fresh.execute_compound_task(task.task_id,executor).status == "COMPLETED"
        assert model.generate.call_count == 1
        assert fresh.get_task(task.task_id).metadata["task_deadline_at"]==first_deadline
    finally: engine.dispose()


def test_engineering_verification_commands_must_target_the_selected_project(project):
    from agent.overnight_templates import prepare_engineering_job
    module=engineering();model=Mock()
    from tools.builtins.commands import RunCommandTool
    from tools.executor import ToolExecutor,ToolPolicy
    from tools.registry import ToolRegistry
    commands={"project_tests":{"argv":["python","-m","pytest"],"cwd":str(project.parent)}}
    executor=ToolExecutor(registry=ToolRegistry([module.EngineeringProposePatchTool([str(project)],[str(project)],llm=model),
        module.EngineeringApplyPatchTool([str(project)]),RunCommandTool(commands)]),policy=ToolPolicy(enabled=True,allow_all=True))
    with pytest.raises(ValueError,match="working directory"):
        prepare_engineering_job(Mock(),executor,commands,str(project),["maths.py"],["tests/test_add.py"],"Write tests")
    model.generate.assert_not_called()

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from companion.daily import DailyBriefing
from companion.sentinel import TechSentinel
from core.ambient import AmbientController
from memory.models import Base
from agent.task_runtime import TaskRuntime
from agent.overnight_templates import prepare_template

@pytest.fixture
def sessions():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    engine.dispose()

@pytest.mark.asyncio
async def test_sentinel_persists_source_backed_results_and_partial_failures(sessions):
    def handler(request):
        if request.url.host == "hacker-news.firebaseio.com":
            return httpx.Response(200, json=[12] if "topstories" in request.url.path else {
                "id":12,"type":"story","title":"Source title","time":1})
        if request.url.host == "api.github.com":
            return httpx.Response(429)
        return httpx.Response(200, text='''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
            <id>http://arxiv.org/abs/2611.00001</id><title>A paper</title><published>2026-11-02T00:00:00Z</published>
            </entry></feed>''')
    config = SimpleNamespace(briefing_news_enabled=True)
    with sessions() as session:
        service = TechSentinel(session, DailyBriefing(config), transport=httpx.MockTransport(handler))
        result = await service.collect()
        assert result["sources"][0]["items"][0]["title"] == "Source title"
        assert result["sources"][1]["status"] == "unavailable"
        assert result["sources"][2]["items"][0]["url"].startswith("https://arxiv.org/abs/")
    with sessions() as fresh:
        recovered = TechSentinel(fresh, DailyBriefing(config)).latest()
        assert recovered == result

@pytest.mark.asyncio
async def test_sentinel_rejects_xml_entities(sessions):
    def handler(request):
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200,text='<!DOCTYPE foo [<!ENTITY x "boom">]><feed>&x;</feed>')
        return httpx.Response(503)
    with sessions() as session:
        result = await TechSentinel(session, DailyBriefing(SimpleNamespace(briefing_news_enabled=True)),
            transport=httpx.MockTransport(handler)).collect()
        assert all(x["status"] == "unavailable" for x in result["sources"] if x["source"]!='X recent AI posts')
        assert next(x for x in result["sources"] if x["source"]=='X recent AI posts')["status"]=='not_configured'
        assert "boom" not in json.dumps(result)

@pytest.mark.asyncio
async def test_pomodoro_uses_monotonic_clock_and_reports_unknown_metrics_honestly():
    now = [100.0]
    controller = AmbientController(SimpleNamespace(ambient_enabled=False), monotonic=lambda:now[0],
        metrics=lambda:{"cpu_percent":12.5,"gpu_percent":None})
    await controller.tick()
    assert controller.pomodoro(25)["pomodoro_remaining_seconds"] == 1500
    now[0] += 31
    assert controller.status()["pomodoro_remaining_seconds"] == 1469
    assert controller.status()["metrics"]["gpu_percent"] is None
    assert controller.pomodoro(0)["pomodoro_remaining_seconds"] == 0
    with pytest.raises(ValueError): controller.pomodoro(181)

def test_overlay_widgets_keep_premultiplied_alpha_and_transparent_center():
    from core.overlay import build_premultiplied_border_buffer, render_widget_text
    width,height=640,360
    baseline=build_premultiplied_border_buffer(width,height)
    result=render_widget_text(baseline,width,height,"CPU 12% | GPU n/a | 25:00")
    assert len(result)==width*height*4
    assert result != baseline
    for index in range(0,len(result),4):
        assert max(result[index:index+3]) <= result[index+3]
    center=(height//2*width+width//2)*4
    assert result[center:center+4] == bytes(4)

def test_template_prepares_durable_paused_steps_without_executing(sessions):
    runtime=TaskRuntime(session_factory=sessions)
    import sys
    from tools.builtins.commands import RunCommandTool
    from tools.executor import ToolExecutor, ToolPolicy
    from tools.registry import ToolRegistry
    tool=RunCommandTool(commands={"project_lint":{"argv":[sys.executable,"-c","print('lint fixture')"]},
        "project_tests":{"argv":[sys.executable,"-c","print('test fixture')"]}})
    executor=ToolExecutor(registry=ToolRegistry([tool]),policy=ToolPolicy(enabled=True,allow_all=True))
    task=prepare_template(runtime,executor,{"project_lint":{},"project_tests":{}},"lint_and_test",600)
    assert task.status == "PAUSED"
    assert task.metadata["budget_seconds"] == 600
    assert [x.tool for x in task.steps] == ["run_command","run_command"]
    assert task.steps[1].depends_on == [task.steps[0].step_id]

def test_template_refuses_unknown_commands_and_budgets(sessions):
    runtime=Mock(); executor=SimpleNamespace(check=lambda name:None)
    with pytest.raises(ValueError): prepare_template(runtime,executor,{},"lint_and_test")
    with pytest.raises(ValueError): prepare_template(runtime,executor,{},"invented")
    with pytest.raises(ValueError): prepare_template(runtime,executor,{},"benchmark",999999)
    runtime.create_task.assert_not_called()


@pytest.mark.asyncio
async def test_x_source_requires_explicit_opt_in_and_credential_never_crosses_hosts(sessions):
    from pydantic import SecretStr
    calls=[]
    def handler(request):
        calls.append(request)
        if request.url.host=='api.x.com':
            assert request.headers['Authorization']=='Bearer fixture-x-secret'
            return httpx.Response(200,json={'data':[{'id':'1234567890123456789','text':'Original AI announcement','created_at':'2026-11-03T00:00:00Z'}]})
        assert 'authorization' not in request.headers
        return httpx.Response(503)
    config=SimpleNamespace(briefing_news_enabled=False,sentinel_x_enabled=False,sentinel_x_bearer=SecretStr('fixture-x-secret'),sentinel_x_query='AI -is:retweet')
    with sessions() as session:
        service=TechSentinel(session,DailyBriefing(config),transport=httpx.MockTransport(handler))
        result=await service.collect()
        x_source=next((row for row in result['sources'] if row['source']=='X recent AI posts'),None)
        assert x_source is not None,'Optional X read-only source is not implemented'
        assert x_source['status']=='not_configured' and not any(call.url.host=='api.x.com' for call in calls)
        config.sentinel_x_enabled=True
        result=await service.collect();source=next(row for row in result['sources'] if row['source']=='X recent AI posts')
        assert source['items'][0]['url']=='https://x.com/i/web/status/1234567890123456789'
        assert 'fixture-x-secret' not in str(result)


def test_template_executes_named_processes_in_order_and_restart_never_replays(sessions, tmp_path):
    import sys
    from core.capabilities.factory import register_core_capabilities
    from tools.builtins.commands import RunCommandTool
    from tools.executor import ToolExecutor, ToolPolicy
    from tools.registry import ToolRegistry
    register_core_capabilities()
    script = tmp_path / "record.py"
    record = tmp_path / "order.txt"
    script.write_text("import sys\nwith open(sys.argv[1], 'a') as f: f.write(sys.argv[2] + '\\n')\nprint(sys.argv[2])\n")
    commands = {key: {"argv": [sys.executable, str(script), str(record), key], "cwd": str(tmp_path)}
                for key in ("project_lint", "project_tests")}
    executor = ToolExecutor(registry=ToolRegistry([RunCommandTool(commands)]),
        policy=ToolPolicy(enabled=True, allow_all=True),
        confirm=lambda tool, args: args.get("name") in commands)
    runtime = TaskRuntime(session_factory=sessions)
    task = prepare_template(runtime, executor, commands, "lint_and_test", 600)
    assert runtime.execute_compound_task(task.task_id, executor).status == "PAUSED"
    assert not record.exists()
    runtime.resume_task(task.task_id)
    completed = runtime.execute_compound_task(task.task_id, executor, interactive=True)
    assert completed.status == "WAITING"
    assert not record.exists()
    for _ in commands:
        confirmation = runtime.get_pending_confirmation_for_task(task.task_id)
        assert confirmation.arguments["name"] in commands
        runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation.confirmation_id)
        completed = runtime.execute_compound_task(task.task_id, executor, interactive=True)
    assert completed.status == "COMPLETED"
    assert record.read_text().splitlines() == ["project_lint", "project_tests"]
    fresh = TaskRuntime(session_factory=sessions)
    assert fresh.execute_compound_task(task.task_id, executor).status == "COMPLETED"
    assert record.read_text().splitlines() == ["project_lint", "project_tests"]

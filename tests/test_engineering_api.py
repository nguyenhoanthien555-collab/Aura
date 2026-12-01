from types import SimpleNamespace
from unittest.mock import Mock
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from memory.models import Base
from agent.task_runtime import TaskRuntime
from core.capabilities.factory import register_core_capabilities
from tools.builtins.engineering import EngineeringProposePatchTool,EngineeringApplyPatchTool
from tools.builtins.commands import RunCommandTool
from tools.builtins.hygiene import PlanFileOrganizationTool,ApplyFileOrganizationTool
from tools.executor import ToolExecutor,ToolPolicy
from tools.registry import ToolRegistry


def test_prepare_apis_authenticate_scope_and_never_start_execution(tmp_path,monkeypatch):
    from server.routes import overnight,agent
    from server import runtime as runtime_module,auth
    (tmp_path/'maths.py').write_text('def add(a,b):\n    return a+b\n')
    commands={'project_tests':{'argv':['python','-m','pytest'],'cwd':str(tmp_path)}}
    register_core_capabilities();model=Mock()
    executor=ToolExecutor(registry=ToolRegistry([EngineeringProposePatchTool([str(tmp_path)],[str(tmp_path)],llm=model),
        EngineeringApplyPatchTool([str(tmp_path)]),RunCommandTool(commands),PlanFileOrganizationTool([str(tmp_path)]),
        ApplyFileOrganizationTool([str(tmp_path)])]),policy=ToolPolicy(enabled=True,allow_all=True))
    engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine);runtime=TaskRuntime(session_factory=sessionmaker(bind=engine,expire_on_commit=False))
    monkeypatch.setattr(agent,'get_task_runtime',lambda:runtime)
    monkeypatch.setattr(overnight,'get_service',lambda:SimpleNamespace(executor=executor))
    monkeypatch.setattr(runtime_module,'get_runtime',lambda:SimpleNamespace(config={'tools':{'commands':commands}}))
    monkeypatch.setattr(auth.settings,'auth_token','fixture-engineering-auth')
    app=FastAPI();app.include_router(overnight.router)
    body={'project_root':str(tmp_path),'sources':['maths.py'],'destinations':['tests/test_add.py'],'objective':'Write tests'}
    try:
        with TestClient(app) as client:
            path='/api/agent/overnight/engineering/prepare'
            assert client.post(path,json=body).status_code==401
            headers={'Authorization':'Bearer fixture-engineering-auth'}
            response=client.post(path,json=body,headers=headers)
            assert response.status_code==200,response.text
            task=runtime.get_task(response.json()['task_id'])
            assert task.status=='PAUSED' and all(step.status=='PENDING' for step in runtime.list_steps(task.task_id))
            assert 'task_deadline_at' not in task.metadata
            assert client.post(path,json={**body,'sources':['../escape.py']},headers=headers).status_code==422
            assert client.post(path,json={**body,'project_root':str(tmp_path.parent)},headers=headers).status_code==403
            assert client.post(path,json={**body,'budget_seconds':0},headers=headers).status_code==422
            assert client.post(path,json={**body,'mode':'shell'},headers=headers).status_code==422
            response=client.post('/api/agent/overnight/file-hygiene/prepare',json={'directory':str(tmp_path)},headers=headers)
            assert response.status_code==200,response.text
            assert response.json()['status']=='PAUSED'
            model.generate.assert_not_called()
            assert not (tmp_path/'tests').exists()
    finally:engine.dispose()

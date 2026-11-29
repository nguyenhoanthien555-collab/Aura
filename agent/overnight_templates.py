"""Finite engineering recipes over the existing allowlisted command tool."""
import time
import uuid

TEMPLATES = {
    "test_and_coverage": {"title": "Run project tests and coverage", "commands": ["project_tests", "project_coverage"]},
    "lint_and_test": {"title": "Lint and test the project", "commands": ["project_lint", "project_tests"]},
    "benchmark": {"title": "Measure the configured project benchmark", "commands": ["project_benchmark"]},
}

def prepare_template(runtime, executor, configured_commands, template_id, budget_seconds=1800):
    if template_id not in TEMPLATES:
        raise ValueError("Unknown overnight template")
    if not 60 <= budget_seconds <= 43200:
        raise ValueError("Budget must be between 60 seconds and 12 hours")
    template = TEMPLATES[template_id]
    if executor.check("run_command"):
        raise ValueError("The configured command tool is unavailable")
    if any(key not in configured_commands for key in template["commands"]):
        raise ValueError("Configure each named project command before preparing this template")
    step_ids = ["step_" + uuid.uuid4().hex for _ in template["commands"]]
    steps = [{"step_id": step_ids[index], "depends_on": [step_ids[index - 1]] if index else [],
        "name": key, "tool": "run_command", "arguments": {"name": key},
        "side_effect": "mutating", "idempotent": False,
        "timeout_seconds": min(budget_seconds, 3600),
        "retry_policy": {"max_attempts": 1, "backoff": 0.0}}
        for index, key in enumerate(template["commands"])]
    task_id = "task_" + uuid.uuid4().hex
    steps = runtime.preflight_caller_steps(steps, executor, task_id=task_id)
    return runtime.create_task(goal=template["title"], task_id=task_id, steps=steps, initially_paused=True,
        execution_budget_seconds=budget_seconds,
        metadata={"overnight_template": template_id, "budget_seconds": budget_seconds})


def prepare_engineering_job(runtime, executor, configured_commands, project_root, sources,
                            destinations, objective, mode="tests", budget_seconds=1800):
    """Compile fixed tool steps. The model authors source data, never the executor plan."""
    if type(budget_seconds) is not int or not 60 <= budget_seconds <= 43200:
        raise ValueError("Budget must be between 60 seconds and 12 hours")
    commands = ["project_tests"]
    if mode == "optimize": commands.append("project_benchmark")
    elif mode == "tests" and "project_coverage" in configured_commands: commands.append("project_coverage")
    if any(name not in configured_commands for name in commands):
        raise ValueError("Configure project_tests and the mode's named verification commands first")
    for tool in ("engineering.propose_patch", "engineering.apply_patch", "run_command"):
        if executor.check(tool): raise ValueError("Scoped engineering tools are not available under current policy")
    proposer = executor.registry.get("engineering.propose_patch")
    root,_ = proposer.validate_request(project_root,sources,destinations,objective,mode)
    project_root = str(root)
    from pathlib import Path
    for name in commands:
        command=configured_commands[name]
        if not isinstance(command,dict) or not command.get('cwd') or Path(command['cwd']).resolve()!=root:
            raise ValueError("Each verification command's working directory must match the selected project root")
    step_ids = ["step_"+uuid.uuid4().hex for _ in range(2+len(commands))]
    specs = [
        {"tool":"engineering.propose_patch", "name":"author_patch", "arguments":{
            "project_root":project_root,"sources":sources,"destinations":destinations,"objective":objective,"mode":mode},
            "side_effect":"READ_ONLY","idempotent":True,"timeout_seconds":min(180,budget_seconds)},
        {"tool":"engineering.apply_patch", "name":"apply_patch", "arguments":{
            "project_root":project_root,"destinations":destinations,"patch_json":"${"+step_ids[0]+".patch_json}"},
            "side_effect":"NON_IDEMPOTENT","idempotent":False,"timeout_seconds":min(60,budget_seconds)},
        *[{"tool":"run_command","name":name,"arguments":{"name":name},
            "side_effect":"NON_IDEMPOTENT","idempotent":False,"timeout_seconds":min(3600,budget_seconds)} for name in commands],
    ]
    for index,step in enumerate(specs):
        step.update(step_id=step_ids[index],depends_on=[step_ids[index-1]] if index else [],
            retry_policy={"max_attempts":1,"backoff":0.0})
    task_id="task_"+uuid.uuid4().hex
    steps=runtime.preflight_caller_steps(specs,executor,task_id=task_id)
    return runtime.create_task(goal=f"Engineering {mode}: {objective}"[:2000],task_id=task_id,steps=steps,
        initially_paused=True,execution_budget_seconds=budget_seconds,
        metadata={"overnight_template":"engineering","engineering_mode":mode,
            "project_root":project_root,"destinations":destinations,"budget_seconds":budget_seconds})


def prepare_file_hygiene_job(runtime,executor,directory,budget_seconds=600):
    """Schedule a fresh preview and exact reviewed moves in the existing task engine."""
    from tools.builtins.hygiene import _root
    if type(budget_seconds) is not int or not 60<=budget_seconds<=43200:raise ValueError('Invalid hygiene budget')
    for name in ('desktop.plan_file_organization','desktop.apply_file_organization'):
        if executor.check(name):raise ValueError('Scoped file organization tools are unavailable')
    planner=executor.registry.get('desktop.plan_file_organization')
    writer=executor.registry.get('desktop.apply_file_organization')
    root=_root(directory,planner.roots);_root(directory,writer.roots)
    first,second=('step_'+uuid.uuid4().hex for _ in range(2));task_id='task_'+uuid.uuid4().hex
    steps=[{'step_id':first,'name':'Preview file organization','tool':planner.name,'arguments':{'directory':str(root)},
        'depends_on':[],'side_effect':'READ_ONLY','idempotent':True,'timeout_seconds':60,'retry_policy':{'max_attempts':1,'backoff':0}},
        {'step_id':second,'name':'Apply reviewed organization','tool':writer.name,'arguments':{'directory':str(root),'plan_json':'${'+first+'.plan_json}'},
        'depends_on':[first],'side_effect':'NON_IDEMPOTENT','idempotent':False,'timeout_seconds':120,'retry_policy':{'max_attempts':1,'backoff':0}}]
    steps=runtime.preflight_caller_steps(steps,executor,task_id=task_id)
    return runtime.create_task(goal='Review and organize files in '+str(root),task_id=task_id,steps=steps,initially_paused=True,
        execution_budget_seconds=budget_seconds,metadata={'overnight_template':'file_hygiene','directory':str(root),'budget_seconds':budget_seconds})

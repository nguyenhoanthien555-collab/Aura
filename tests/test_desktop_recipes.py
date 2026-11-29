"""Workflow recipes reuse the desktop session; file hygiene never overwrites data."""
import json
from importlib import util
from pathlib import Path
import pytest


def hygiene():
    assert util.find_spec('tools.builtins.hygiene') is not None,'Reviewed file organization tools are missing'
    from tools.builtins import hygiene
    return hygiene


def test_hygiene_plan_only_then_move_restore_and_no_replay(tmp_path):
    module=hygiene();(tmp_path/'photo.png').write_bytes(b'image');(tmp_path/'notes.pdf').write_bytes(b'pdf')
    (tmp_path/'.secret').write_bytes(b'private');(tmp_path/'unclassified.xyz').write_bytes(b'keep')
    plan=module.PlanFileOrganizationTool([str(tmp_path)]).execute(str(tmp_path))
    assert len(plan.data['files'])==2 and (tmp_path/'photo.png').exists()
    apply=module.ApplyFileOrganizationTool([str(tmp_path)])
    result=apply.execute(str(tmp_path),plan.data['plan_json'])
    assert result.ok and (tmp_path/'Images/photo.png').read_bytes()==b'image'
    assert (tmp_path/'.secret').exists() and (tmp_path/'unclassified.xyz').exists()
    assert apply.execute(str(tmp_path),plan.data['plan_json']).data['already_applied']
    restore=module.RestoreFileOrganizationTool([str(tmp_path)])
    assert restore.execute(str(tmp_path),result.data['manifest']).ok
    assert (tmp_path/'photo.png').read_bytes()==b'image' and (tmp_path/'notes.pdf').read_bytes()==b'pdf'


def test_stale_source_collision_and_escape_are_all_checked_before_moves(tmp_path):
    module=hygiene();(tmp_path/'a.pdf').write_bytes(b'a');(tmp_path/'b.pdf').write_bytes(b'b')
    planner=module.PlanFileOrganizationTool([str(tmp_path)]);apply=module.ApplyFileOrganizationTool([str(tmp_path)])
    plan=planner.execute(str(tmp_path)).data['plan_json']
    (tmp_path/'b.pdf').write_bytes(b'owner edit')
    with pytest.raises(ValueError):apply.execute(str(tmp_path),plan)
    assert (tmp_path/'a.pdf').exists()
    plan=planner.execute(str(tmp_path)).data['plan_json'];(tmp_path/'Documents').mkdir();(tmp_path/'Documents/b.pdf').write_bytes(b'existing')
    with pytest.raises(ValueError):apply.execute(str(tmp_path),plan)
    assert (tmp_path/'a.pdf').exists() and (tmp_path/'Documents/b.pdf').read_bytes()==b'existing'
    raw=json.loads(plan);raw['files'][0]['destination']='../escape.pdf'
    with pytest.raises(ValueError):apply.execute(str(tmp_path),json.dumps(raw))


def test_desktop_recipes_are_goals_for_existing_session_not_executable_model_plans():
    from agent import desktop_session
    recipes=getattr(desktop_session,'DESKTOP_RECIPES',None)
    assert recipes and {'pair_programmer','browser_research','file_hygiene'} <= set(recipes)
    for recipe in recipes.values():
        assert isinstance(recipe['goal'],str) and 'steps' not in recipe

"""Fake provider contract checks, not live Windows acceptance."""
import json
import io
from unittest.mock import Mock

import pytest

from brain.native_fc import ModelTurn, extract_turn, tool_call_message
from agent.safety_gate import SafetyEvaluation, SafetyVerdict, RiskCategory
from tests.test_desktop_session import setup, start
from tools.executor import ToolPolicy
from urllib.error import HTTPError


def signed_turn():
    return extract_turn({'tool_calls':[{'id':'signed-call','type':'function',
        'function':{'name':'click_mouse','arguments':'{ "x": 500, "y": 500 }'},
        'extra_content':{'google':{'thought_signature':'opaque-test-signature'}}}]})


def assert_native_history(service):
    assistant = next(m for m in service._run.messages if m.get('tool_calls'))
    call = assistant['tool_calls'][0]
    assert call['function']['arguments'] == '{ "x": 500, "y": 500 }'
    assert call['extra_content']['google']['thought_signature'] == 'opaque-test-signature'
    assert call['id'] == 'signed-call'
    return call


@pytest.mark.parametrize('gate', ['normal', 'safety_confirmation', 'executor_confirmation', 'safety_block'])
def test_original_signed_call_is_preserved_through_dispatch_and_consent(setup, monkeypatch, gate):
    setup.model.generate_with_tools.return_value = signed_turn()
    if gate == 'executor_confirmation':
        setup.executor.policy = ToolPolicy(enabled=True, allow_all=True, auto_approve=frozenset())
        monkeypatch.setattr('server.tool_consent.get_consent_store', lambda: Mock(is_approved=lambda _:False))
    run_id = start(setup)
    if gate in ('safety_confirmation', 'safety_block'):
        setup.service._runtime.safety_gate.evaluate_desktop_action = Mock(return_value=SafetyEvaluation(
            verdict=SafetyVerdict.REQUIRE_CONFIRMATION if gate == 'safety_confirmation' else SafetyVerdict.BLOCK,
            category=RiskCategory.DESTRUCTIVE_ACTION, reason='Test safety gate'))
    view = setup.service.advance(run_id)['run']
    assert_native_history(setup.service)
    if gate in ('safety_confirmation', 'executor_confirmation'):
        assert not setup.click.calls
        setup.service.confirm(run_id, True)
        assert_native_history(setup.service)
    assert setup.click.calls == ([] if gate == 'safety_block' else [(50, 30)])
    # A second provider request must retain the original metadata and arguments.
    setup.model.generate_with_tools.return_value = ModelTurn(text='Done')
    setup.service.advance(run_id)
    messages = setup.model.generate_with_tools.call_args.args[1]
    echoed = next(m['tool_calls'][0] for m in messages if m.get('tool_calls'))
    assert echoed['extra_content']['google']['thought_signature'] == 'opaque-test-signature'
    assert json.loads(echoed['function']['arguments']) == {'x':500,'y':500}


def test_focus_refusal_keeps_the_requested_call_paired_with_its_result(setup, monkeypatch):
    setup.model.generate_with_tools.return_value = signed_turn()
    run_id = start(setup)
    monkeypatch.setattr('agent.computer_use_runtime.ForegroundAssertion.assert_focus_matches',
                        lambda *_:(False,'controlled focus change'))
    setup.service.advance(run_id)
    call = assert_native_history(setup.service)
    result = next(m for m in setup.service._run.messages if m.get('role') == 'tool')
    assert result['tool_call_id'] == call['id'] and 'FOCUS_STOLEN' in result['content']
    assert not setup.click.calls


def test_wire_serialization_never_invents_or_accepts_mismatched_signature():
    call = signed_turn().tool_calls[0]
    call.raw['function']['name'] = 'other_tool'
    serialized = tool_call_message(call)
    assert 'extra_content' not in serialized
    assert json.loads(serialized['function']['arguments']) == {'x':500,'y':500}


@pytest.mark.parametrize('level', ['low', ''])
def test_gemini_native_tools_honor_configured_thinking_level(monkeypatch, level):
    from brain.providers.gemini import GeminiProvider
    monkeypatch.setenv('GEMINI_API_KEY', 'test-only-key')
    provider = GeminiProvider.__new__(GeminiProvider)
    provider.model = 'unit-model'
    provider.temperature = .7
    provider.max_output_tokens = 768
    provider.thinking_level = level
    requests = []
    def respond(request, **kwargs):
        requests.append(json.loads(request.data))
        return io.BytesIO(b'{"choices":[{"message":{"content":"Done"}}]}')
    monkeypatch.setattr('urllib.request.urlopen', respond)
    provider.generate_with_tools('system', [{'role':'user','content':'test'}], [])
    assert requests[0].get('reasoning_effort') == (level or None)
    assert requests[0]['model'] == 'unit-model'


@pytest.mark.parametrize('status,category', [(429,'quota_or_rate_limit'),(400,'provider_rejected_request'),(503,'provider_unavailable')])
def test_live_model_failure_exposes_only_sanitized_category(setup, status, category):
    setup.model.generate_with_tools.side_effect = HTTPError('https://private.invalid?key=secret', status, 'secret body', {}, None)
    run_id = start(setup)
    view = setup.service.advance(run_id)['run']
    assert view['model_error'] == {'error':category,'http_status':status}
    assert 'secret' not in json.dumps(view['model_error'])
    assert not setup.click.calls and view['status'] == 'failed'


def test_host_scratch_admission_runs_before_journal_marker_and_input(setup):
    from agent.desktop_session import DesktopSessionService
    admission = Mock(side_effect=PermissionError('Outside scratch windows'))
    service = DesktopSessionService(setup.service._factory, dispatch_admission=admission)
    run_id = service.start('Scratch click',auto_run=False)['run_id']
    view = service.advance(run_id)['run']
    admission.assert_called_once_with('click_mouse',{'x':50,'y':30})
    assert view['status']=='failed' and not view['dispatch_inflight']
    assert not setup.click.calls and view['last_action'] is None
    service.close()


def test_fault_server_kill_guard_rejects_other_processes(tmp_path):
    from scripts.verify_phase18_faults_live import owned_child_cmdline
    folder=tmp_path/'specific-test'
    assert owned_child_cmdline(['python','scripts/verify_phase18_faults_live.py','--child',str(folder.resolve())],folder)
    assert not owned_child_cmdline(['python','-m','server.main'],folder)
    assert not owned_child_cmdline(['python','scripts/verify_phase18_faults_live.py','--child',str(tmp_path.resolve())],folder)


def test_desktop_mouse_catalog_matches_normalized_runtime_coordinates(setup):
    setup.service.advance(start(setup))
    offered=setup.model.generate_with_tools.call_args.args[2][0]['function']['parameters']['properties']
    assert offered['x']['minimum']==0 and offered['x']['maximum']==1000
    assert 'Normalized' in offered['x']['description']
    assert setup.click.calls==[(50,30)]


def test_preparation_never_closes_user_documents_or_other_apps():
    from scripts.phase18_desktop_fixture import owned_save_dialog
    assert owned_save_dialog('notepad.exe','AURA18-test - Notepad','#32770')
    assert not owned_save_dialog('notepad.exe','Private user notes - Notepad','#32770')
    assert not owned_save_dialog('other.exe','AURA18-test','#32770')
    assert not owned_save_dialog('notepad.exe','AURA18-test','Notepad')


def test_acceptance_consent_reuse_cannot_target_deployment_or_other_directories(tmp_path, monkeypatch):
    from scripts import verify_phase18_desktop_live as harness
    monkeypatch.setattr(harness, 'ROOT', tmp_path)
    folder = tmp_path/'artifacts/phase18_live/new'
    prior = tmp_path/'artifacts/phase18_live/prior/data'
    prior.mkdir(parents=True)
    assert harness.acceptance_data_path('', folder) == folder/'data'
    assert harness.acceptance_data_path(str(prior), folder) == prior.resolve()
    for candidate in (tmp_path/'data', prior.parent, prior/'missing'):
        with pytest.raises(ValueError):
            harness.acceptance_data_path(str(candidate), folder)

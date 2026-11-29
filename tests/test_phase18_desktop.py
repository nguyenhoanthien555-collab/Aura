"""Phase 18 software contracts. Fake models/screens/input are not live acceptance."""
import base64
import io
import json
import threading
import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from agent.desktop_connection import DesktopConnection
from agent.desktop_session import DesktopSessionService, DesktopBusyError, DesktopUnavailableError
from agent.cognitive.workflow_journal import WorkflowJournal
from brain.native_fc import ModelTurn, ToolCallRequest
from tests.test_desktop_session import setup, start, click_turn


@pytest.fixture
def connection(setup, monkeypatch):
    from server.config import settings
    monkeypatch.setattr(settings, "auth_token", "test-phase18-token")
    monkeypatch.setattr("agent.desktop_connection.interactive_windows", lambda: True)
    monkeypatch.setenv("GEMINI_API_KEY", "test-phase18-key")
    monkeypatch.setattr("agent.desktop_connection.secrets.choice", lambda _: "3")
    setup.server.config["llm"] = {"task_models": {"vision": "gemini"}, "gemini_model": "unit-model"}
    model = Mock(model="unit-model")
    model.generate_with_tools.return_value = ModelTurn(tool_calls=(ToolCallRequest(
        call_id="probe", name="report_visual_marker", arguments={"marker": "333333"}),))
    factory = Mock(return_value=model)
    result = DesktopConnection(setup.server, candidate_factory=factory)
    return SimpleNamespace(control=result, factory=factory, model=model, setup=setup)


def test_readiness_does_not_call_model_or_capture(connection):
    result = connection.control.readiness()
    assert result["blocked"] == ["probe_verified"]
    connection.factory.assert_not_called()
    connection.setup.capture.capture.assert_not_called()


def test_verified_keyless_cli_vision_uses_same_desktop_gate(connection):
    connection.setup.server.config['llm']['task_models']['vision']='antigravity'
    result=connection.control.probe()
    assert result['ok'] is True
    assert connection.control.readiness()['ready'] is True
    assert connection.control.require_verified() is connection.model
    connection.setup.capture.capture.assert_not_called()


def test_probe_sends_real_encoded_synthetic_image_and_native_schema(connection):
    result = connection.control.probe()
    assert result["ok"] is True and result["physical_acceptance"] is False
    call = connection.model.generate_with_tools.call_args.args
    url = call[1][0]["content"][1]["image_url"]["url"]
    image = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
    assert image.size == (640, 240)
    assert "333333" not in call[0] + call[1][0]["content"][0]["text"]
    assert call[2][0]["function"]["name"] == "report_visual_marker"
    assert connection.control.readiness()["ready"] is True
    assert connection.control.require_verified() is connection.model
    assert not connection.setup.click.calls
    connection.setup.capture.capture.assert_not_called()


@pytest.mark.parametrize("turn", [ModelTurn(text="333333"), ModelTurn(),
    ModelTurn(tool_calls=(ToolCallRequest("x", "click_mouse", {"marker": "333333"}),)),
    ModelTurn(tool_calls=(ToolCallRequest("x", "report_visual_marker", {"marker": "wrong"}),)),
    {"type": "message", "content": "333333"}])
def test_bad_vision_or_tool_contract_does_not_verify(connection, turn):
    connection.model.generate_with_tools.return_value = turn
    assert connection.control.probe()["ok"] is False
    with pytest.raises(DesktopUnavailableError):
        connection.control.require_verified()


@pytest.mark.parametrize("change", ["model", "credential", "endpoint", "provider"])
def test_probe_invalidates_on_configuration_changes(connection, monkeypatch, change):
    assert connection.control.probe()["ok"]
    if change == "model":
        connection.setup.server.config["llm"]["gemini_model"] = "other-model"
    elif change == "credential":
        monkeypatch.setenv("GEMINI_API_KEY", "replacement")
    elif change == "endpoint":
        monkeypatch.setenv("GEMINI_BASE_URL", "https://different.invalid")
    else:
        connection.setup.server.config["llm"]["task_models"]["vision"] = "chatgpt_web"
    with pytest.raises(DesktopUnavailableError):
        connection.control.require_verified()


def test_web_bridge_is_never_probed(connection):
    connection.setup.server.config["llm"]["task_models"]["vision"] = "chatgpt_web"
    with pytest.raises(DesktopUnavailableError):
        connection.control.probe()
    connection.factory.assert_not_called()


@pytest.mark.parametrize('code,category', [(401, 'authentication'), (403, 'authentication'),
    (429, 'quota_or_rate_limit'), (404, 'model_or_endpoint_not_found'),
    (400, 'provider_rejected_request'), (503, 'provider_unavailable')])
def test_probe_classifies_http_errors_without_echoing_secret_bodies(connection, code, category):
    from urllib.error import HTTPError
    connection.model.generate_with_tools.side_effect = HTTPError('https://private.invalid?key=secret', code,
        'body contains secret', {}, None)
    result = connection.control.probe()
    assert result['error'] == category and result['http_status'] == code
    assert 'secret' not in json.dumps(result) and 'private.invalid' not in json.dumps(result)
    assert connection.control.readiness()['checks']['probe_verified'] is False


def test_probe_timeout_and_model_selection_are_effective(connection):
    connection.model.generate_with_tools.side_effect = TimeoutError('secret timeout details')
    assert connection.control.probe()['error'] == 'timeout'
    assert connection.model.model == 'unit-model'


def test_configuration_change_during_probe_cannot_pin_old_candidate(connection, monkeypatch):
    def response(*_):
        monkeypatch.setenv('GEMINI_API_KEY', 'changed-during-request')
        return ModelTurn(tool_calls=(ToolCallRequest('p', 'report_visual_marker', {'marker': '333333'}),))
    connection.model.generate_with_tools.side_effect = response
    assert connection.control.probe()['error'] == 'configuration_changed_during_probe'
    with pytest.raises(DesktopUnavailableError):
        connection.control.require_verified()


@pytest.mark.parametrize("flag", ["capture_screen", "send_screen_to_cloud", "enabled"])
def test_revoked_capture_cloud_permission_blocks_dispatch(setup, flag):
    def model(*_):
        setup.server.config["vision"][flag] = False
        return click_turn()
    setup.model.generate_with_tools.side_effect = model
    run_id = start(setup)
    assert setup.service.advance(run_id)["run"]["status"] == "failed"
    assert not setup.click.calls


def test_model_guard_prevents_image_request_when_cloud_revoked(setup):
    run_id = start(setup)
    setup.server.config["vision"]["send_screen_to_cloud"] = False
    assert setup.service.advance(run_id)["run"]["status"] == "failed"
    setup.model.generate_with_tools.assert_not_called()


def test_executor_permission_uses_bound_confirmation_without_widening_policy(setup, monkeypatch):
    from tools.executor import ToolPolicy
    monkeypatch.setattr('server.tool_consent.get_consent_store', lambda: SimpleNamespace(
        is_approved=lambda _: False, approve=lambda _: None))
    setup.executor.policy = ToolPolicy(enabled=True, allow_all=True, auto_approve=frozenset())
    run_id = start(setup)
    paused = setup.service.advance(run_id)
    assert paused['run']['status'] == 'paused_confirmation'
    assert paused['run']['confirmation']['category'] == 'tool_permission'
    assert not setup.click.calls
    approved = setup.service.confirm(run_id, True)
    assert approved['run']['status'] == 'running'
    assert setup.click.calls == [(50, 30)]
    assert setup.executor.policy.auto_approve == frozenset()


@pytest.fixture
def journal_service(setup, tmp_path):
    journal = WorkflowJournal(str(tmp_path / "desktop"))
    observer = Mock(return_value={"width": 100, "height": 60, "sha256": "local-frame"})
    service = DesktopSessionService(setup.service._factory, journal=journal, observer=observer)
    yield SimpleNamespace(service=service, journal=journal, setup=setup, observer=observer)
    service.close()


def test_idempotency_retries_and_conflict(journal_service):
    service = journal_service.service
    request_id = str(uuid.uuid4())
    first = service.start("Click center", auto_run=False, client_request_id=request_id)
    assert service.start("Click center", auto_run=False, client_request_id=request_id)["run_id"] == first["run_id"]
    with pytest.raises(DesktopBusyError):
        service.start("Different goal", auto_run=False, client_request_id=request_id)
    assert not journal_service.setup.click.calls


def test_restart_reports_unknown_and_duplicate_start_never_replays(journal_service):
    service, journal = journal_service.service, journal_service.journal
    request_id = str(uuid.uuid4())
    old = service.start("Click center", auto_run=False, client_request_id=request_id)
    never = Mock(side_effect=AssertionError("Restart must not create a runtime"))
    restarted = DesktopSessionService(never, journal=journal, observer=journal_service.observer)
    status = restarted.current()["run"]
    assert status["run_id"] == old["run_id"]
    assert status["status"] == "interrupted_unknown" and status["confirmation"] is None
    assert restarted.start("Click center", auto_run=False, client_request_id=request_id)["run_id"] == old["run_id"]
    result = restarted.reconcile(old["run_id"])
    assert result["reconciliation"]["actions_replayed"] == 0
    assert result["reconciliation"]["goal_verified"] is False
    never.assert_not_called()
    assert not journal_service.setup.click.calls


def test_journal_failure_before_dispatch_prevents_input(journal_service, monkeypatch):
    service, journal = journal_service.service, journal_service.journal
    run_id = service.start("Click center", auto_run=False)["run_id"]
    monkeypatch.setattr(journal, "save_snapshot", Mock(side_effect=OSError("disk unavailable")))
    result = service.advance(run_id)
    assert result["run"]["status"] == "failed" and result["run"]["journal_error"]
    assert not journal_service.setup.click.calls
    with pytest.raises(DesktopUnavailableError):
        service.start("Another goal", auto_run=False)


def test_dispatch_marker_is_saved_before_executor_and_no_raw_arguments(journal_service, monkeypatch):
    setup, journal, service = journal_service.setup, journal_service.journal, journal_service.service
    run_id = service.start("Click center", auto_run=False)["run_id"]
    original = setup.executor.execute
    def inspect(*args, **kwargs):
        saved = journal.load_snapshot(run_id).metadata["desktop_session"]["view"]
        assert saved["dispatch_inflight"] is True
        assert saved["last_action"]["tool"] == "click_mouse"
        return original(*args, **kwargs)
    monkeypatch.setattr(setup.executor, "execute", inspect)
    service.advance(run_id)
    raw = json.dumps(journal.load_snapshot(run_id).to_dict())
    assert "screenshot" not in raw and "image_url" not in raw and '"arguments"' not in raw
    assert service.status(run_id)["dispatch_inflight"] is False


def test_corrupt_journal_is_not_silently_treated_as_empty(tmp_path):
    (tmp_path / "wf_invalid.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(DesktopUnavailableError):
        DesktopSessionService(Mock(), journal=WorkflowJournal(str(tmp_path)))


@pytest.mark.parametrize('field,value', [('goal_verified', 'true'), ('status', 'invented'),
                                        ('dispatch_inflight', 1), ('rounds', -1)])
def test_malformed_saved_status_cannot_claim_completion(journal_service, field, value):
    run_id = journal_service.service.start('Schema test', auto_run=False)['run_id']
    record = journal_service.journal.load_snapshot(run_id)
    record.metadata['desktop_session']['view'][field] = value
    journal_service.journal.save_snapshot(record)
    with pytest.raises(DesktopUnavailableError):
        DesktopSessionService(Mock(), journal=journal_service.journal)


def test_restart_invalidates_pending_confirmation(journal_service):
    from agent.safety_gate import SafetyEvaluation, SafetyVerdict, RiskCategory
    service = journal_service.service
    run_id = service.start('Fake action waiting for confirmation', auto_run=False)['run_id']
    service._runtime.safety_gate.evaluate_desktop_action = Mock(return_value=SafetyEvaluation(
        verdict=SafetyVerdict.REQUIRE_CONFIRMATION, category=RiskCategory.DESTRUCTIVE_ACTION, reason='Fake pause'))
    assert service.advance(run_id)['run']['status'] == 'paused_confirmation'
    restarted = DesktopSessionService(Mock(), journal=journal_service.journal)
    assert restarted.status(run_id)['confirmation'] is None
    with pytest.raises(KeyError):
        restarted.confirm(run_id, True)
    assert not journal_service.setup.click.calls


def test_only_registered_true_verifier_can_settle_interrupted_goal(journal_service):
    service = journal_service.service
    run_id = service.start('Controlled postcondition test', auto_run=False)['run_id']
    restarted = DesktopSessionService(Mock(), journal=journal_service.journal,
        observer=lambda: {'sha256': 'trusted-current-frame'}, completion_verifier=lambda *_: True)
    result = restarted.reconcile(run_id)
    assert result['reconciliation']['actions_replayed'] == 0
    assert result['run']['goal_verified'] is True
    assert result['run']['status'] == 'completed'
    assert journal_service.journal.load_snapshot(run_id).metadata['desktop_session']['view']['goal_verified'] is True


def test_cancel_while_model_busy_reports_busy_until_driver_exits(journal_service):
    entered, release = threading.Event(), threading.Event()
    def model(*_):
        entered.set()
        assert release.wait(3)
        return click_turn()
    journal_service.setup.model.generate_with_tools.side_effect = model
    run_id = journal_service.service.start("Click center")["run_id"]
    try:
        assert entered.wait(3)
        status = journal_service.service.cancel(run_id)
        assert status["status"] == "cancelled" and status["driver_busy"] is True
    finally:
        release.set()
        journal_service.service._worker.join(3)
    assert journal_service.service.status(run_id)["driver_busy"] is False
    assert not journal_service.setup.click.calls


@pytest.mark.parametrize('mode,exit_code,effect_exists', [('before', 72, False), ('after', 73, True)])
def test_actual_process_crash_before_and_after_fake_effect_never_replays(tmp_path, mode, exit_code, effect_exists):
    import subprocess
    import sys
    request_id = str(uuid.uuid4())
    child = subprocess.run([sys.executable, 'tests/phase18_crash_worker.py', str(tmp_path), mode, request_id],
                           capture_output=True, text=True, timeout=20)
    assert child.returncode == exit_code
    assert (tmp_path / 'effect.txt').exists() is effect_exists
    never = Mock(side_effect=AssertionError('No runtime may be recreated by recovery'))
    service = DesktopSessionService(never, journal=WorkflowJournal(str(tmp_path / 'journal')),
        observer=lambda: {'sha256': 'fresh-observation'})
    view = service.current()['run']
    assert view['status'] == 'interrupted_unknown' and view['dispatch_inflight']
    repeated = service.start('Fake click crash acceptance', auto_run=False, client_request_id=request_id)
    assert repeated['run_id'] == view['run_id']
    service.reconcile(view['run_id'])
    never.assert_not_called()
    if effect_exists:
        assert (tmp_path / 'effect.txt').read_text(encoding='utf-8') == 'exactly one fake external effect'

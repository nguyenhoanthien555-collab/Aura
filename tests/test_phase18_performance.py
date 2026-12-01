"""Numeric telemetry and safety regressions; fake pixels/models/input only."""
import base64
import io
import json
import threading
from unittest.mock import Mock
from urllib.error import URLError

import pytest
from PIL import Image

from agent.computer_use_runtime import RunPerformance
from agent.desktop_session import DesktopBusyError, DesktopSessionService
from agent.cognitive.workflow_journal import WorkflowJournal
from brain.native_fc import ModelTurn
from brain.providers.errors import ProviderUnavailableError, CapabilityUnavailableError
from tests.test_desktop_session import setup, start, pause, click_turn
from tests.test_phase18_desktop import connection
from tools.base import ToolResult
from tools.outcome import ToolStatus
from vision.capture import Frame
from scripts.verify_phase18_desktop_live import safe_run, form_received, summarize


def test_numeric_telemetry_tracks_active_time_errors_and_confirmation(monkeypatch):
    clock = [1.0]
    monkeypatch.setattr('agent.computer_use_runtime.time.perf_counter', lambda: clock[0])
    performance = RunPerformance()
    with performance.measure('model'):
        clock[0] += .25
        snapshot = performance.snapshot()
        assert snapshot['phase'] == 'model'
        assert snapshot['stages']['model']['active_ms'] == 250
    with pytest.raises(ValueError), performance.measure('capture'):
        clock[0] += .125
        raise ValueError('secret must not be recorded')
    performance.wait_for_confirmation()
    clock[0] += 2
    assert performance.snapshot()['phase'] == 'confirmation_wait'
    performance.end_confirmation_wait()
    snapshot = performance.snapshot()
    assert snapshot['stages']['model']['total_ms'] == 250
    assert snapshot['stages']['capture']['errors'] == 1
    assert snapshot['stages']['confirmation_wait']['total_ms'] == 2000
    assert 'secret' not in json.dumps(snapshot)


def test_status_exposes_live_model_phase_and_cancel_preserves_duration(setup):
    entered, release = threading.Event(), threading.Event()
    def model(*_):
        entered.set()
        assert release.wait(3)
        return click_turn()
    setup.model.generate_with_tools.side_effect = model
    run_id = setup.service.start('Click center', auto_run=True)['run_id']
    try:
        assert entered.wait(3)
        view = setup.service.status(run_id)
        assert view['performance']['phase'] == 'model'
        assert view['performance']['stages']['capture']['count'] == 2
        setup.service.cancel(run_id)
        assert setup.service.status(run_id)['driver_busy']
    finally:
        release.set()
        setup.service._worker.join(3)
    view = setup.service.status(run_id)
    assert not view['driver_busy'] and view['status'] == 'cancelled'
    assert view['performance']['stages']['model']['count'] == 1
    assert view['performance']['stages']['execution']['count'] == 0
    assert not setup.click.calls


def test_only_latest_fresh_pixels_reach_model_and_post_action_capture_remains(setup):
    run_id = start(setup)
    # The screen changed after start. The model must receive the new frame.
    setup.capture.capture.return_value = Frame(100, 60, b'\xff' * 18000, 'rgb')
    view = setup.service.advance(run_id)['run']
    messages = setup.model.generate_with_tools.call_args.args[1]
    images = [p['image_url']['url'] for m in messages if isinstance(m.get('content'), list)
              for p in m['content'] if p.get('type') == 'image_url']
    assert len(images) == 1
    picture = Image.open(io.BytesIO(base64.b64decode(images[0].split(',')[1])))
    assert picture.getpixel((50, 30)) == (255, 255, 255)
    assert setup.capture.capture.call_count == 3
    assert setup.click.calls == [(50, 30)]
    stages = view['performance']['stages']
    assert stages['capture']['count'] == 3
    assert stages['model']['count'] == stages['execution']['count'] == 1


def test_changed_screen_confirmation_keeps_metrics_and_never_dispatches(setup):
    run_id = pause(setup)
    assert setup.service.status(run_id)['performance']['phase'] == 'confirmation_wait'
    setup.capture.capture.return_value = Frame(100, 60, b'\xff' * 18000, 'rgb')
    view = setup.service.confirm(run_id, True)['run']
    stages = view['performance']['stages']
    assert stages['confirmation_wait']['count'] == 1
    assert stages['verification']['count'] == 1
    assert stages['capture']['count'] == 4  # start, plan, stability, re-observe
    assert stages['execution']['count'] == 0 and not setup.click.calls


def test_capture_failure_is_measured_without_claiming_execution(setup):
    run_id = start(setup)
    setup.capture.capture.return_value = None
    view = setup.service.advance(run_id)['run']
    assert view['status'] == 'failed'
    assert view['performance']['stages']['capture']['errors'] == 1
    assert view['performance']['stages']['execution']['count'] == 0


def test_encoding_cache_never_hides_new_pixels_or_revoked_permission(setup, monkeypatch):
    save = Image.Image.save
    encoded = []
    def record_save(image, *args, **kwargs):
        encoded.append(image.getpixel((0, 0)))
        return save(image, *args, **kwargs)
    monkeypatch.setattr(Image.Image, 'save', record_save)
    run_id = start(setup)
    setup.service.advance(run_id)
    assert len(encoded) == 1  # Three real captures, one encoding of identical pixels.
    assert setup.capture.capture.call_count == 3
    setup.capture.capture.return_value = Frame(100, 60, b'\xff' * 18000, 'rgb')
    setup.service.advance(run_id)
    assert len(encoded) == 2
    setup.server.config['vision']['capture_screen'] = False
    view = setup.service.advance(run_id)['run']
    assert view['status'] == 'failed'
    assert len(encoded) == 2


def test_cancel_wakes_settle_without_waiting_full_delay(setup):
    entered = threading.Event()
    original_factory = setup.service._factory
    def factory(n):
        runtime = original_factory(n)
        runtime.settle_time = 30
        original = runtime._settle
        def settle(run):
            entered.set()
            return original(run)
        runtime._settle = settle
        return runtime
    setup.service._factory = factory
    run_id = setup.service.start('Click center', auto_run=True)['run_id']
    assert entered.wait(3)
    setup.service.cancel(run_id)
    setup.service._worker.join(1)
    assert not setup.service._worker.is_alive()
    assert len(setup.click.calls) == 1
    assert setup.capture.capture.call_count == 2  # No next capture/planning after cancel.


@pytest.mark.parametrize('status', [ToolStatus.TIMEOUT.value, ToolStatus.UNKNOWN.value])
@pytest.mark.parametrize('confirmed', [False, True])
def test_uncertain_result_stops_and_blocks_new_task(setup, status, confirmed):
    run_id = pause(setup) if confirmed else start(setup)
    setup.executor.execute = Mock(return_value=ToolResult(ok=False, status=status, error='unresolved'))
    result = setup.service.confirm(run_id, True) if confirmed else setup.service.advance(run_id)
    view = result['run']
    assert view['status'] == 'failed' and view['dispatch_uncertain']
    assert view['dispatch_inflight'] and view['last_action']['status'] == 'unknown'
    with pytest.raises(DesktopBusyError):
        start(setup)
    assert setup.executor.execute.call_count == 1


def test_timings_survive_journal_restart_without_images_or_replay(setup, tmp_path):
    journal = WorkflowJournal(str(tmp_path / 'journal'))
    service = DesktopSessionService(setup.service._factory, journal=journal)
    run_id = service.start('scratch', auto_run=False)['run_id']
    service.advance(run_id)
    raw = json.dumps(journal.load_snapshot(run_id).to_dict())
    assert 'image_url' not in raw and 'base64' not in raw
    factory = Mock(side_effect=AssertionError('No replay'))
    restarted = DesktopSessionService(factory, journal=journal)
    view = restarted.status(run_id)
    assert view['status'] == 'interrupted_unknown'
    assert view['performance']['phase'] == 'interrupted_unknown'
    assert view['performance']['stages']['model']['count'] == 1
    factory.assert_not_called()
    service.close()
    restarted.close()


@pytest.mark.parametrize('error,expected', [
    (ConnectionError('private endpoint'), 'connection'),
    (URLError('private endpoint'), 'connection'),
    (TimeoutError('secret'), 'timeout'),
    (URLError(TimeoutError('secret')), 'timeout'),
    (json.JSONDecodeError('secret', 'secret', 0), 'malformed_response'),
    (KeyError('private body'), 'malformed_response'),
    (CapabilityUnavailableError('secret'), 'image_or_native_tools_unsupported'),
])
def test_probe_classifies_wrapped_failures_without_leaking_bodies(connection, error, expected):
    wrapped = ProviderUnavailableError('secret wrapper')
    wrapped.__cause__ = error
    connection.model.generate_with_tools.side_effect = wrapped
    result = connection.control.probe()
    assert result['error'] == expected
    assert result['provider'] == 'gemini' and result['model'] == 'unit-model'
    assert result['latency_ms'] >= 0
    assert 'secret' not in json.dumps(result) and 'private' not in json.dumps(result)
    assert not result['physical_acceptance']


@pytest.mark.parametrize('attribute,value,expected', [
    ('supports_vision', False, 'image_unsupported'),
    ('generate_with_tools', None, 'native_tools_unsupported'),
])
def test_declared_unsupported_capability_never_sends_request(connection, attribute, value, expected):
    generator = connection.model.generate_with_tools
    setattr(connection.model, attribute, value)
    assert connection.control.probe()['error'] == expected
    generator.assert_not_called()


def test_probe_missing_credential_never_instantiates_provider(connection, monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY')
    assert connection.control.probe()['error'] == 'authentication'
    connection.factory.assert_not_called()


def test_default_report_omits_sensitive_goal_arguments_and_results():
    projected = safe_run({'goal':'private goal', 'stop_detail':'private model text',
        'confirmation':{'arguments':{'text':'private content'}}, 'actions_history':['private result'],
        'status':'failed', 'performance':RunPerformance().snapshot()})
    assert 'private' not in json.dumps(projected)
    assert projected['status'] == 'failed'


def test_form_postcondition_requires_exact_parsed_field():
    assert form_received(['marker=AURA18-ab12'], 'AURA18-ab12')
    assert not form_received(['other=marker=AURA18-ab12', 'marker=AURA18-ab12suffix'], 'AURA18-ab12')
    assert not form_received(['marker=AURA18-ab12&marker=other'], 'AURA18-ab12')


def test_zero_attempts_are_not_reported_as_zero_percent_completion():
    report = {'cases':[]}
    summarize(report)
    assert report['measurement']['completion_rate'] is None
    assert report['measurement']['actions'] == 0


def test_failed_probe_blocks_all_real_composition_and_input(setup, tmp_path, monkeypatch):
    from scripts import verify_phase18_desktop_live as harness
    monkeypatch.setattr(harness, 'ROOT', tmp_path)
    monkeypatch.setattr('logging.disable', lambda *_: None)
    monkeypatch.setattr('sys.argv', ['acceptance', '--run', '--provider', 'gemini'])
    monkeypatch.setenv('AURA_DATA_DIR', str(tmp_path / 'deployment'))
    monkeypatch.setenv('AURA_LOGS_DIR', str(tmp_path / 'deployment_logs'))
    monkeypatch.setattr('core.config.load_config', lambda: {'llm':{'gemini_model':'unit-model'}})
    monkeypatch.setattr('agent.desktop_connection.interactive_windows', lambda: True)
    monkeypatch.setattr('agent.desktop_connection.DesktopConnection.probe', lambda _: {
        'ok':False, 'error':'timeout', 'model':'unit-model', 'latency_ms':60000})
    build = Mock(side_effect=AssertionError('No executor before probe'))
    monkeypatch.setattr('tools.factory.build_tools', build)
    harness.main()
    report = json.loads((tmp_path / 'artifacts/phase18_live_acceptance.json').read_text())
    assert report['status'] == 'BLOCKED' and report['cases'] == []
    assert report['measurement']['actions'] == 0 and report['phase_complete'] is False
    build.assert_not_called()


def test_acceptance_preserves_sanitized_setup_failure_after_successful_probe(tmp_path, monkeypatch):
    from scripts import verify_phase18_desktop_live as harness
    monkeypatch.setattr(harness, 'ROOT', tmp_path)
    monkeypatch.setattr('logging.disable', lambda *_: None)
    monkeypatch.setattr('sys.argv', ['acceptance', '--run', '--provider', 'gemini'])
    monkeypatch.setenv('AURA_DATA_DIR', str(tmp_path / 'deployment'))
    monkeypatch.setenv('AURA_LOGS_DIR', str(tmp_path / 'deployment_logs'))
    monkeypatch.setattr('core.config.load_config', lambda: {'llm':{'gemini_model':'unit-model'}})
    monkeypatch.setattr('agent.desktop_connection.interactive_windows', lambda: True)
    monkeypatch.setattr('agent.desktop_connection.DesktopConnection.probe', lambda _: {'ok':True, 'model':'unit-model'})
    monkeypatch.setattr('tools.factory.build_tools', Mock(side_effect=OSError('private endpoint secret')))
    harness.main()
    report = json.loads((tmp_path / 'artifacts/phase18_live_acceptance.json').read_text())
    assert report['status'] == 'BLOCKED' and not report['physical_acceptance']
    assert report['error_type'] == 'OSError' and report['measurement']['actions'] == 0
    assert 'private' not in json.dumps(report) and 'secret' not in json.dumps(report)

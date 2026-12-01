"""A short native submission never gets replayed or relabelled successful."""
import ctypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.builtins.input import CHUNK, ClickMouseTool, MockInputSynthesizer, WindowsInputSynthesizer
from tools.outcome import ToolExecutionUnknown
from tests.test_desktop_session import setup, start


class Event(ctypes.Structure):
    _fields_=[('value',ctypes.c_int)]


@pytest.mark.parametrize('accepted', [0,1])
def test_short_send_stops_before_remaining_chunks_and_never_uses_void_fallback(monkeypatch,accepted):
    api=SimpleNamespace(SendInput=Mock(return_value=accepted),mouse_event=Mock(),keybd_event=Mock())
    synth=WindowsInputSynthesizer()
    monkeypatch.setattr(synth,'_ensure_desktop',lambda:None)
    monkeypatch.setattr(synth,'_bind',lambda:(ctypes,None,api,Event,None,None))
    events=[Event(i) for i in range(CHUNK*2+4)]
    assert synth._send(events)==(accepted,len(events))
    assert api.SendInput.call_count==1
    api.mouse_event.assert_not_called()
    api.keybd_event.assert_not_called()


def test_exception_after_an_accepted_chunk_preserves_count_without_replay(monkeypatch):
    api=SimpleNamespace(SendInput=Mock(side_effect=[CHUNK,OSError('blocked')]),mouse_event=Mock(),keybd_event=Mock())
    synth=WindowsInputSynthesizer()
    monkeypatch.setattr(synth,'_ensure_desktop',lambda:None)
    monkeypatch.setattr(synth,'_bind',lambda:(ctypes,None,api,Event,None,None))
    events=[Event(i) for i in range(CHUNK*3)]
    assert synth._send(events)==(CHUNK,len(events))
    assert api.SendInput.call_count==2
    api.mouse_event.assert_not_called()
    api.keybd_event.assert_not_called()


def test_partial_input_exception_becomes_unknown_and_blocks_next_desktop_task(setup,monkeypatch):
    from agent.desktop_session import DesktopBusyError
    execute=Mock(side_effect=ToolExecutionUnknown('private exception detail'))
    monkeypatch.setattr(setup.click,'execute',execute)
    run_id=start(setup)
    view=setup.service.advance(run_id)['run']
    assert view['dispatch_uncertain'] and view['dispatch_inflight'] and not view['goal_verified']
    assert view['status']=='failed' and execute.call_count==1
    assert 'private exception' not in setup.service._run.actions_history[-1]['result']['error']
    with pytest.raises(DesktopBusyError):
        start(setup)
    assert execute.call_count==1


@pytest.mark.parametrize("accepted", [0, 1])
def test_actual_input_tool_short_count_stops_desktop_without_another_dispatch(setup, monkeypatch, accepted):
    from agent.desktop_session import DesktopBusyError

    synth = MockInputSynthesizer()
    synth.click = Mock(return_value=(accepted, 2))
    tool = ClickMouseTool(synthesizer=synth)
    monkeypatch.setattr(setup.click, "execute", tool.execute)
    run_id = start(setup)
    view = setup.service.advance(run_id)["run"]

    outcome = setup.service._run.actions_history[-1]["result"]
    assert not outcome["ok"] and "partial effects" in outcome["error"]
    assert view["dispatch_uncertain"] and not view["goal_verified"]
    synth.click.assert_called_once()
    with pytest.raises(DesktopBusyError):
        start(setup)
    synth.click.assert_called_once()


def test_unavailable_backend_is_a_refusal_before_input_not_partial_execution():
    synth = MockInputSynthesizer()
    synth.is_available = Mock(return_value=False)
    synth.click = Mock()
    tool = ClickMouseTool(synthesizer=synth)
    with pytest.raises(RuntimeError) as caught:
        tool.execute(1, 2)
    assert not isinstance(caught.value, ToolExecutionUnknown)
    synth.click.assert_not_called()

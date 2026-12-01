"""A trusted postcondition stops extra input; unknown evidence never completes."""
from unittest.mock import Mock

import pytest

from tests.test_desktop_session import setup, start, pause
from agent.desktop_session import DesktopBusyError


def test_post_action_verifier_observes_fresh_capture_and_avoids_next_model_turn(setup):
    observations = []
    def verify(run, _):
        observations.append((setup.capture.capture.call_count, len(setup.click.calls)))
        return True
    setup.service._verifier = verify
    run_id = start(setup)
    view = setup.service.advance(run_id)['run']
    assert observations == [(3, 1)]
    assert view['status'] == 'completed' and view['goal_verified']
    assert view['stop_reason'] == 'goal_verified'
    assert setup.model.generate_with_tools.call_count == 1
    with pytest.raises(DesktopBusyError):
        setup.service.advance(run_id)
    assert setup.click.calls == [(50, 30)]
    assert setup.model.generate_with_tools.call_count == 1


@pytest.mark.parametrize('evidence', [False, None, 'true', 1, RuntimeError('unreadable')])
def test_post_action_uncertain_evidence_keeps_goal_unverified(setup, evidence):
    setup.service._verifier = Mock(side_effect=evidence) if isinstance(evidence, Exception) else Mock(return_value=evidence)
    view = setup.service.advance(start(setup))['run']
    assert view['status'] == 'running' and not view['goal_verified']
    assert view['performance']['stages']['verification']['count'] == 1


def test_cancellation_during_postcondition_cannot_be_overwritten_by_true(setup):
    def verify(run, _):
        setup.service._runtime.cancel(run)
        return True
    setup.service._verifier = verify
    view = setup.service.advance(start(setup))['run']
    assert view['status'] == 'cancelled' and not view['goal_verified']


def test_confirmed_action_also_verifies_after_fresh_capture(setup):
    setup.service._verifier = lambda *_: True
    run_id = pause(setup)
    view = setup.service.confirm(run_id, True)['run']
    assert view['status'] == 'completed' and view['goal_verified']
    assert setup.click.calls == [(50, 30)]
    assert setup.capture.capture.call_count >= 4


def test_latest_desktop_frame_keeps_current_goal_in_context(setup):
    run_id = start(setup)
    setup.service.advance(run_id)
    run = setup.service._run
    assert run.messages[-1]['content'][0]['text'].startswith('Current goal: '+run.goal+'\n')

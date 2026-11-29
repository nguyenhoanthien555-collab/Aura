"""Observation budgets retain distinct embedded frames without changing call history."""
from copy import deepcopy

import pytest

from agent.computer_use_runtime import ComputerUseRuntime, compact_image_history


def frame(value, native=False):
    if native:
        return {"type": "image", "source": {
            "type": "base64", "media_type": "image/png", "data": value,
        }}
    return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{value}"}}


def observation(*images):
    return {"role": "user", "content": [{"type": "text", "text": "Observed screen"}, *images]}


def image_parts(message):
    return [part for part in message["content"] if part.get("type") in ("image", "image_url")]


@pytest.mark.parametrize("native", [False, True])
def test_duplicate_current_frames_do_not_evict_previous_distinct_view(native):
    source = observation(frame("source", native))
    before = observation(frame("destination", native))
    current = observation(frame("destination", native))
    signed_call = {"role": "assistant", "content": "", "tool_calls": [{
        "id": "call-1", "function": {"name": "click_mouse", "arguments": '{"x": 1}'},
        "thought_signature": "signed-original",
    }]}
    original_call = deepcopy(signed_call)
    original_current = deepcopy(current)
    messages = [source, signed_call, before, current]

    compact_image_history(messages, keep_recent=2)

    assert image_parts(source) == [frame("source", native)]
    assert not image_parts(before)
    assert current == original_current
    assert signed_call == original_call
    assert before["content"][0] == {"type": "text", "text": "Observed screen"}
    once = deepcopy(messages)
    compact_image_history(messages, keep_recent=2)
    assert messages == once


def test_remote_url_is_not_assumed_to_have_unchanging_contents():
    remote = {"type": "image_url", "image_url": {"url": "https://example.invalid/current.png"}}
    messages = [observation(frame("old")), observation(deepcopy(remote)), observation(deepcopy(remote))]
    compact_image_history(messages, keep_recent=2)
    assert not image_parts(messages[0])
    assert image_parts(messages[1]) == image_parts(messages[2]) == [remote]


def test_multiple_image_observations_preserve_grouping_and_order():
    messages = [observation(frame("old")), observation(frame("a"), frame("b")),
                observation(frame("a"), frame("b")), observation(frame("b"), frame("a"))]
    compact_image_history(messages, keep_recent=2)
    assert not image_parts(messages[0])
    assert not image_parts(messages[1])
    assert image_parts(messages[2]) == [frame("a"), frame("b")]
    assert image_parts(messages[3]) == [frame("b"), frame("a")]


def test_one_frame_budget_keeps_only_current_observation():
    messages = [observation(frame("source")), observation(frame("current")), observation(frame("current"))]
    original = deepcopy(messages[-1])
    compact_image_history(messages, keep_recent=1)
    assert sum(bool(image_parts(message)) for message in messages) == 1
    assert messages[-1] == original


def test_zero_budget_removes_all_image_payloads_but_preserves_text():
    messages = [observation(frame("source")), observation(frame("current"))]
    compact_image_history(messages, keep_recent=0)
    assert all(not image_parts(message) for message in messages)
    assert all(message["content"][0]["text"] == "Observed screen" for message in messages)


@pytest.mark.parametrize("budget", [-1, 1.5, True])
def test_invalid_budget_is_rejected_before_session_construction(budget):
    with pytest.raises(ValueError, match="image|Image"):
        compact_image_history([], keep_recent=budget)
    with pytest.raises(ValueError, match="image|Image"):
        ComputerUseRuntime(llm=object(), keep_recent_images=budget)

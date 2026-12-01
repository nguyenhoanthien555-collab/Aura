"""
Comprehensive unit tests for SentenceAggregator in brain/streaming.py.
Covers token streaming, punctuation boundaries, abbreviations, code fences,
decimals/initials, and minimum character thresholds across both Native Rust
and Pure Python fallback implementations.
"""

from __future__ import annotations

import pytest
from brain.streaming import (
    PurePythonSentenceAggregator,
    SentenceAggregator,
    sentences_of,
)

IMPLEMENTATIONS = [SentenceAggregator, PurePythonSentenceAggregator]


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_empty_fragment(AggCls):
    agg = AggCls()
    assert agg.feed("") == []
    assert agg.pending == ""
    assert agg.flush() == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_single_sentence(AggCls):
    agg = AggCls()
    assert agg.feed("Hello world.") == ["Hello world."]
    assert agg.pending == ""
    assert agg.flush() == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_split_across_fragments(AggCls):
    agg = AggCls()
    assert agg.feed("Hello ") == []
    assert agg.feed("world") == []
    assert agg.feed("! ") == ["Hello world!"]
    assert agg.pending == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_multiple_sentences_in_one_chunk(AggCls):
    agg = AggCls()
    assert agg.feed("One. Two? Three!") == ["One.", "Two?", "Three!"]
    assert agg.pending == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_decimals_and_versions(AggCls):
    agg = AggCls()
    res = agg.feed("Version v1.2 is 3.14 times better. Next sentence.")
    assert res == ["Version v1.2 is 3.14 times better.", "Next sentence."]


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_initials(AggCls):
    agg = AggCls()
    res = agg.feed("Contact J. Smith today. Next sentence.")
    assert res == ["Contact J. Smith today.", "Next sentence."]


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_abbreviations(AggCls):
    agg = AggCls()
    res = agg.feed("See e.g. this example or vs. that one. Done.")
    assert res == ["See e.g. this example or vs. that one.", "Done."]


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_numbered_steps(AggCls):
    agg = AggCls()
    res = agg.feed("Do step 1. 2 comes next. Finish.")
    assert res == ["Do step 1. 2 comes next.", "Finish."]


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_fenced_code_blocks(AggCls):
    agg = AggCls()
    assert agg.feed("Here is code: ```python\nx = 1.\ny = 2.\n") == []
    assert agg.feed("``` That was code.") == [
        "Here is code: ```python\nx = 1.\ny = 2.\n``` That was code."
    ]
    assert agg.flush() == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_min_chars_buffering(AggCls):
    agg = AggCls(min_chars=20)
    assert agg.feed("Short.") == []
    assert agg.feed(" Another short.") == []
    assert agg.flush() == "Short. Another short."


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_flush_remainder(AggCls):
    agg = AggCls()
    assert agg.feed("Sentence one. Trailing text without punct") == ["Sentence one."]
    assert agg.pending == "Trailing text without punct"
    assert agg.flush() == "Trailing text without punct"
    assert agg.pending == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_flush_unclosed_fence(AggCls):
    agg = AggCls()
    assert agg.feed("```python\nx = 1") == []
    assert agg.flush() == "```python\nx = 1"
    assert agg.pending == ""


@pytest.mark.parametrize("AggCls", IMPLEMENTATIONS)
def test_vietnamese_sentences(AggCls):
    agg = AggCls()
    res = agg.feed("Chào bạn! Mình là Yuna. Bạn cần giúp gì không?")
    assert res == ["Chào bạn!", "Mình là Yuna.", "Bạn cần giúp gì không?"]


def test_sentences_of_helper():
    fragments = ["Chào ", "bạn. ", "Hôm nay ", "thế nào?"]
    result = list(sentences_of(fragments))
    assert result == ["Chào bạn.", "Hôm nay thế nào?"]

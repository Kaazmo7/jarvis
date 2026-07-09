"""Milestone K — voice.pop_sentences, the pure sentence chunker behind
streaming TTS. The ML parts of voice.py stay out of pytest scope (Phase 14
convention); this is plain text processing."""

import voice


def test_no_boundary_accumulates():
    sentences, rest = voice.pop_sentences("this has no terminator yet")
    assert sentences == []
    assert rest == "this has no terminator yet"


def test_splits_complete_sentences():
    text = "The weather today is sunny and warm. Tomorrow will bring rain across the city. And then"
    sentences, rest = voice.pop_sentences(text)
    assert sentences == [
        "The weather today is sunny and warm.",
        "Tomorrow will bring rain across the city.",
    ]
    assert rest == "And then"


def test_terminator_at_buffer_end_stays_in_remainder():
    # A trailing "." may be mid-number/abbreviation with more tokens coming —
    # only a terminator followed by whitespace is proof the sentence ended.
    text = "The total comes to exactly 3."
    sentences, rest = voice.pop_sentences(text)
    assert sentences == []
    assert rest == text


def test_min_length_merges_short_fragments():
    # "Dr." alone is under the minimum, so it merges into the next sentence.
    text = "Dr. Smith called about the quarterly report this morning. More text"
    sentences, rest = voice.pop_sentences(text)
    assert sentences == ["Dr. Smith called about the quarterly report this morning."]
    assert rest == "More text"


def test_question_and_exclamation_boundaries():
    text = "Would you like me to schedule that meeting? I can also send the invite right away! ok"
    sentences, rest = voice.pop_sentences(text)
    assert sentences == [
        "Would you like me to schedule that meeting?",
        "I can also send the invite right away!",
    ]
    assert rest == "ok"


def test_closing_quote_after_terminator():
    text = 'He said "the deployment finished without any errors." Then the logs rotated.'
    sentences, rest = voice.pop_sentences(text)
    assert sentences == ['He said "the deployment finished without any errors."']
    assert rest == "Then the logs rotated."

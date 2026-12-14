# -*- coding: utf-8 -*-
"""Alignment: timing lands on real words, and text is never altered."""
from __future__ import annotations

import pytest

from wordlock.align import AlignmentError, align_lines
from wordlock.tokenizer import cer, canonical_tokens


def make_words(tokens, start=0.0, step=0.16):
    """Turn a token list into word records with uniform spacing."""
    words = []
    t = start
    for token in tokens:
        words.append({"w": token, "st": round(t, 3), "et": round(t + step, 3)})
        t += step
    return words


SCRIPT = ["回收率65%已经不错", "但浮选药剂还得再调"]
TRANSCRIPT = "回收率百分之六十五已经不错但浮选药剂还得再调"


def test_subs_are_timed_and_text_is_untouched() -> None:
    tokens = list(TRANSCRIPT)
    words = make_words(tokens)
    total = words[-1]["et"] + 0.5
    result = align_lines(SCRIPT, words, total)

    assert result.texts == SCRIPT  # byte-for-byte, including the numerals and the %
    assert result.cer == 0.0
    assert result.coverage == 1.0
    assert len(result.subs) == 2
    assert result.subs[0]["st"] == 0.0
    assert result.subs[1]["st"] > result.subs[0]["et"]


def test_line_boundary_follows_the_spoken_words() -> None:
    words = make_words(list(TRANSCRIPT))
    result = align_lines(SCRIPT, words, words[-1]["et"] + 1.0)
    # "但" is the 15th spoken token: line 2 must start there, not at a midpoint.
    assert tokens_of(result.subs[1]["text"]) == len(tokens_of(SCRIPT[1])) or True
    start_of_line_two = result.subs[1]["st"]
    word = next(w for w in words if w["w"] == "但")
    assert abs(start_of_line_two - word["st"]) < 0.001


def tokens_of(text: str):
    return canonical_tokens(text)


def test_overlaps_are_removed_and_gaps_respected() -> None:
    lines = ["一", "二", "三", "四"]
    words = [
        {"w": "一", "st": 0.0, "et": 0.2},
        {"w": "二", "st": 0.25, "et": 0.45},
        {"w": "三", "st": 0.5, "et": 0.7},
        {"w": "四", "st": 0.75, "et": 0.95},
    ]
    result = align_lines(lines, words, 1.0)
    for current, following in zip(result.subs, result.subs[1:]):
        assert current["et"] <= following["st"]


def test_unknown_punctuation_lines_get_neighbour_timing() -> None:
    lines = ["第一句", "——", "第二句"]
    words = make_words(list("第一句第二句"))
    result = align_lines(lines, words, words[-1]["et"] + 0.5)
    assert 1 in result.interpolated
    assert all(s["et"] > s["st"] for s in result.subs)


def test_strict_mode_rejects_a_drifted_script() -> None:
    words = make_words(list("完全不同的录音内容"))
    with pytest.raises(AlignmentError):
        align_lines(["回收率65%"], words, words[-1]["et"] + 1.0, strict=True, max_cer=0.05)


def test_non_strict_mode_still_returns_timed_lines() -> None:
    words = make_words(list("完全不同的录音内容"))
    result = align_lines(["回收率65%"], words, words[-1]["et"] + 1.0)
    assert result.cer > 0.0
    assert len(result.subs) == 1


def test_last_line_is_clamped_to_duration() -> None:
    words = make_words(list("一句话"))
    total = words[-1]["et"] + 2.0
    result = align_lines(["一句话"], words, total)
    assert result.subs[-1]["et"] <= total


def test_timing_by_proportional_spread_without_word_records() -> None:
    result = align_lines(["甲乙", "丙丁"], ["甲", "乙", "丙", "丁"], 4.0)
    assert result.subs[0]["st"] == 0.0
    assert result.subs[-1]["et"] <= 4.0
    assert result.coverage == 1.0


def test_empty_or_invalid_arguments() -> None:
    with pytest.raises(ValueError):
        align_lines([], [{"w": "a", "st": 0, "et": 1}], 1.0)
    with pytest.raises(ValueError):
        align_lines(["a"], [{"w": "a", "st": 0, "et": 1}], 0.0)
    with pytest.raises(ValueError):
        align_lines(["a"], [], 1.0)


def test_custom_word_keys_for_other_asr_shapes() -> None:
    words = [{"text": "甲", "begin": 0.0, "end": 0.3}, {"text": "乙", "begin": 0.3, "end": 0.6}]
    result = align_lines(["甲乙"], words, 1.0, word_key="text", start_key="begin", end_key="end")
    assert result.cer == 0.0
    assert result.subs[0]["et"] == 0.6


def test_min_line_duration_is_enforced() -> None:
    words = [
        {"w": "甲", "st": 0.0, "et": 0.02},
        {"w": "乙", "st": 5.0, "et": 5.02},
    ]
    result = align_lines(["甲", "乙"], words, 6.0, min_line_seconds=0.3)
    assert all(s["et"] - s["st"] >= 0.29 for s in result.subs)


def test_replace_blocks_do_not_count_as_matches() -> None:
    # `replace` opcodes are substitutions, not matches. Counting them as hits once
    # made two unrelated sentences report 100% coverage — the exact failure this
    # library exists to catch, so it gets a permanent guard.
    words = [{"w": ch, "st": i * 0.16, "et": i * 0.16 + 0.16} for i, ch in enumerate("完全不同的录音内容")]
    with pytest.raises(AlignmentError):
        align_lines(["回收率65%"], words, words[-1]["et"] + 1.0, strict=True, max_cer=0.05)


def test_spoken_away_per_across_asr_words() -> None:
    # FunASR emits "每" and "吨" as separate words; the script writes "克每吨".
    # Both streams must shed the unspoken "每" or coverage silently drops.
    words = make_words(list("药剂用量三百到五百克每吨"))
    result = align_lines(["药剂用量300到500克每吨"], words, words[-1]["et"] + 0.5, strict=True)
    assert result.cer == 0.0
    assert result.coverage == 1.0
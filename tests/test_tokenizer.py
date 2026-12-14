# -*- coding: utf-8 -*-
"""Written and spoken forms must collapse onto the same canonical tokens."""
from __future__ import annotations

import pytest

from wordlock.tokenizer import canonical_tokens, cer, normalize_text, tokenize


@pytest.mark.parametrize(
    "subtitle, transcript",
    [
        ("回收率65%，效果稳定。", "回收率百分之六十五效果稳定"),
        ("给矿粒度-200目占80%", "给矿粒度负二百目占百分之八十"),
        ("浓度1.5mm的颗粒", "浓度一点五毫米的颗粒"),
        ("药剂300~500g/t", "药剂三百到五百克吨"),
        ("压力0.6MPa左右", "压力零点六兆帕左右"),
        ("转速1200r/min", "转速一千二百转"),
        ("pH控制在8到9", "ph控制在八到九"),
        ("品位每吨3克", "品位吨三克"),
        ("液位在1.5m高度", "液位在1点5米高度"),
    ],
)
def test_written_and_spoken_collapse_to_same_tokens(subtitle: str, transcript: str) -> None:
    assert canonical_tokens(subtitle) == canonical_tokens(transcript)


def test_punctuation_is_invisible() -> None:
    assert tokenize("浮选，精选。") == tokenize("浮选精选")
    assert tokenize("A-B") == tokenize("A B")
    assert tokenize("A-B") == ["a", "b"]


def test_numbers_expand_to_digits_not_magnitude() -> None:
    assert tokenize("65") == ["6", "十", "5"]
    assert tokenize("30") == ["3", "十"]
    assert tokenize("18") == ["十", "8"]
    assert tokenize("200") == ["2", "百"]
    assert tokenize("0451") == list("0451")
    assert tokenize("2026") == list("2026")


def test_chinese_digits_fold_onto_arabic() -> None:
    assert canonical_tokens("六十五") == canonical_tokens("65")
    assert canonical_tokens("两吨") == canonical_tokens("2吨")


def test_case_is_folded() -> None:
    assert tokenize("pH值") == ["p", "h", "值"] or tokenize("pH值") == ["ph", "值"]
    assert "ph" in tokenize("PH值")


def test_custom_replacements_for_dialect_variants() -> None:
    assert canonical_tokens("黏泥") != canonical_tokens("粘泥")
    assert canonical_tokens("黏泥", replacements={"黏": "粘"}) == canonical_tokens("粘泥")


def test_empty_and_symbol_only_input() -> None:
    assert tokenize("") == []
    assert tokenize("——，。") == []


def test_cer_zero_when_streams_match_and_positive_when_not() -> None:
    a = canonical_tokens("回收率百分之六十五")
    b = canonical_tokens("回收率65%")
    assert cer(a, b) == 0.0
    assert cer(a, canonical_tokens("回收率百分之八十五")) > 0.0


def test_cer_is_exact_edit_distance() -> None:
    assert cer(["a", "b", "c"], ["a", "b", "c"]) == 0.0
    assert cer(["a", "b", "c"], ["a", "x", "c"]) == pytest.approx(1 / 3)
    assert cer(["a"], []) == 1.0
    assert cer([], []) == 0.0


def test_normalize_text_keeps_units_readable() -> None:
    assert "兆帕" in normalize_text("0.6MPa")
    assert "百分之" in normalize_text("65%")
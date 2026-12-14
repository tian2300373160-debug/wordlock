# -*- coding: utf-8 -*-
"""Formatting, silence parsing and adapters."""
from __future__ import annotations

import pytest

from wordlock.adapters import words_from_records, words_from_token_pairs, words_from_whisper
from wordlock.formats import SUBTITLE_FORMATS, to_ass, to_srt, to_vtt, write_subtitles
from wordlock.media import duration_from_bytes
from wordlock.silence import parse_silencedetect

SUBS = [
    {"st": 0.0, "et": 1.5, "text": "第一行"},
    {"st": 1.5, "et": 3.25, "text": "第二行"},
]


def test_srt_formatting() -> None:
    out = to_srt(SUBS)
    assert out.startswith("1\n00:00:00,000 --> 00:00:01,500\n第一行")
    assert "2\n00:00:01,500 --> 00:00:03,250\n第二行" in out


def test_vtt_uses_dots_and_header() -> None:
    out = to_vtt(SUBS)
    assert out.startswith("WEBVTT")
    assert "00:00:01.500 --> 00:00:03.250" in out


def test_ass_has_style_and_dialogue_lines() -> None:
    out = to_ass(SUBS, font_size=52, play_res_y=1920)
    assert "[V4+ Styles]" in out
    assert "PlayResY: 1920" in out
    assert "Fontsize, " not in out.split("[Events]")[0].split("[V4+ Styles]")[1].splitlines()[0]
    assert out.count("Dialogue:") == 2
    assert "0:00:01.50" in out


def test_ass_converts_newlines_to_hard_breaks() -> None:
    out = to_ass([{"st": 0.0, "et": 1.0, "text": "上\n下"}])
    assert r"\N" in out


def test_hour_rollover() -> None:
    out = to_srt([{"st": 3661.234, "et": 3662.5, "text": "x"}])
    assert "01:01:01,234 --> 01:01:02,500" in out


def test_write_subtitles_infers_format(tmp_path) -> None:
    path = write_subtitles(SUBS, tmp_path / "a.srt")
    assert path.read_text(encoding="utf-8").count("-->") == 2
    path = write_subtitles(SUBS, tmp_path / "b.vtt")
    assert path.read_text(encoding="utf-8").startswith("WEBVTT")
    path = write_subtitles(SUBS, tmp_path / "c.ass")
    assert "[Events]" in path.read_text(encoding="utf-8")


def test_write_subtitles_rejects_unknown_format(tmp_path) -> None:
    with pytest.raises(ValueError):
        write_subtitles(SUBS, tmp_path / "x.xyz")


def test_supported_formats_registry() -> None:
    assert set(SUBTITLE_FORMATS) == {"srt", "vtt", "ass", "ssa"}


def test_parse_silencedetect_pairs_start_and_end() -> None:
    log = """
[silencedetect @ 0x1] silence_start: 1.204
[silencedetect @ 0x1] silence_end: 1.883 | silence_duration: 0.679
[silencedetect @ 0x1] silence_start: 4.5
[silencedetect @ 0x1] silence_end: 4.9 | silence_duration: 0.4
"""
    assert parse_silencedetect(log) == [(1.204, 1.883), (4.5, 4.9)]


def test_parse_silencedetect_closes_trailing_silence_at_duration() -> None:
    log = "silence_start: 9.0\n"
    assert parse_silencedetect(log, total_duration=10.0) == [(9.0, 10.0)]
    assert parse_silencedetect(log) == []


def test_parse_silencedetect_ignores_malformed_lines() -> None:
    assert parse_silencedetect("silence_end: 3.0\nnoise\nsilence_start: 1.0\nsilence_end: 2.0") == [(1.0, 2.0)]
    assert parse_silencedetect("") == []


def test_adapters_from_records() -> None:
    words = words_from_records([{"word": "净", "start": 0.0, "end": 0.18}, {"word": " ", "start": 0.2, "end": 0.2}])
    assert words == [{"w": "净", "st": 0.0, "et": 0.18}]


def test_adapters_from_whisper_segments() -> None:
    segments = [{"words": [{"word": " 净", "start": 0.0, "end": 0.2}, {"word": " 化", "start": 0.2, "end": 0.4}]}]
    assert words_from_whisper(segments) == [
        {"w": "净", "st": 0.0, "et": 0.2},
        {"w": "化", "st": 0.2, "et": 0.4},
    ]


def test_adapters_from_whisper_segment_without_word_timings() -> None:
    segments = [{"start": 0.0, "end": 1.0, "text": "一整句没有词级时间"}]
    assert words_from_whisper(segments) == [{"w": "一整句没有词级时间", "st": 0.0, "et": 1.0}]


def test_adapters_from_pairs() -> None:
    assert words_from_token_pairs([("甲", 0.0, 0.2), ("乙", 0.2)]) == [
        {"w": "甲", "st": 0.0, "et": 0.2},
        {"w": "乙", "st": 0.2, "et": 0.2},
    ]


def test_duration_from_ffmpeg_stderr() -> None:
    raw = b"  Duration: 00:01:02.50, start: 0.000000, bitrate: 128 kb/s\n"
    assert duration_from_bytes(raw) == pytest.approx(62.5)
    assert duration_from_bytes(b"no duration here") is None
# -*- coding: utf-8 -*-
"""wordlock — lock subtitle lines to real ASR word timestamps, deterministically.

Public API::

    from wordlock import align_lines, plan_cuts, to_srt

    result = align_lines(pure_lines, asr_words, total_duration)
    assert result.cer == 0.0                      # no text drift, by construction
    plan = plan_cuts(result.subs, total_duration, silences, lexicon=lexicon)
"""
from .tokenizer import tokenize, normalize_text, canonical_tokens, cer as _cer
from .align import AlignmentResult, align_lines, AlignmentError
from .cutpoints import CutPlan, ShotPolicy, plan_cuts, detect_switches
from .formats import to_srt, to_ass, to_vtt, write_subtitles, SUBTITLE_FORMATS
from .silence import parse_silencedetect, detect_silences
from .media import probe_duration, find_binary
from .adapters import words_from_records, words_from_whisper

__version__ = "0.1.0"

__all__ = [
    "tokenize",
    "normalize_text",
    "canonical_tokens",
    "AlignmentResult",
    "align_lines",
    "AlignmentError",
    "CutPlan",
    "ShotPolicy",
    "plan_cuts",
    "detect_switches",
    "to_srt",
    "to_ass",
    "to_vtt",
    "write_subtitles",
    "SUBTITLE_FORMATS",
    "parse_silencedetect",
    "detect_silences",
    "probe_duration",
    "find_binary",
    "words_from_records",
    "words_from_whisper",
    "__version__",
]
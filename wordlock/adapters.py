# -*- coding: utf-8 -*-
"""Adapters: turn whatever your ASR emits into the ``[{w, st, et}]`` shape.

Two families cover most team setups:

* **records** — a generic list of dicts with configurable key names (faster-whisper,
  FunASR, WhisperX and most cloud APIs all fit with the right keys);
* **whisper** — the plain ``word_timestamps=True`` output of OpenAI Whisper, which
  nests words under segments and omits the text key.

Nothing here imports an ASR package: adapters are pure functions over data you
already have, so the library stays dependency-free and the ASR choice stays
yours.
"""
from __future__ import annotations

from typing import Iterable, List, Mapping, Sequence

__all__ = ["words_from_records", "words_from_whisper", "words_from_token_pairs"]


def words_from_records(
    records: Iterable[Mapping],
    word_key: str = "word",
    start_key: str = "start",
    end_key: str = "end",
) -> List[dict]:
    """Normalize a flat list of word records.

    >>> words_from_records([{"word": "净", "start": 0.0, "end": 0.18}])
    [{'w': '净', 'st': 0.0, 'et': 0.18}]
    """
    words: List[dict] = []
    for record in records:
        text = str(record[word_key]).strip()
        if not text:
            continue
        words.append({"w": text, "st": float(record[start_key]), "et": float(record[end_key])})
    return words


def words_from_whisper(segments: Sequence[Mapping], *, normalize_spaces: bool = True) -> List[dict]:
    """Flatten Whisper's ``segments[*]["words"]`` into the canonical shape.

    Whisper pads tokens with a leading space (``" 净"``).  *normalize_spaces*
    strips each token and drops tokens that become empty, which keeps token
    alignment from matching on whitespace.
    """
    words: List[dict] = []
    for segment in segments:
        if segment.get("start") is not None and not segment.get("words"):
            # A segment without word timings cannot be aligned at word level; fall
            # back to the segment's own span so one line still gets real timing.
            text = str(segment.get("text", "")).strip()
            if text:
                words.append({"w": text, "st": float(segment["start"]), "et": float(segment["end"])})
            continue
        for word in segment.get("words") or []:
            text = str(word.get("word", ""))
            if normalize_spaces:
                text = text.strip()
            if not text:
                continue
            words.append({"w": text, "st": float(word["start"]), "et": float(word["end"])})
    return words


def words_from_token_pairs(pairs: Iterable[Sequence]) -> List[dict]:
    """Build words from ``[(token, start, end), ...]`` tuples (or 2-tuples of token+start)."""
    words: List[dict] = []
    for item in pairs:
        token = str(item[0]).strip()
        if not token:
            continue
        start = float(item[1])
        end = float(item[2]) if len(item) > 2 else start
        words.append({"w": token, "st": start, "et": end})
    return words
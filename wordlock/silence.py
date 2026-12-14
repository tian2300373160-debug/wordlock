# -*- coding: utf-8 -*-
"""Read real pauses out of ffmpeg's ``silencedetect`` log.

The parser is deliberately separate from the subprocess call: you can feed it a
captured log, and it needs no ffmpeg binary to be tested.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from typing import List, Sequence, Tuple

from .media import find_binary

__all__ = ["parse_silencedetect", "detect_silences"]

_START_RE = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_END_RE = re.compile(r"silence_end:\s*(-?[0-9.]+)")


def parse_silencedetect(log: str, total_duration: float | None = None) -> List[Tuple[float, float]]:
    """Parse ffmpeg ``-af silencedetect`` output into ``[(start, end), ...]``.

    A trailing silence that never reports an end is closed at *total_duration*
    (or dropped when the duration is unknown).
    """
    silences: List[Tuple[float, float]] = []
    pending: float | None = None
    for line in (log or "").splitlines():
        start_match = _START_RE.search(line)
        if start_match:
            pending = max(0.0, float(start_match.group(1)))
            continue
        end_match = _END_RE.search(line)
        if end_match and pending is not None:
            end = float(end_match.group(1))
            if end > pending:
                silences.append((round(pending, 3), round(end, 3)))
            pending = None
    if pending is not None and total_duration:
        if float(total_duration) > pending:
            silences.append((round(pending, 3), round(float(total_duration), 3)))
    return silences


def detect_silences(
    audio_path: str,
    *,
    noise_db: float = -32.0,
    min_duration: float = 0.14,
    ffmpeg: str | None = None,
    timeout: float = 120.0,
) -> List[Tuple[float, float]]:
    """Run ffmpeg silencedetect on *audio_path* and return the pauses.

    Parameters
    ----------
    noise_db:
        Level below which audio counts as silence, in dB (negative).
    min_duration:
        Shortest run to report, in seconds.  Below ~0.14s a "pause" is usually
        just a stop consonant, so this default keeps breath noise out.
    """
    binary = ffmpeg or find_binary("ffmpeg")
    if not binary:
        raise FileNotFoundError(
            "ffmpeg not found: install it, or pass ffmpeg='/path/to/ffmpeg', "
            "or call parse_silencedetect() with a log you already have"
        )
    command = [
        binary, "-hide_banner", "-nostats", "-i", str(audio_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f", "null", "-",
    ]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if completed.returncode != 0 and "silence" not in (completed.stderr or ""):
        raise RuntimeError(f"ffmpeg silencedetect failed: {completed.stderr[-400:]}")
    return parse_silencedetect(completed.stderr or "")
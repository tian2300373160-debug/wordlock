# -*- coding: utf-8 -*-
"""Probe media and locate external binaries without hard-coding one machine's paths.

Every path this project touches is discovered, never assumed: ``PATH`` first,
then a short list of well-known install roots, then an explicit override.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, Optional

__all__ = ["find_binary", "probe_duration", "probe_json", "duration_from_bytes"]

#: Extras tried when the binary is not on ``PATH``.  ``{name}`` is substituted.
_SEARCH_ROOTS = (
    r"C:\ffmpeg\bin",
    r"C:\Program Files\ffmpeg\bin",
    r"/usr/local/bin",
    r"/opt/homebrew/bin",
    "/usr/bin",
)

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")


def find_binary(name: str, extra_paths: Iterable[str] = ()) -> Optional[str]:
    """Return an absolute path to *name*, or ``None``.

    Lookup order: explicit *extra_paths*, then ``PATH``, then the usual install
    roots.  ``name`` may include an extension; ``ffmpeg`` also tries ``ffmpeg.exe``
    on Windows.
    """
    candidates = [name] if os.path.splitext(name)[1] else [name, f"{name}.exe"]
    for candidate in candidates:
        for extra in extra_paths:
            path = Path(extra) / candidate
            if path.is_file():
                return str(path)
        found = shutil.which(candidate)
        if found:
            return found
        for root in _SEARCH_ROOTS:
            path = Path(root) / candidate
            if path.is_file():
                return str(path)
    return None


def probe_duration(path: str, ffprobe: str | None = None, timeout: float = 60.0) -> float:
    """Return media duration in seconds, using ffprobe when available.

    Falls back to parsing ``ffmpeg -i`` stderr, so the function works with only
    the ffmpeg binary present.
    """
    binary = ffprobe or find_binary("ffprobe")
    if binary:
        completed = subprocess.run(
            [binary, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=timeout,
        )
        value = (completed.stdout or "").strip()
        if value:
            try:
                return float(value.splitlines()[0])
            except ValueError:
                pass
    ffmpeg = find_binary("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("neither ffprobe nor ffmpeg found; probe the duration yourself and pass it in")
    completed = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True, timeout=timeout)
    match = _DURATION_RE.search(completed.stderr or "")
    if not match:
        raise RuntimeError(f"could not read a duration from {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def probe_json(path: str, ffprobe: str | None = None, timeout: float = 60.0) -> dict:
    """Return ffprobe's JSON view of *path* (streams + format)."""
    binary = ffprobe or find_binary("ffprobe")
    if not binary:
        raise FileNotFoundError("ffprobe not found")
    completed = subprocess.run(
        [binary, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=timeout,
    )
    return json.loads(completed.stdout or "{}")


def duration_from_bytes(raw: bytes) -> float | None:
    """Extract a duration from raw ``ffmpeg -i`` stderr bytes (helper for tests)."""
    text = raw.decode("utf-8", errors="replace")
    match = _DURATION_RE.search(text)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
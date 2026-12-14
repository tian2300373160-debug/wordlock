# -*- coding: utf-8 -*-
"""Write timings out as SRT / WebVTT / ASS.

Timestamps are formatted by hand rather than via ``datetime`` so that rounding is
explicit and identical across platforms: 2h ceilings, millisecond precision, no
locale involvement.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Sequence

__all__ = ["to_srt", "to_vtt", "to_ass", "write_subtitles", "SUBTITLE_FORMATS"]


def _ms(seconds: float) -> int:
    return max(0, int(round(float(seconds) * 1000)))


def _clock(seconds: float, sep: str = ",") -> str:
    total = _ms(seconds)
    hh, rest = divmod(total, 3_600_000)
    mm, rest = divmod(rest, 60_000)
    ss, ms = divmod(rest, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d}{sep}{ms:03d}"


def _ass_clock(seconds: float) -> str:
    total = _ms(seconds) // 10  # centiseconds
    hh, rest = divmod(total, 360_000)
    mm, rest = divmod(rest, 6000)
    ss, cs = divmod(rest, 100)
    return f"{hh:d}:{mm:02d}:{ss:02d}.{cs:02d}"


def to_srt(subs: Sequence[dict]) -> str:
    """SubRip.  ``subs`` is ``[{"st", "et", "text"}]``."""
    blocks = [
        f"{i}\n{_clock(s['st'])} --> {_clock(s['et'])}\n{s['text']}\n"
        for i, s in enumerate(subs, 1)
    ]
    return "\n".join(blocks)


def to_vtt(subs: Sequence[dict]) -> str:
    """WebVTT (comma replaced by dot, ``WEBVTT`` header, optional hours dropped)."""
    blocks = [f"{_clock(s['st'], '.')} --> {_clock(s['et'], '.')}\n{s['text']}\n" for s in subs]
    return "WEBVTT\n\n" + "\n".join(blocks)


def to_ass(
    subs: Sequence[dict],
    *,
    font: str = "Arial",
    font_size: int = 48,
    play_res_x: int = 1920,
    play_res_y: int = 1080,
    primary_colour: str = "&H00FFFFFF",
    outline_colour: str = "&H00000000",
    margin_v: int = 60,
    style_name: str = "Default",
) -> str:
    """ASS/SSA with a single style, suitable for ``ffmpeg -vf ass=`` burn-in."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: {style_name},{font},{font_size},{primary_colour},&H000000FF,{outline_colour},&H64000000,0,0,0,0,100,100,1,0,1,3,1,2,40,40,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for sub in subs:
        text = str(sub["text"]).replace("\n", r"\N")
        events.append(
            f"Dialogue: 0,{_ass_clock(sub['st'])},{_ass_clock(sub['et'])},{style_name},,0,0,0,,{text}"
        )
    return header + "\n".join(events) + "\n"


SUBTITLE_FORMATS = {"srt": to_srt, "vtt": to_vtt, "ass": to_ass, "ssa": to_ass}


def write_subtitles(subs: Sequence[dict], path: str | os.PathLike, fmt: str | None = None, **kwargs) -> Path:
    """Write *subs* to *path*, inferring the format from the extension when omitted."""
    target = Path(path)
    chosen = (fmt or target.suffix.lstrip(".")).lower()
    if chosen not in SUBTITLE_FORMATS:
        raise ValueError(f"unsupported subtitle format {chosen!r}; expected one of {sorted(SUBTITLE_FORMATS)}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(SUBTITLE_FORMATS[chosen](subs, **kwargs) if chosen in ("ass", "ssa") else SUBTITLE_FORMATS[chosen](subs), encoding="utf-8")
    return target
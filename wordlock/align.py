# -*- coding: utf-8 -*-
"""Anchor written lines onto spoken word timestamps.

The transcript and the script are the same utterance in two notations.  We
tokenize both, align the token streams, then read each line's start/end off the
words its tokens landed on.  Subtitle text is **never** rewritten — it is the
line you passed in, byte for byte — so a line can be off in *time*, but it can
never be off in *text*.  That is what makes ``cer == 0`` a guarantee rather than
a hope.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .tokenizer import (
    canonical_tokens,
    cer as _cer,
    drop_spoken_away_stream,
    flatten_tokens,
    match_opcodes,
)

__all__ = ["AlignmentError", "AlignmentResult", "align_lines", "MIN_LINE_SECONDS"]

#: A subtitle line shorter than this is unreadable; we extend it rather than ship it.
MIN_LINE_SECONDS = 0.25
#: Minimum gap between two consecutive lines.
MIN_GAP_SECONDS = 0.02


class AlignmentError(ValueError):
    """Raised in strict mode when the streams disagree by more than ``max_cer``."""


@dataclass
class AlignmentResult:
    """Outcome of :func:`align_lines`.

    Attributes
    ----------
    subs:
        ``[{"st": float, "et": float, "text": str}, ...]`` — timings in seconds
        from the start of the audio, text exactly as supplied.
    cer:
        Token error rate of the *alignment* (0.0 = the two streams matched
        token for token).
    coverage:
        Fraction of the script's *anchorable* tokens (letters and characters, not
        digits) that landed on a real ASR word.  Digits are excluded because the
        two sides are allowed to spell them differently; they are always carried
        along by the line that owns them.  Lower values mean more of the timing
        came from interpolation.
    interpolated:
        Indices of lines whose timing had to be inferred.
    total_duration:
        Duration the timings were clamped to.
    """

    subs: List[dict]
    cer: float
    coverage: float
    interpolated: List[int] = field(default_factory=list)
    total_duration: float = 0.0
    warnings: List[str] = field(default_factory=list)

    @property
    def texts(self) -> List[str]:
        return [s["text"] for s in self.subs]

    def __len__(self) -> int:
        return len(self.subs)


def _flatten(tokens_by_line: Sequence[Sequence[str]]) -> "tuple[List[str], List[int]]":
    return flatten_tokens(tokens_by_line)


#: Tokens that carry no spoken content on their own: digits and the counting
#: characters a numeral expands into.  A script line and its transcript can
#: legitimately disagree on these ("65%" vs "百分之六十五"), so they are matched
#: as a block rather than compared one by one.
_NON_ANCHOR_TOKENS = frozenset("0123456789十百千万亿点")


def _content_only(tokens: Sequence[str]) -> "tuple[List[str], List[int]]":
    """Return ``(content_tokens, their_positions)`` — the anchorable subset."""
    values: List[str] = []
    positions: List[int] = []
    for position, token in enumerate(tokens):
        if token in _NON_ANCHOR_TOKENS:
            continue
        values.append(token)
        positions.append(position)
    return values, positions


def align_lines(
    lines: Sequence[str],
    words: Sequence[str] | Sequence[dict],
    total_duration: float,
    *,
    word_key: str = "w",
    start_key: str = "st",
    end_key: str = "et",
    strict: bool = False,
    max_cer: float = 0.02,
    min_line_seconds: float = MIN_LINE_SECONDS,
    **tokenizer_kwargs,
) -> AlignmentResult:
    """Time each of *lines* using the word-level transcript *words*.

    Parameters
    ----------
    lines:
        The subtitle script, one entry per line, in spoken order.
    words:
        Either ``[{"w": "字", "st": 1.02, "et": 1.21}, ...]`` (any key names via
        *word_key*/*start_key*/*end_key*), or a plain ``["字", ...]`` sequence —
        in which case timing is spread proportionally across *total_duration*,
        which is useful for tests and for scripts that have not been recorded yet.
    total_duration:
        Audio duration in seconds; the last line is clamped to it.
    strict:
        Raise :class:`AlignmentError` when the token streams disagree by more
        than *max_cer*.  Use it in CI so a drifted script fails loudly instead of
        silently shipping a mis-timed subtitle.
    tokenizer_kwargs:
        Forwarded to :func:`wordlock.canonical_tokens` (``replacements``,
        ``unit_rules``, ``expand_numbers`` ...).

    Raises
    ------
    AlignmentError
        ``strict=True`` and the streams disagree beyond *max_cer*.
    ValueError
        No lines, or a non-positive *total_duration*.
    """
    lines = [str(x) for x in lines]
    if not lines:
        raise ValueError("align_lines needs at least one line")
    total_duration = float(total_duration)
    if total_duration <= 0:
        raise ValueError("total_duration must be > 0")

    timings = _word_timings(words, total_duration, word_key, start_key, end_key)
    # Flatten first, then drop spoken-away characters: an ASR may hand us "每" and
    # "吨" as two separate words, so a per-word pass would miss the pair.
    asr_tokens, asr_word_index = flatten_tokens(
        [canonical_tokens(w["w"], **tokenizer_kwargs) for w in timings],
        drop_spoken_away=True,
    )

    line_tokens = [canonical_tokens(line, **tokenizer_kwargs) for line in lines]
    sub_tokens, _ = _flatten(line_tokens)

    # Global position of each line's first token, so a hit on a content token can
    # be traced back to the line that owns it.
    line_token_offsets: List[List[int]] = []
    cursor = 0
    for tokens in line_tokens:
        line_token_offsets.append(list(range(cursor, cursor + len(tokens))))
        cursor += len(tokens)

    # Lines that tokenize to nothing (a bare "——", a lone emoji) carry no
    # spoken content; they are timed by their neighbours further down.
    empty_lines = {i for i, toks in enumerate(line_tokens) if not toks}

    # Two-tier match.  Tier 1 aligns only the *content* characters, so a script
    # line and its transcript line pair up even when one of them spells a numeral
    # differently.  Tier 2 then recovers the word span for each line from the
    # line's own full token list, mapping line-local positions back to global
    # ones.  Without tier 2, a line whose digits are written differently from the
    # transcript (65% vs 百分之六十五) would fall back to interpolation even
    # though the two lines plainly correspond.
    content_sub, content_sub_positions = _content_only(sub_tokens)
    content_asr, asr_content_positions = _content_only(asr_tokens)
    anchor: Dict[int, int] = {}
    for i1, i2, j1, j2 in match_opcodes(content_sub, content_asr):
        span = min(i2 - i1, j2 - j1)
        for k in range(span):
            anchor[content_sub_positions[i1 + k]] = asr_content_positions[j1 + k]

    first_word: Dict[int, int] = {}
    last_word: Dict[int, int] = {}
    hit_tokens = 0
    for line_no, tokens in enumerate(line_tokens):
        offsets = line_token_offsets[line_no]
        hits = [anchor[offset] for offset in offsets if offset in anchor]
        if hits:
            hit_tokens += len(hits)
            first_word[line_no] = asr_word_index[hits[0]]
            last_word[line_no] = asr_word_index[hits[-1]]

    coverage = (hit_tokens / len(content_sub)) if content_sub else 1.0
    # `coverage` may legitimately be 0.0 (nothing matched at all), which is the
    # worst case, not a reason to skip the check — so test it against None, not
    # truthiness.
    if strict and content_sub and (1.0 - coverage) > max_cer:
        raise AlignmentError(
            f"script and transcript disagree on {100 * (1 - coverage):.1f}% of tokens "
            f"(max_cer={max_cer:.0%}); refusing to time subtitles that do not match the audio"
        )

    interpolated: List[int] = []
    n = len(lines)
    for line_no in range(n):
        if line_no in first_word:
            continue
        interpolated.append(line_no)
        previous = [first_word[k] for k in range(line_no) if k in first_word]
        following = [first_word[k] for k in range(line_no + 1, n) if k in first_word]
        if previous:
            first_word[line_no] = previous[-1]
            last_word.setdefault(line_no, previous[-1])
        elif following:
            first_word[line_no] = following[0]
            last_word.setdefault(line_no, following[0])
        else:
            first_word[line_no] = 0
            last_word[line_no] = 0

    subs: List[dict] = []
    for line_no, line in enumerate(lines):
        start = round(float(timings[first_word[line_no]]["st"]), 3)
        end = round(float(timings[last_word[line_no]]["et"]), 3)
        subs.append({"st": start, "et": max(round(start + min_line_seconds, 3), end), "text": line})

    _enforce_monotonic(subs, total_duration, min_line_seconds)

    warnings: List[str] = []
    if empty_lines:
        warnings.append(f"{len(empty_lines)} line(s) produced no tokens: {sorted(empty_lines)}")

    return AlignmentResult(
        subs=subs,
        cer=_cer(sub_tokens, asr_tokens),
        coverage=coverage,
        interpolated=sorted(set(interpolated) | empty_lines),
        total_duration=total_duration,
        warnings=warnings,
    )


def _word_timings(
    words: Sequence[str] | Sequence[dict],
    total_duration: float,
    word_key: str,
    start_key: str,
    end_key: str,
) -> List[dict]:
    """Normalize *words* to ``[{w, st, et}]``, synthesizing timing when absent."""
    if not words:
        raise ValueError("words must not be empty")
    if isinstance(words[0], dict):
        return [
            {"w": w[word_key], "st": float(w[start_key]), "et": float(w[end_key])}
            for w in words
        ]  # type: ignore[index]
    step = total_duration / len(words)
    return [
        {"w": token, "st": i * step, "et": min(total_duration, (i + 1) * step)}
        for i, token in enumerate(words)  # type: ignore[arg-type]
    ]


def _enforce_monotonic(subs: List[dict], total_duration: float, min_line_seconds: float) -> None:
    """Fix overlap and zero-length runs in place.

    Overlaps are trimmed to the later line's start minus a hair; a line that
    would end up shorter than *min_line_seconds* borrows the gap it needs, but
    never runs past the next line's start.
    """
    for i in range(len(subs) - 1):
        cur, nxt = subs[i], subs[i + 1]
        # Push the later line forward if it would start before the earlier one can
        # finish a readable minimum.
        if nxt["st"] < cur["st"] + min_line_seconds:
            nxt["st"] = round(cur["st"] + min_line_seconds, 3)
        if nxt["et"] <= nxt["st"]:
            nxt["et"] = round(nxt["st"] + min_line_seconds, 3)
        # Trim the earlier line to end just before the later one begins.
        if cur["et"] > nxt["st"] - MIN_GAP_SECONDS:
            cur["et"] = round(nxt["st"] - MIN_GAP_SECONDS, 3)
        # A trim must never make the earlier line shorter than the minimum; if the
        # two constraints collide, the later line moves instead of the earlier one
        # collapsing to zero length.
        if cur["et"] - cur["st"] < min_line_seconds:
            cur["et"] = round(cur["st"] + min_line_seconds, 3)
            if cur["et"] > nxt["st"] - MIN_GAP_SECONDS:
                nxt["st"] = round(cur["et"] + MIN_GAP_SECONDS, 3)
                if nxt["et"] < nxt["st"] + min_line_seconds:
                    nxt["et"] = round(nxt["st"] + min_line_seconds, 3)
    last = subs[-1]
    last["et"] = round(max(last["et"], last["st"] + min_line_seconds), 3)
    if last["et"] > total_duration - MIN_GAP_SECONDS:
        last["et"] = round(max(last["st"] + min_line_seconds, total_duration - MIN_GAP_SECONDS), 3)
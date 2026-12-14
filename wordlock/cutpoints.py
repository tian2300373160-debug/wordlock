# -*- coding: utf-8 -*-
"""Pick shot boundaries from subtitle gaps, silence and topic switches.

A cut is only as good as its placement.  Cutting on a mid-syllable midpoint
sounds like a glitch; cutting inside the pause the speaker already left sounds
invisible.  So the candidate for every line boundary is pulled into the nearest
detected silence when one exists, and the whole set is then chosen by dynamic
programming against a shot-length policy — cheap to reason about, fully
deterministic, no random tie-breaking.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .tokenizer import canonical_tokens

__all__ = ["ShotPolicy", "CutPlan", "plan_cuts", "detect_switches"]


@dataclass(frozen=True)
class ShotPolicy:
    """How long a shot should be, and how hard to avoid breaking a phrase.

    Attributes
    ----------
    min_seconds / max_seconds:
        Hard bounds on shot length in the primary solve.
    ideal_seconds:
        Length the solver is pulled toward (quadratic cost around it).
    topic_min_seconds:
        When a cut is *required* by a topic switch, the shot may be this short —
        a wrong picture under the right words is worse than a brisk cut.
    punish_phoneme:
        Cost added to a boundary that falls outside any detected silence.
    punish_duration:
        Cost added when a shot strays outside ``ideal_seconds ± 1.0``.
    """

    min_seconds: float = 2.05
    max_seconds: float = 3.90
    ideal_seconds: float = 3.0
    topic_min_seconds: float = 1.65
    punish_phoneme: float = 2.5
    punish_duration: float = 3.0
    punish_skip_topic: float = 350.0
    taper_last_shot_seconds: float = 3.7

    def relaxed(self, factor: float) -> "ShotPolicy":
        """Return a copy with a looser window, to rescue an infeasible solve.

        *factor* < 1 shrinks the minimum shot length and grows the maximum by the
        same proportion, so successive attempts widen the feasible band instead of
        quietly narrowing it.
        """
        factor = max(0.5, min(1.0, factor))
        return ShotPolicy(
            min_seconds=round(self.min_seconds * factor, 3),
            max_seconds=round(self.max_seconds / factor, 3),
            ideal_seconds=self.ideal_seconds,
            topic_min_seconds=round(self.topic_min_seconds * factor, 3),
            punish_phoneme=self.punish_phoneme,
            punish_duration=self.punish_duration,
            punish_skip_topic=self.punish_skip_topic,
            taper_last_shot_seconds=self.taper_last_shot_seconds,
        )


@dataclass
class CutPlan:
    """Result of :func:`plan_cuts`."""

    cuts: List[float]
    on_silence: List[bool]
    topic_locked: List[bool]
    switches: List[int]
    cost: float
    passes: int
    warnings: List[str] = field(default_factory=list)

    @property
    def shot_count(self) -> int:
        return max(0, len(self.cuts) - 1)

    def durations(self) -> List[float]:
        return [round(b - a, 3) for a, b in zip(self.cuts, self.cuts[1:])]


def detect_switches(
    lines: Sequence,
    lexicon: Optional[Dict[str, Sequence[str]]] = None,
) -> List[int]:
    """Indices of lines where the *topic* changes.

    *lines* may be plain strings or subtitle dicts (anything with a ``text`` key) —
    the same input :func:`plan_cuts` accepts, so callers can pass one value to both.

    *lexicon* maps a topic label to the words that signal it, e.g.
    ``{"centrifuge": ("centrifuge", "离心机"), "shaker": ("shaker", "摇床")}``.
    When a line mentions a topic different from the last topic mentioned, the
    line starts a new shot: if the narration says "shaker" while the screen still
    shows a centrifuge, the shot is wrong no matter how well it is timed.

    The first two lines never trigger a switch — an opening sentence routinely
    names the subject, and cutting there chops the intro in half.
    """
    if not lexicon:
        return []
    labels = list(lexicon)
    keywords = {label: tuple(k.lower() for k in lexicon[label]) for label in labels}

    def as_text(line) -> str:
        if isinstance(line, str):
            return line
        if isinstance(line, dict):
            return str(line.get("text", ""))
        return str(getattr(line, "text", ""))

    def label_of(text: str) -> Optional[str]:
        hits: List[Tuple[int, str]] = []
        lowered = text.lower()
        for label in labels:
            for keyword in keywords[label]:
                position = lowered.find(keyword)
                if position >= 0:
                    hits.append((position, label))
                    break
        if not hits:
            return None
        hits.sort()
        # A line naming two topics resolves to the later one: that is where the
        # narration has arrived by the end of the line.
        return hits[-1][1]

    switches: List[int] = []
    previous: Optional[str] = None
    for index, line in enumerate(lines):
        current = label_of(as_text(line))
        if current and previous and current != previous and index >= 2:
            switches.append(index)
        if current:
            previous = current
    return switches


def plan_cuts(
    subs: Sequence[dict],
    total_duration: float,
    silences: Sequence[Tuple[float, float]] = (),
    *,
    lexicon: Optional[Dict[str, Sequence[str]]] = None,
    policy: ShotPolicy = ShotPolicy(),
    target_shots: Optional[int] = None,
) -> CutPlan:
    """Choose shot boundaries for *subs*.

    Parameters
    ----------
    subs:
        ``[{"st", "et", "text"}]`` from :func:`wordlock.align_lines`.
    total_duration:
        Audio length in seconds; becomes the final cut.
    silences:
        ``[(start, end), ...]`` real pauses, from :func:`wordlock.detect_silences`.
        Passing them is what turns "a cut near the breath" into "a cut inside
        the breath".
    lexicon:
        Optional topic vocabulary for :func:`detect_switches`.
    policy:
        Shot-length bounds.  If the solver cannot satisfy them, they are relaxed
        step by step (see :attr:`CutPlan.passes`) rather than failing the run.
    target_shots:
        Soft hint: when set, a small constant is added per shot, biasing the
        solver toward fewer, longer shots.

    Returns
    -------
    CutPlan
        ``cuts[0] == 0.0``, ``cuts[-1] == total_duration``, strictly increasing.
        ``len(cuts) - 1`` shots.
    """
    if len(subs) < 2:
        raise ValueError("plan_cuts needs at least two subtitle lines")
    total_duration = float(total_duration)

    switches = detect_switches([s["text"] for s in subs], lexicon)
    switch_lines = set(switches)

    candidates: List[Tuple[float, bool, bool]] = []
    for i in range(len(subs) - 1):
        gap_start = float(subs[i]["et"])
        gap_end = float(subs[i + 1]["st"])
        topic_locked = (i + 1) in switch_lines
        if gap_end <= gap_start:
            # Overlapping lines: still offer the boundary, at the later start.
            boundary = round(gap_end, 3)
            candidates.append((boundary, False, topic_locked))
            continue
        boundary = round((gap_start + gap_end) / 2.0, 3)
        on_silence = False
        for silence_start, silence_end in silences:
            overlap_start = max(gap_start, float(silence_start))
            overlap_end = min(gap_end, float(silence_end))
            if overlap_end - overlap_start >= 0.05:
                boundary = round((overlap_start + overlap_end) / 2.0, 3)
                on_silence = True
                break
        candidates.append((boundary, on_silence, topic_locked))

    points = [0.0] + [c[0] for c in candidates] + [total_duration]
    on_sil = [True] + [c[1] for c in candidates] + [True]
    locked = [False] + [c[2] for c in candidates] + [False]

    policies = [policy, policy.relaxed(0.92), policy.relaxed(0.85), policy.relaxed(0.78)]
    warnings: List[str] = []
    for passes, current in enumerate(policies, 1):
        cost, path = _solve(points, on_sil, locked, current, target_shots)
        if path is not None:
            cuts = [round(points[i], 3) for i in path]
            if len(cuts) != len(set(cuts)):
                warnings.append("duplicate cut points collapsed; check line spacing")
                cuts = sorted(set(cuts))
            return CutPlan(
                cuts=cuts,
                on_silence=[on_sil[i] for i in path],
                topic_locked=[locked[i] for i in path],
                switches=switches,
                cost=round(cost, 3),
                passes=passes,
                warnings=warnings,
            )
    raise ValueError(
        "no feasible cut plan: subtitles are too tightly packed for the minimum shot "
        "length. Loosen ShotPolicy or merge short lines."
    )


def _solve(
    points: Sequence[float],
    on_sil: Sequence[bool],
    locked: Sequence[bool],
    policy: ShotPolicy,
    target_shots: Optional[int],
):
    """Dynamic program over cut points; returns ``(cost, path)`` or ``(inf, None)``."""
    inf = float("inf")
    n = len(points)
    best: List[Tuple[float, int]] = [(inf, -1)] * n
    best[0] = (0.0, -1)

    for i in range(1, n):
        for j in range(i):
            if best[j][0] == inf:
                continue
            length = points[i] - points[j]
            minimum = policy.topic_min_seconds if (locked[i] or locked[j]) else policy.min_seconds
            if length < minimum or length > policy.max_seconds:
                continue
            if j == 0 and length < min(1.95, policy.min_seconds * 0.95):
                continue  # the opening shot gets a little more room
            skipped = sum(1 for k in range(j + 1, i) if locked[k])
            cost = best[j][0]
            cost += ((length - policy.ideal_seconds) ** 2) * 0.4
            cost += skipped * policy.punish_skip_topic
            if not on_sil[i]:
                cost += policy.punish_phoneme
            if length < policy.ideal_seconds - 0.9 or length > policy.ideal_seconds + 1.1:
                cost += policy.punish_duration
            if i == n - 1 and length > policy.taper_last_shot_seconds:
                cost += 5.0  # keep the final shot tight
            if target_shots:
                cost += 0.2
            if cost < best[i][0]:
                best[i] = (cost, j)

    if best[n - 1][0] == inf:
        return inf, None
    path = []
    cursor = n - 1
    while cursor >= 0:
        path.append(cursor)
        cursor = best[cursor][1]
    path.reverse()
    return best[n - 1][0], path
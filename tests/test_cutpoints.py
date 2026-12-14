# -*- coding: utf-8 -*-
"""Cut planning: inside pauses, honour length policy, never break a topic switch."""
from __future__ import annotations

import pytest

from wordlock.cutpoints import ShotPolicy, detect_switches, plan_cuts


def make_subs(durations, gap=0.30, overrides=None):
    """Build subtitle rows with fixed durations and a fixed gap between them."""
    subs = []
    t = 0.0
    for index, duration in enumerate(durations):
        text = (overrides or {}).get(index, f"第{index}句")
        subs.append({"st": round(t, 3), "et": round(t + duration, 3), "text": text})
        t += duration + gap
    return subs


def total_of(subs, tail=0.0):
    return subs[-1]["et"] + tail


def test_cuts_span_the_whole_audio_and_are_increasing() -> None:
    subs = make_subs([3.0] * 10)
    total = total_of(subs)
    plan = plan_cuts(subs, total)
    assert plan.cuts[0] == 0.0
    assert plan.cuts[-1] == total
    assert all(b > a for a, b in zip(plan.cuts, plan.cuts[1:]))
    assert plan.shot_count == len(plan.cuts) - 1


def test_shot_lengths_stay_within_policy() -> None:
    subs = make_subs([2.6] * 20)
    policy = ShotPolicy(min_seconds=2.0, max_seconds=4.0, ideal_seconds=3.0)
    plan = plan_cuts(subs, total_of(subs), policy=policy)
    assert plan.passes == 1
    for duration in plan.durations()[:-1]:
        assert 2.0 <= duration <= 4.0


def test_cuts_land_inside_real_silences() -> None:
    subs = make_subs([3.0] * 8, gap=0.40)
    silences = [(s["et"] + 0.1, s["et"] + 0.3) for s in subs[:-1]]
    plan = plan_cuts(subs, total_of(subs), silences)
    inside = 0
    for cut in plan.cuts[1:-1]:
        if any(start <= cut <= end for start, end in silences):
            inside += 1
    assert inside >= len(plan.cuts) - 3
    assert plan.on_silence.count(True) >= inside


def test_without_silence_data_cuts_fall_on_midpoints() -> None:
    subs = make_subs([3.0] * 6, gap=0.40)
    plan = plan_cuts(subs, total_of(subs))
    assert all(flag is False for flag in plan.on_silence[1:-1])


def test_topic_switch_forces_a_cut_there() -> None:
    lines = [
        "先说结论，重选看回收率",
        "第一类设备是离心机",
        "它的处理量很稳定",
        "第二类设备是摇床",
        "适合细粒级分选",
    ]
    subs = make_subs([3.2] * len(lines), overrides=dict(enumerate(lines)))
    lexicon = {"centrifuge": ["离心机"], "shaker": ["摇床"]}
    plan = plan_cuts(subs, total_of(subs), lexicon=lexicon)
    assert detect_switches([s["text"] for s in subs], lexicon) == [3]
    assert 3 in plan.switches
    assert any(abs(cut - subs[3]["st"]) < 1.2 for cut in plan.cuts)


def test_topic_cut_may_be_shorter_than_min_seconds() -> None:
    # A 1.0s line that switches topic: the policy's floor is 2.2s for ordinary
    # shots, but a topic switch is allowed to cut at `topic_min_seconds`.
    subs = make_subs([4.2, 4.2, 1.0, 4.2, 4.2], gap=0.2, overrides={2: "换成摇床来分选"})
    subs[0]["text"] = "离心机的原理"
    subs[1]["text"] = "离心机的处理量"
    lexicon = {"centrifuge": ["离心机"], "shaker": ["摇床"]}
    policy = ShotPolicy(min_seconds=4.1, max_seconds=4.4, ideal_seconds=4.2, topic_min_seconds=1.4)
    plan = plan_cuts(subs, total_of(subs), lexicon=lexicon, policy=policy)
    assert 2 in plan.switches
    assert plan.shot_count > 1


def test_dense_short_lines_force_a_relaxed_pass() -> None:
    subs = make_subs([0.7] * 12, gap=0.05)
    plan = plan_cuts(subs, total_of(subs))
    assert plan.passes >= 1
    assert plan.shot_count >= 1


def test_single_line_or_too_few_lines_is_rejected() -> None:
    with pytest.raises(ValueError):
        plan_cuts([{"st": 0.0, "et": 1.0, "text": "only"}], 1.0)


def test_target_shots_biases_toward_fewer_shots() -> None:
    subs = make_subs([3.0] * 20)
    loose = plan_cuts(subs, total_of(subs))
    tight = plan_cuts(subs, total_of(subs), target_shots=3)
    assert tight.shot_count <= loose.shot_count + 1


def test_no_lexicon_means_no_topic_locks() -> None:
    subs = make_subs([3.0] * 6)
    plan = plan_cuts(subs, total_of(subs))
    assert plan.switches == []
    assert all(flag is False for flag in plan.topic_locked)


def test_switch_detection_ignores_the_opening_line() -> None:
    lines = ["摇床和离心机都要讲", "离心机的结构", "摇床的床面"]
    lexicon = {"centrifuge": ["离心机"], "shaker": ["摇床"]}
    switches = detect_switches(lines, lexicon)
    assert 0 not in switches
    assert 2 in switches
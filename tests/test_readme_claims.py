"""Execute every claim the README makes, so docs cannot drift away from the code.

Anything advertised in README.md — a Python snippet, a CLI invocation, an output
format — is exercised here against the shipped demo fixtures.  If a future change
alters behaviour, this file fails before a reader ever hits the discrepancy.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "wordlock", *args],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
    )


@pytest.fixture(scope="module")
def demo():
    script = [ln.strip() for ln in (DEMO / "script.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
    payload = json.loads((DEMO / "asr.json").read_text(encoding="utf-8"))
    words = payload["words"]
    duration = float(payload.get("duration") or words[-1]["et"] + 0.1)
    return script, words, duration


def test_thirty_second_example(demo):
    from wordlock import align_lines, to_srt

    script, words, duration = demo
    result = align_lines(script, words, duration, strict=True)
    assert result.cer == 0.0
    assert result.coverage == 1.0

    srt = to_srt(result.subs)
    # The example shows the final script's wording, never the transcript's.
    assert "负200目占80%" in srt
    assert "百分之八十" not in srt


def test_all_three_formats_emit_their_headers(demo):
    from wordlock import align_lines, to_ass, to_vtt

    script, words, duration = demo
    result = align_lines(script, words, duration)
    assert to_vtt(result.subs).startswith("WEBVTT")
    assert "[Events]" in to_ass(result.subs)


def test_adapter_claims(demo):
    from wordlock import align_lines, words_from_records, words_from_whisper

    script, words, duration = demo
    records = [{"text": w["w"], "begin": w["st"], "end": w["et"]} for w in words]

    reshaped = words_from_records(records, word_key="text", start_key="begin", end_key="end")
    assert len(reshaped) == len(words)

    # The README promises the raw dicts work directly, without an adapter.
    direct = align_lines(script, records, duration, word_key="text", start_key="begin", end_key="end")
    assert direct.cer == 0.0

    # Whisper nests words under segments and pads tokens with a leading space;
    # a segment without word timings must fall back to its own span, not vanish.
    segments = [
        {
            "text": "".join(w["w"] for w in words[:10]),
            "start": words[0]["st"],
            "end": words[9]["et"],
            "words": [{"word": " " + w["w"], "start": w["st"], "end": w["et"]} for w in words[:10]],
        },
        {"text": "尾巴", "start": words[10]["st"], "end": words[11]["et"]},
    ]
    expanded = words_from_whisper(segments)
    assert len(expanded) == 11
    assert expanded[0]["w"] == "给"
    assert expanded[-1]["w"] == "尾巴"


def test_cut_planning_claims(demo):
    from wordlock import ShotPolicy, align_lines, detect_switches, plan_cuts

    script, words, duration = demo
    result = align_lines(script, words, duration)
    lexicon = {"centrifuge": ["离心机"], "shaker": ["摇床"]}

    plan = plan_cuts(
        result.subs,
        duration,
        silences=[(2.0, 2.4), (4.4, 4.6)],
        lexicon=lexicon,
        policy=ShotPolicy(min_seconds=2.0, max_seconds=6.0, ideal_seconds=4.0),
    )
    assert plan.shot_count == len(plan.cuts) - 1
    assert plan.cuts[0] == 0.0
    assert abs(plan.cuts[-1] - duration) < 1e-6

    # detect_switches takes the same input as plan_cuts: subtitle dicts as well as
    # plain strings. Passing subs used to raise AttributeError.
    assert isinstance(detect_switches(result.subs, lexicon), list)
    assert isinstance(detect_switches(script, lexicon), list)


def _ffmpeg_available() -> bool:
    """The library probes media only through find_binary(), never a fixed path."""
    from wordlock import find_binary

    return find_binary("ffmpeg") is not None or find_binary("ffprobe") is not None


#: Paths that read ``--audio`` need an ffmpeg/ffprobe binary.  Without one they are
#: skipped rather than failed, so a bare checkout stays testable; CI sets
#: ``WORDLOCK_REQUIRE_FFMPEG=1`` on the job that installs ffmpeg, which turns a
#: silent skip into a hard failure and keeps the coverage honest.
requires_ffmpeg = pytest.mark.skipif(
    not _ffmpeg_available() and not os.environ.get("WORDLOCK_REQUIRE_FFMPEG"),
    reason="ffmpeg/ffprobe not installed; set WORDLOCK_REQUIRE_FFMPEG=1 to require it",
)


def test_cli_commands_as_documented(demo, tmp_path):
    script, words, duration = demo

    r = _run("check", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"), "--max-cer", "0.02")
    assert r.returncode == 0, r.stderr
    assert "cer=0.0000" in r.stdout

    # --duration must skip probing entirely, so it works with no media present.
    r = _run("align", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"),
             "--duration", f"{duration:.3f}", "--out", str(tmp_path / "d.srt"), "--strict")
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "d.srt").exists()


@requires_ffmpeg
def test_cli_media_paths_as_documented(demo, tmp_path):
    """The ``--audio`` invocations in the README, which need ffmpeg/ffprobe."""
    script, words, duration = demo

    r = _run("align", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"),
             "--audio", str(DEMO / "voice.wav"), "--out", str(tmp_path / "o.srt"), "--strict", "--max-cer", "0.02")
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "o.srt").exists()

    # Format follows the output suffix when --format is omitted.
    r = _run("align", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"),
             "--audio", str(DEMO / "voice.wav"), "--out", str(tmp_path / "o.vtt"), "--strict")
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "o.vtt").read_text(encoding="utf-8").startswith("WEBVTT")

    r = _run("cuts", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"),
             "--audio", str(DEMO / "voice.wav"), "--out", str(tmp_path / "c.json"),
             "--min-shot", "1.2", "--max-shot", "3.9", "--ideal-shot", "2.5")
    assert r.returncode == 0, r.stderr
    plan = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert plan["shot_count"] >= 1
    assert len(plan["cuts"]) == plan["shot_count"] + 1

    r = _run("cuts", "--script", str(DEMO / "script.txt"), "--asr", str(DEMO / "asr.json"),
             "--audio", str(DEMO / "voice.wav"), "--out", str(tmp_path / "c2.json"), "--no-silence")
    assert r.returncode == 0, r.stderr


def test_ffmpeg_is_never_hardcoded():
    """The README promises PATH -> known roots -> env override, never a fixed path."""
    from wordlock import find_binary

    found = find_binary("ffmpeg")
    assert found is None or Path(found).exists()
    assert "C:\\ffmpeg" not in (found or "")
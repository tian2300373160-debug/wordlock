# -*- coding: utf-8 -*-
"""Command line interface: ``wordlock align`` / ``wordlock cuts`` / ``wordlock check``.

Inputs are plain files so the tool composes with anything:

* ``--script``  one subtitle line per file line (blank lines ignored)
* ``--asr``     JSON: ``{"words": [{"w","st","et"}, ...]}`` or a bare list of such dicts
* ``--audio``   media file, only needed to measure duration / find pauses
* ``--topic``   JSON lexicon, e.g. ``{"centrifuge": ["centrifuge", "离心机"]}``
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .align import align_lines
from .adapters import words_from_records, words_from_whisper
from .cutpoints import ShotPolicy, plan_cuts
from .formats import write_subtitles
from .media import probe_duration
from .silence import detect_silences
from .tokenizer import canonical_tokens, flatten_tokens


def _read_script(path: str) -> List[str]:
    return [line.strip() for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _read_asr(path: str) -> List[dict]:
    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        if "words" in payload:
            return words_from_records(payload["words"], "w", "st", "et")
        if "segments" in payload:
            return words_from_whisper(payload["segments"])
        raise SystemExit("--asr JSON must contain 'words' or 'segments'")
    return words_from_records(payload, "w", "st", "et")


def _read_topic(path: Optional[str]) -> Optional[Dict[str, Sequence[str]]]:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _cmd_align(args) -> int:
    script = _read_script(args.script)
    words = _read_asr(args.asr)
    duration = float(args.duration) if args.duration else probe_duration(args.audio)
    result = align_lines(
        script, words, duration,
        strict=args.strict,
        max_cer=args.max_cer,
        replacements=_load_json(args.replacements),
    )
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(
        f"lines={len(result.subs)} cer={result.cer:.4f} "
        f"coverage={result.coverage:.2%} interpolated={len(result.interpolated)} duration={duration:.2f}s"
    )
    if result.interpolated:
        print(f"  interpolated lines: {result.interpolated}", file=sys.stderr)
    write_subtitles(result.subs, args.out, args.format)
    print(f"wrote {args.out}")
    return 0 if (not args.strict or result.cer <= args.max_cer) else 1


def _cmd_cuts(args) -> int:
    script = _read_script(args.script)
    words = _read_asr(args.asr)
    duration = float(args.duration) if args.duration else probe_duration(args.audio)
    result = align_lines(script, words, duration, replacements=_load_json(args.replacements))
    silences = []
    if args.audio and not args.no_silence:
        try:
            silences = detect_silences(args.audio, noise_db=args.noise_db, min_duration=args.min_gap)
        except (FileNotFoundError, RuntimeError) as exc:
            print(f"warning: no silence data ({exc}); cutting on midpoints", file=sys.stderr)
    policy = ShotPolicy(
        min_seconds=args.min_shot, max_seconds=args.max_shot, ideal_seconds=args.ideal_shot,
        topic_min_seconds=min(args.min_shot, 1.65),
    )
    plan = plan_cuts(
        result.subs, duration, silences,
        lexicon=_read_topic(args.topic), policy=policy, target_shots=args.target_shots,
    )
    payload = {
        "cuts": plan.cuts,
        "shot_count": plan.shot_count,
        "durations": plan.durations(),
        "on_silence": plan.on_silence,
        "topic_locked": plan.topic_locked,
        "switches": plan.switches,
        "cost": plan.cost,
        "passes": plan.passes,
        "silences": [list(s) for s in silences],
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"shots={plan.shot_count} passes={plan.passes} cost={plan.cost:.2f} written={args.out}")
    if plan.warnings:
        for warning in plan.warnings:
            print(f"warning: {warning}", file=sys.stderr)
    return 0


def _cmd_check(args) -> int:
    script = _read_script(args.script)
    words = _read_asr(args.asr)
    replacements = _load_json(args.replacements)
    script_tokens = [t for line in script for t in canonical_tokens(line, replacements=replacements)]
    # Build the transcript stream the same way align_lines does: flatten every
    # word first, then drop spoken-away characters across word boundaries.
    asr_stream, _ = flatten_tokens(
        [canonical_tokens(word["w"], replacements=replacements) for word in words],
        drop_spoken_away=True,
    )
    asr_tokens = asr_stream
    from .tokenizer import cer

    value = cer(script_tokens, asr_tokens)
    print(f"tokens={len(script_tokens)} vs {len(asr_tokens)} cer={value:.4f}")
    if value > args.max_cer:
        print("FAIL: script and transcript disagree", file=sys.stderr)
        return 1
    print("OK: script and transcript agree at token level")
    return 0


def _load_json(path: Optional[str]) -> Optional[dict]:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wordlock", description="Lock subtitles to word timestamps; plan deterministic cuts.")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--script", required=True, help="subtitle script, one line per line")
        p.add_argument("--asr", required=True, help="ASR JSON with word timings")
        p.add_argument("--audio", help="media file used to measure duration / pauses")
        p.add_argument("--duration", type=float, help="override duration in seconds (skips probing)")
        p.add_argument("--replacements", help="JSON dict of extra character equivalences")

    p_align = sub.add_parser("align", help="time lines and write a subtitle file")
    common(p_align)
    p_align.add_argument("--out", required=True)
    p_align.add_argument("--format", default=None, help="srt | vtt | ass (default: from --out suffix)")
    p_align.add_argument("--strict", action="store_true", help="fail when the streams disagree")
    p_align.add_argument("--max-cer", type=float, default=0.02)
    p_align.set_defaults(func=_cmd_align)

    p_cuts = sub.add_parser("cuts", help="plan shot boundaries, write JSON")
    common(p_cuts)
    p_cuts.add_argument("--out", required=True)
    p_cuts.add_argument("--topic", help="JSON lexicon for topic switches")
    p_cuts.add_argument("--target-shots", type=int)
    p_cuts.add_argument("--min-shot", type=float, default=2.05)
    p_cuts.add_argument("--max-shot", type=float, default=3.90)
    p_cuts.add_argument("--ideal-shot", type=float, default=3.0)
    p_cuts.add_argument("--noise-db", type=float, default=-32.0)
    p_cuts.add_argument("--min-gap", type=float, default=0.14)
    p_cuts.add_argument("--no-silence", action="store_true")
    p_cuts.set_defaults(func=_cmd_cuts)

    p_check = sub.add_parser("check", help="verify the script and transcript agree")
    common(p_check)
    p_check.add_argument("--max-cer", type=float, default=0.02)
    p_check.set_defaults(func=_cmd_check)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
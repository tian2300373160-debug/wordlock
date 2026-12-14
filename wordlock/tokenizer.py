# -*- coding: utf-8 -*-
"""Screen text  ->  spoken token stream.

Why this module exists
----------------------
A subtitle line is *written*; the recording is *spoken*. They disagree on every
line that contains a numeral, a unit or a percentage:

===============  ===============================  ==================================
subtitle         transcript                        tokens (both sides, canonical)
===============  ===============================  ==================================
``65%``          ``百分之六十五``                    ``百 分 之 6 十 5``
``-200目``       ``负二百目``                        ``负 2 百 目``
``1.5mm``        ``一点五毫米``                      ``1 点 5 毫 米``
``300~500g/t``   ``三百到五百克吨``                  ``3 百 到 5 百 克 吨``
===============  ===============================  ==================================

Punctuation is dropped on both sides: nobody pronounces a comma, so a comma
never appears in the token stream to disagree about.

So we do not compare text to text.  We normalize both sides into one canonical
token alphabet and diff *that*.  Every rule here is a pure, ordered regex pass:
same input, same tokens, same output — no model, no randomness, no network.
"""
from __future__ import annotations

import difflib
import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "CN_DIGITS",
    "DEFAULT_UNIT_RULES",
    "normalize_text",
    "tokenize",
    "canonical_tokens",
    "cer",
]

CN_DIGITS = {
    "零": "0", "〇": "0", "一": "1", "二": "2", "两": "2", "三": "3", "四": "4",
    "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
}

#: Ordered ``(pattern, replacement)`` pairs.  Applied before numeral expansion.
#: Extend or replace via ``normalize_text(text, unit_rules=...)``.
DEFAULT_UNIT_RULES: Tuple[Tuple[str, str], ...] = (
    # percent, including ranges:  15% / 15~18%
    (r"(\d+(?:\.\d+)?)\s*[~–—\-]\s*(\d+(?:\.\d+)?)\s*%", r" 百分之 \1 到 \2 "),
    (r"(\d+(?:\.\d+)?)\s*%", r" 百分之 \1 "),
    # numeric range / tilde
    (r"(\d+(?:\.\d+)?)\s*[~–—\-]\s*(\d+(?:\.\d+)?)", r" \1 到 \2 "),
    # leading minus (a negative number, not a hyphen inside a word); the digits
    # stay intact so that -200 reads 负 2 百, not 负 2 0 0
    (r"(?<![A-Za-z0-9])-\s*(\d+(?:\.\d+)?)", r" 负 \1 "),
    # density / concentration
    (r"g/cm[³3]", " 克 立方厘米 "),
    (r"g/cm3", " 克 立方厘米 "),
    (r"(?:μ|µ)g/L", " 微克 升 "),
    (r"mg/L", " 毫克 升 "),
    # pressure
    (r"MPa", " 兆帕 "),
    (r"kPa", " 千帕 "),
    (r"(?<![A-Za-z])Pa(?![A-Za-z])", " 帕 "),
    # length — longest suffixes first, so "mm" never falls through to "m"
    (r"μm|µm|(?<![A-Za-z])um(?![A-Za-z])", " 微米 "),
    (r"km", " 千米 "),
    (r"cm", " 厘米 "),
    (r"(\d)\s*mm(?![A-Za-z])", r"\1 毫米 "),
    (r"(\d)\s*km(?![A-Za-z])", r"\1 千米 "),
    (r"(\d)\s*cm(?![A-Za-z])", r"\1 厘米 "),
    (r"(\d)\s*m(?![A-Za-z])", r"\1 米 "),
    # volume
    (r"m3|m³", " 立方 米 "),
    # rate / ratio
    (r"kg/t", " 千克 吨 "),
    (r"g/t", " 克 吨 "),
    (r"吨\s*/\s*小时", " 吨 小时 "),
    (r"t/h", " 吨 小时 "),
    (r"m3/h", " 立方 米 小时 "),
    (r"m/s", " 米 秒 "),
    (r"r/min|(?<![A-Za-z])rpm(?![A-Za-z])", " 转 "),
    (r"(?<![A-Za-z])pH(?![A-Za-z])", " ph "),
    # temperature
    (r"℃|°C", " 度 "),
)

#: ``每`` is written but swallowed in speech: "每吨 300 克" -> "吨 300 克".
DEFAULT_WORD_RULES = ((r"每(升|吨|分|秒|小时|千克|克|米)", r"\1"),)

#: Unit heads that make a preceding ``每`` unspoken.  Needed because an ASR may
#: emit ``每`` and ``吨`` as two separate words, so the two-character rewrite rule
#: above never sees them together.
_SWALLOWED_AFTER = frozenset("升吨分秒克米千毫")
_SWALLOWED_BEFORE = "每"


def _drop_spoken_away(tokens: List[str]) -> List[str]:
    """Remove tokens that the unit rule would have eaten had they been adjacent.

    Applied inside :func:`tokenize`, which handles the common case where ``每`` and
    the unit are in the same string.  Streams built word-by-word (an ASR emits
    ``每`` and ``吨`` as separate tokens) need :func:`drop_spoken_away_stream`,
    which also keeps the token→word ownership map in step.
    """
    result: List[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token == _SWALLOWED_BEFORE and following and following[0] in _SWALLOWED_AFTER:
            index += 1
            continue
        result.append(token)
        index += 1
    return result


def flatten_tokens(
    tokens_by_item: Sequence[Sequence[str]], *, drop_spoken_away: bool = False
) -> "tuple[List[str], List[int]]":
    """Concatenate per-item token lists, optionally dropping spoken-away chars.

    Returns ``(tokens, owner)`` where ``owner[i]`` is the index of the item that
    produced ``tokens[i]``.  Dropping happens *after* concatenation so that a
    ``每`` at the end of one ASR word and its unit at the start of the next are
    handled as the single unit a speaker pronounced.
    """
    flat: List[str] = []
    owner: List[int] = []
    for item_index, tokens in enumerate(tokens_by_item):
        for token in tokens:
            flat.append(token)
            owner.append(item_index)
    if drop_spoken_away:
        return drop_spoken_away_stream(flat, owner)
    return flat, owner


def drop_spoken_away_stream(
    tokens: Sequence[str], owners: Sequence = ()
) -> "tuple[List[str], List[int]]":
    """Strip spoken-away ``每`` from a flattened stream, keeping ownership aligned.

    Returns ``(tokens, owners)``.  When *owners* is omitted an empty index list is
    returned, so callers that only need the token stream can ignore it.
    """
    kept_tokens: List[str] = []
    kept_owners: List = []
    for index, token in enumerate(tokens):
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token == _SWALLOWED_BEFORE and following and following[0] in _SWALLOWED_AFTER:
            continue
        kept_tokens.append(token)
        if index < len(owners):
            kept_owners.append(owners[index])
    return kept_tokens, kept_owners


def _int_to_spoken(n_str: str) -> str:
    """Expand an integer into the tokens a speaker actually utters.

    ``25`` -> ``2 十 5``, ``30`` -> ``3 十``, ``18`` -> ``十 8``, ``200`` -> ``2 百``,
    ``1200`` -> ``1 千 2 百``.

    Three deliberate special cases:

    * a leading zero is read digit by digit (``0451`` -> ``0 4 5 1``);
    * a 4-digit value that is a round quantity gets place value (``1200`` ->
      ``1 千 2 百``), while any other 4-digit value — a year, a model number, a
      code — is read digit by digit (``2026`` -> ``2 0 2 6``);
    * anything longer than four digits is read digit by digit too.
    """
    if not n_str.isdigit():
        return n_str
    if len(n_str) > 1 and n_str.startswith("0"):
        return " ".join(n_str)
    value = int(n_str)
    if value < 10:
        return str(value)
    if value < 20:
        return "十" if value == 10 else f"十 {value - 10}"

    def _up_to_999(number: int) -> str:
        if number < 10:
            return str(number)
        if number < 20:
            return "十" if number == 10 else f"十 {number - 10}"
        if number < 100:
            tens, units = divmod(number, 10)
            return f"{tens} 十" if units == 0 else f"{tens} 十 {units}"
        hundreds, rest = divmod(number, 100)
        if rest == 0:
            return f"{hundreds} 百"
        if rest < 10:
            return f"{hundreds} 百 0 {rest}"
        return f"{hundreds} 百 {_up_to_999(rest)}"

    if value < 1000:
        return _up_to_999(value)
    if len(n_str) == 4:
        # Round quantities (multiples of 100) are spoken with place value:
        # 1200 -> 1 千 2 百, 3000 -> 3 千.  Anything else in the 4-digit range is
        # almost always a year, a model number or a code, and is spoken digit by
        # digit: 2026 -> 2 0 2 6, 1080 -> 1 0 8 0.
        if value % 100 == 0:
            thousands, rest = divmod(value, 1000)
            head = "1 千" if thousands == 1 else f"{thousands} 千"
            return head if rest == 0 else f"{head} {_up_to_999(rest)}"
        return " ".join(n_str)
    return " ".join(n_str)


def _num_repl(match: "re.Match[str]") -> str:
    s = match.group(0)
    if "." in s:
        whole, frac = s.split(".", 1)
        return f" {_int_to_spoken(whole)} 点 {' '.join(frac)} "
    return f" {_int_to_spoken(s)} "


def normalize_text(
    text: object,
    *,
    unit_rules: Optional[Sequence[Tuple[str, str]]] = None,
    word_rules: Optional[Sequence[Tuple[str, str]]] = None,
    replacements: Optional[Dict[str, str]] = None,
    expand_numbers: bool = True,
) -> str:
    """Rewrite *text* so that written and spoken forms collapse onto one alphabet.

    Parameters
    ----------
    unit_rules:
        ``(regex, replacement)`` pairs applied in order.  Defaults to
        :data:`DEFAULT_UNIT_RULES`.  Pass ``()`` to disable unit handling.
    word_rules:
        Character/short-phrase rules applied after *unit_rules*.
        Defaults to :data:`DEFAULT_WORD_RULES`.
    replacements:
        Extra character equivalences for known ASR variants, e.g.
        ``{"黏": "粘", "较正": "校正"}``.  Domain dialects belong here, not in
        the library core.
    expand_numbers:
        Expand Arabic numerals into spoken tokens (``65`` -> ``6 十 5``).
        Disable when both sides are already the same script and you only want
        case/unit folding.
    """
    s = str(text)
    for pattern, repl in (unit_rules if unit_rules is not None else DEFAULT_UNIT_RULES):
        s = re.sub(pattern, repl, s, flags=re.IGNORECASE)
    for pattern, repl in (word_rules if word_rules is not None else DEFAULT_WORD_RULES):
        s = re.sub(pattern, repl, s, flags=re.IGNORECASE)
    for src, dst in (replacements or {}).items():
        s = s.replace(src, dst)
    if expand_numbers:
        s = re.sub(r"\d+(?:\.\d+)?", _num_repl, s)
    return s


_TOKEN_RE = re.compile(r"[A-Za-z]+|\d|[\u3400-\u4dbf\u4e00-\u9fff]")


def tokenize(
    text: object,
    *,
    lowercase: bool = True,
    expand_numbers: bool = True,
    **normalize_kwargs,
) -> List[str]:
    """Return the canonical token list for *text*.

    Numbers become digit tokens, so ``65%`` and ``百分之六十五`` produce the
    identical list ``["6", "十", "5", "%"]``.
    """
    normalized = normalize_text(text, expand_numbers=expand_numbers, **normalize_kwargs)
    tokens = _TOKEN_RE.findall(normalized)
    if lowercase:
        tokens = [t.lower() for t in tokens]
    return _drop_spoken_away(tokens)


def canonical_tokens(text: object, **kwargs) -> List[str]:
    """Tokenize, then fold Chinese digit characters onto their Arabic twins."""
    kwargs.setdefault("expand_numbers", True)
    return [CN_DIGITS.get(t, t) for t in tokenize(text, **kwargs)]


def cer(reference: Sequence[str], hypothesis: Sequence[str]) -> float:
    """Character (token) error rate between two token sequences.

    ``0.0`` means the two streams are identical — the definition of "subtitles
    match the recording word for word".  Implemented with an edit-distance DP so
    the number is exact, not approximated by a diff heuristic.
    """
    ref, hyp = list(reference), list(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / len(ref)


def match_opcodes(reference: Sequence[str], hypothesis: Sequence[str], include_replace: bool = False):
    """Yield ``(i1, i2, j1, j2)`` spans where the two sequences line up.

    Only ``equal`` runs are yielded by default.  ``replace`` runs are Unicode
    diff *substitutions*, not matches: treating them as hits would let two
    unrelated sentences report 100% agreement, which is exactly the failure this
    library exists to prevent.  Set *include_replace* only for diagnostics.
    """
    matcher = difflib.SequenceMatcher(None, list(reference), list(hypothesis), autojunk=False)
    wanted = ("equal", "replace") if include_replace else ("equal",)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in wanted:
            yield i1, i2, j1, j2
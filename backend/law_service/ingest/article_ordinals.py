"""Read article headings that write their number as a word: "المادة الحادية عشرة"."""
from __future__ import annotations

import re

_AR = "\u0621-\u064A"
_UNITS = {
    r"[أا]ول[ىي]": 1, r"ثاني[ةه]": 2, r"ثالث[ةه]": 3, r"رابع[ةه]": 4, r"خامس[ةه]": 5,
    r"سادس[ةه]": 6, r"سابع[ةه]": 7, r"ثامن[ةه]": 8, r"تاسع[ةه]": 9, r"عاشر[ةه]": 10, r"حادي[ةه]": 1,
}
_TENS = {
    r"عشر[وي]ن": 20, r"ثلاث[وي]ن": 30, r"[أا]ربع[وي]ن": 40, r"خمس[وي]ن": 50,
    r"ست[وي]ن": 60, r"سبع[وي]ن": 70, r"ثمان[وي]ن": 80, r"تسع[وي]ن": 90,
}
_ORDINAL_HEADING_RE = re.compile(
    rf"(?m)^[ \t*\-–—ـ(/]*(?:الماد[ةه]|ماد[ةه])[ \t]+(?:"
    rf"ال(?P<unit>{'|'.join(_UNITS)})(?:[ \t]+(?P<teen>عشر[ةه]?)|[ \t]+و[ \t]?ال(?P<tens>{'|'.join(_TENS)}))?"
    rf"|ال(?P<round>{'|'.join(_TENS)})"
    rf")(?![{_AR}])(?P<hundred>[ \t]+بعد[ \t]+الم(?:ائ|ئ)[ةه](?![{_AR}]))?[ \t]*[:\-–—/.)*]*"
)


def _value(word: str | None, names: dict[str, int]) -> int:
    return next((value for name, value in names.items() if word and re.fullmatch(name, word)), 0)


def _number(match: re.Match[str]) -> int:
    hundred = 100 if match.group("hundred") else 0
    if match.group("round"):
        return hundred + _value(match.group("round"), _TENS)
    unit = _value(match.group("unit"), _UNITS)
    return hundred + unit + (10 if match.group("teen") else 0) + _value(match.group("tens"), _TENS)


def ordinal_heading_candidates(text: str) -> tuple[tuple[re.Match[str], int], ...]:
    """Return every line that opens with "المادة" and a number word, with the number."""
    return tuple((match, _number(match)) for match in _ORDINAL_HEADING_RE.finditer(text))

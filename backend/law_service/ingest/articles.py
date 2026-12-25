"""Split cleaned law text into real articles, with an unsplit fallback."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from law_service.ingest.article_ordinals import ordinal_heading_candidates

UNSPLIT_ARTICLE_NUMBER = "unsplit"
_LONG_UNSPLIT_CHARS = 8000

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PUNCT = r"[\s\(\)\[\]\{\}:./\\\-–—ـ_،,\u200c\u00ad\u064B-\u0652]*"

# Line-start article headers, including `المادة (:)1`, `المادة ـ 2`, `المادة – – 1`,
# `/مادة / 1`, and `(المادة )1`.
_ARTICLE_HEADER_RE = re.compile(
    r"(?m)^[ \t]*(?:[\(/\"«“]\s*|[-–—][ \t]+)?(?:الـ*مادّ?ة|مادّ?ة)"
    + _PUNCT
    + r"(\d{1,4})"
    + r"(?:\s*/\s*)?"
    + r"(?:"
    + _PUNCT
    + r")?"
    + r"(?:\s*(مكرر(?:[ \t]*\d+(?!\d|[ \t]*[-–—ـ]))?))?"
)

# Mid-line headings that are not bare citations: `المادة ( )62يتولى`, `المادة-2-`.
_PAREN_HEADER_RE = re.compile(
    r"(?:الـ*مادّ?ة|مادّ?ة)\s*"
    r"(?:"
    r"\(\s*:?\s*\)"
    r"|\(\s*\d{1,4}\s*\)"
    r")"
    r"[ \t]*(\d{1,4})"
    r"(?:\s*(مكرر(?:[ \t]*\d+(?!\d|[ \t]*[-–—ـ]))?))?"
)
_DASHED_MIDLINE_RE = re.compile(
    r"(?:الـ*مادّ?ة|مادّ?ة)\s*[-–—ـ]\s*(\d{1,4})\s*[-–—ـ]"
    r"(?:\s*(مكرر(?:[ \t]*\d+(?!\d|[ \t]*[-–—ـ]))?))?"
)
_WRAPPED_HEADER_RE = re.compile(
    r"\(\s*(?:الـ*مادّ?ة|مادّ?ة)\s*\)?\s*"
    + _PUNCT
    + r"(\d{1,4})"
    r"(?:\s*(مكرر(?:[ \t]*\d+(?!\d|[ \t]*[-–—ـ]))?))?"
)
# "تعدل المواد وفق الآتي: المادة /116/ أعضاء الهيئة ...": the new text starts on the same line.
_ANNOUNCED_HEADER_RE = re.compile(r"(?<=:)[ \t]*(?:الـ*مادّ?ة|مادّ?ة)[ \t]*/[ \t]*(\d{1,4})[ \t]*/")
_AR = "\u0621-\u064A"
_LAW_NOUN = (
    r"(?:ال)?(?:قانون|مرسوم|قرار|نظام|دستور|اتفاقية|لائحة|تعليمات|مشروع|عقد|بلاغ)|"
    r"هذا|هذه|ذات|نفس|أحكام|احكام|الاحكام|الأحكام"
)
# "المادة 6 من هذا القانون" is always a citation. "المادة 533 من قتل إنساناً" is an article.
_CITED_LAW_TAIL_RE = re.compile(rf"^[\s\)\]/]*(?:من\s*(?:{_LAW_NOUN})(?![{_AR}])|(?:أعلاه|اعلاه|أعاله|اعاله)(?![{_AR}]))")
# These follow a cited number, but an article can also begin with them.
_CITATION_TAIL_RE = re.compile(
    r"^\s*(?:"
    r"من|هذه|هذا|السابق(?:ة)?|المذكور(?:ة)?|المعدلة|نفسه(?:ا)?|ذاتها|رقم|بعنوان|"
    r"(?:و?حتى|إلى|الى)\s+(?:(?:ال)?مادة|نهاية|\d)"
    r")(?:\s|$|[.،,)\d])"
)
_OPENS_WITH_WHOEVER_RE = re.compile(r"^\s*من\s")
_MAX_NUMBER_GAP = 3
_CITATION_PREFIX_RE = re.compile(
    rf"(?<![{_AR}])(?:"
    r"[وف]?(?:في|من|على|إلى|الى|عن|بموجب|وفق|وفقا|وفقاً|طبقا|طبقاً|ضمن|حتى)|"
    r"أحكام|احكام|لأحكام|لاحكام|بأحكام|هذه|"
    r"رقم|ذات|نفس|"
    r"مقدمة|البند|الفقرة|عنوان"
    r")\s*$"
)
# "تلغى المادة 82 ويستعاض عنها": the verb acts on a cited article, unless 82 is next in order.
_CHANGE_VERB_PREFIX_RE = re.compile(
    rf"(?<![{_AR}])[وف]?(?:[يت]لغى|[يت]عدل|تعديل|[يت]ضاف|[يت]ستبدل)(?:\s+(?:مطلع|نص|أحكام|احكام))?\s*$"
)
_FIRST_ARTICLE_RE = re.compile(rf"[^{_AR}]*(?:الـ*مادّ?ة|مادّ?ة){_PUNCT}1(?!\d)")
_ENACTING_FORMULA_RE = re.compile(r"(?:يرسم|يصدر|يقرر|قرر)\s*ما\s*(?:يلي|يأتي|ياتي)")
# A page break can leave the word "المادة" alone on the line above its heading,
# and some pages print it twice: "المادة المادة - 209".
_STRAY_HEADER_WORD_RE = re.compile(r"(?:^|\n)[ \t]*(?:الـ*مادّ?ة|مادّ?ة)(?:[ \t]*\n\s*|[ \t]+)$")


# "المادة 109: 1- ..." is often extracted as "المادة -1 :109 ...": the first clause
# marker lands before the article number.
_CLAUSE_BEFORE_NUMBER_RE = re.compile(r"[ \t]*[-–—:/)]*[ \t]*[-–—:/)]*[ \t]*(\d{1,4})(?!\d)[ \t]*[-–—/:]?")


# Damaged spellings of المادة, accepted only for a number that is missing in sequence.
_DAMAGED_LINE_WORD = (
    r"ا\s?لمادة|ال\s?مادة|الماد\s?ة|الـ*مـ*ادة|ةالماد|دةالما|لمادةا|لمادة|"
    r"الماددة|المادل|الماد|المدة|مادة"
)
_GLUED_CITATION_RE = re.compile(
    rf"(?<![{_AR}])[وف]?(?:[بلك]|لل|بال|وال|فال|كال|ال|من|في|على|عن|إلى|الى|أحكام|لأحكام|بأحكام)$"
)
_MAX_FILLED_GAP = 10


@dataclass(frozen=True)
class _Heading:
    start: int
    end: int
    number: int
    mukarrar: str | None = None
    lead: str = ""


@dataclass(frozen=True)
class ArticleSplit:
    articles: tuple[tuple[str, str], ...]
    unsplit: bool


def _article_number(number: int, mukarrar: str | None) -> str:
    base = str(number)
    if not mukarrar:
        return base
    extra = re.sub(r"\s+", "", mukarrar.translate(_DIGIT_MAP))
    return f"{base}{extra}"


def _overlaps(match: re.Match[str], occupied: list[tuple[int, int]]) -> bool:
    return any(not (match.end() <= start or match.start() >= end) for start, end in occupied)


def _heading_start(text: str, start: int) -> int:
    """Move a heading's start up over a stray line that holds only `المادة`."""
    stray = _STRAY_HEADER_WORD_RE.search(text, max(0, start - 40), start)
    return stray.start() if stray else start


def _previous_context(text: str, start: int) -> str:
    before = text[:start]
    line_start = before.rfind("\n") + 1
    same_line = before[line_start:]
    if same_line.strip():
        return same_line
    prev = before[:line_start].rstrip()
    prev_start = prev.rfind("\n") + 1
    return prev[prev_start:]


def _rest_of_line(text: str, start: int) -> str:
    line_end = text.find("\n", start)
    return text[start : line_end if line_end != -1 else len(text)].lstrip(" \t()[]/:.-–—ـ")


def _is_only_heading_for_number(text: str, match: re.Match[str]) -> bool:
    """True when a blank line precedes the heading and its number is not used later."""
    if not re.search(r"\n[ \t]*\n[ \t]*$", text[: match.start()]):
        return False
    later = re.compile(rf"(?:الـ*مادّ?ة|مادّ?ة){_PUNCT}{match.group(1)}(?!\d)")
    return later.search(text, match.end()) is None


def _is_in_preamble(text: str, match: re.Match[str], last_number: int) -> bool:
    """True for "وعلى المادة 39 منه ... يرسم ما يلي" before the first article."""
    if last_number or int(match.group(1)) == 1:
        return False
    formula = _ENACTING_FORMULA_RE.search(text, match.end())
    return formula is not None and _FIRST_ARTICLE_RE.match(text, formula.end()) is not None


def _is_citation(text: str, match: re.Match[str], last_number: int) -> bool:
    """True when `المادة N` cites an article instead of opening one.

    The number decides the unclear cases: a heading that is next in order is an
    article unless the words around it can only belong to a citation.
    """
    number_end = match.end(1)
    if _CITED_LAW_TAIL_RE.match(text[number_end : number_end + 60]):
        return True
    if match.start() > 0 and re.match(rf"[{_AR}]", text[match.start() - 1]):
        return True
    number = int(match.group(1))
    is_next = number == last_number + 1
    prefix = _previous_context(text, _heading_start(text, match.start())).rstrip(" \t:،,")
    if _CITATION_PREFIX_RE.search(prefix):
        return not (is_next and _is_only_heading_for_number(text, match))
    if is_next:
        return False
    if _CHANGE_VERB_PREFIX_RE.search(prefix) or _is_in_preamble(text, match, last_number):
        return True
    tail = _rest_of_line(text, number_end)
    if last_number < number <= last_number + _MAX_NUMBER_GAP and _OPENS_WITH_WHOEVER_RE.match(tail):
        return False
    return bool(_CITATION_TAIL_RE.match(tail))


def _header_candidates(text: str) -> list[re.Match[str]]:
    found: list[re.Match[str]] = []
    occupied: list[tuple[int, int]] = []
    for pattern in (_ARTICLE_HEADER_RE, _PAREN_HEADER_RE, _DASHED_MIDLINE_RE, _WRAPPED_HEADER_RE, _ANNOUNCED_HEADER_RE):
        for match in pattern.finditer(text):
            if _overlaps(match, occupied):
                continue
            found.append(match)
            occupied.append((match.start(), match.end()))
    return sorted(found, key=lambda match: match.start())


def _swapped_heading(text: str, match: re.Match[str], last_number: int) -> _Heading | None:
    """Read `المادة -1 :109` as article 109 whose text opens with clause 1."""
    if int(match.group(1)) != 1 or last_number < 1:
        return None
    swapped = _CLAUSE_BEFORE_NUMBER_RE.match(text, match.end(1))
    if swapped is None:
        return None
    number = int(swapped.group(1))
    if number < 2 or not last_number <= number <= last_number + _MAX_NUMBER_GAP:
        return None
    return _Heading(match.start(), swapped.end(), number, lead="-1 ")


def _is_clause_after_stray_word(text: str, match: re.Match[str], last_number: int) -> bool:
    """True for a clause marker `-1` on the line after a stray `المادة`."""
    gap = text[match.start() : match.start(1)]
    return int(match.group(1)) == 1 and last_number > 1 and "\n" in gap.strip() and "-" in gap


def _missing_heading(text: str, number: int, start: int, end: int) -> _Heading | None:
    """Find a damaged or mid-line heading for a number that is missing in sequence."""
    tail = rf"{_PUNCT}{number}(?!\d)[ \t]*[-–—/:)]?"
    patterns = (
        re.compile(rf"(?m)^[ \t]*(?:المادة[ \t]+)?(?:{_DAMAGED_LINE_WORD}){tail}"),
        re.compile(rf"(?:المادة|مادة|(?<=\.)لمادة){tail}"),
    )
    for pattern in patterns:
        for match in pattern.finditer(text, start, end):
            if _CITED_LAW_TAIL_RE.match(text[match.end() : match.end() + 60]):
                continue
            before = text[max(start, match.start() - 40) : match.start()]
            if _GLUED_CITATION_RE.search(before):
                continue
            prefix = _previous_context(text, match.start()).rstrip(" \t:،,")
            if _CITATION_PREFIX_RE.search(prefix) or _CHANGE_VERB_PREFIX_RE.search(prefix):
                continue
            return _Heading(match.start(), match.end(), number)
    return None


def _fill_sequence_gaps(text: str, headings: list[_Heading]) -> list[_Heading]:
    """Recover articles whose heading word is damaged, bounded by their neighbours."""
    filled: list[_Heading] = []
    known = {heading.number for heading in headings}
    for index, heading in enumerate(headings):
        filled.append(heading)
        if index + 1 == len(headings):
            break
        following = headings[index + 1]
        if not 1 < following.number - heading.number <= _MAX_FILLED_GAP:
            continue
        cursor = heading.end
        for number in range(heading.number + 1, following.number):
            if number in known:
                continue
            found = _missing_heading(text, number, cursor, following.start)
            if found is not None:
                filled.append(replace(found, start=_heading_start(text, found.start)))
                cursor = found.end
    return filled


def _ordinal_headings(text: str) -> list[_Heading]:
    """Read "المادة الأولى، المادة الثانية" in a law that writes no article number in digits."""
    headings: list[_Heading] = []
    last_number = 0
    for match, number in ordinal_heading_candidates(text):
        prefix = _previous_context(text, match.start()).rstrip(" \t:،,")
        if _CITED_LAW_TAIL_RE.match(text[match.end() : match.end() + 60]) or _CITATION_PREFIX_RE.search(prefix):
            continue
        if last_number < number <= last_number + (_MAX_NUMBER_GAP if last_number else 1):
            headings.append(_Heading(match.start(), match.end(), number))
            last_number = number
    return headings if len(headings) > 1 else []


def _headings(text: str) -> list[_Heading]:
    headings: list[_Heading] = []
    last_number = 0
    for match in _header_candidates(text):
        heading = _swapped_heading(text, match, last_number)
        if heading is None:
            if _is_clause_after_stray_word(text, match, last_number):
                continue
            if _is_citation(text, match, last_number):
                continue
            mukarrar = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            heading = _Heading(match.start(), match.end(), int(match.group(1)), mukarrar)
        headings.append(replace(heading, start=_heading_start(text, heading.start)))
        last_number = heading.number
    return _fill_sequence_gaps(text, headings) or _ordinal_headings(text)


def _as_unsplit(text: str) -> ArticleSplit:
    return ArticleSplit(articles=((UNSPLIT_ARTICLE_NUMBER, text),), unsplit=True)


def _normalised_body(body: str) -> str:
    return (body or "").translate(_DIGIT_MAP).strip()


@dataclass(frozen=True)
class ArticleSection:
    """One heading of a law as printed, before sections with the same number are joined."""

    number: str
    before: str
    text: str


def article_sections(body: str) -> tuple[ArticleSection, ...]:
    """Return every article heading in text order, with the text before and after it."""
    text = _normalised_body(body)
    headings = _headings(text)
    ends = [heading.start for heading in headings[1:]] + [len(text)]
    starts = [0] + [heading.end for heading in headings]
    return tuple(
        ArticleSection(
            number=_article_number(heading.number, heading.mukarrar),
            before=text[start : heading.start].strip(),
            text=heading.lead + text[heading.end : end].strip(),
        )
        for heading, start, end in zip(headings, starts, ends)
    )


def split_articles(body: str) -> ArticleSplit:
    """Split on Arabic article headers. Internal numbered clauses stay inside articles."""
    text = _normalised_body(body)
    if not text:
        return ArticleSplit(articles=((UNSPLIT_ARTICLE_NUMBER, ""),), unsplit=True)

    headings = _headings(text)
    if not headings:
        return _as_unsplit(text)

    preamble = text[: headings[0].start].strip()
    collected: dict[str, list[str]] = {}
    order: list[str] = []

    for i, heading in enumerate(headings):
        number = _article_number(heading.number, heading.mukarrar)
        end = headings[i + 1].start if i + 1 < len(headings) else len(text)
        chunk = heading.lead + text[heading.end : end].strip()
        if i == 0 and preamble:
            chunk = f"{preamble}\n{chunk}".strip() if chunk else preamble
        if number not in collected:
            collected[number] = []
            order.append(number)
        if chunk:
            collected[number].append(chunk)

    articles = tuple(
        (number, "\n".join(collected[number]).strip() or number) for number in order
    )
    if (
        len(articles) == 1
        and articles[0][0] == "1"
        and len(articles[0][1]) >= _LONG_UNSPLIT_CHARS
    ):
        return _as_unsplit(text)
    return ArticleSplit(articles=articles, unsplit=False)

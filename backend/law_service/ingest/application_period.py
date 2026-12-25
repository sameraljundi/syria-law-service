"""Read from the law's own text when it starts to apply and when it stops.

Dates follow one rule for every law: the start is the first day the law applies,
and the end is the first day it no longer applies. A law that runs "until 31
December 1981" therefore ends on 1982-01-01.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_DROPPED_MARKS_RE = re.compile(
    "[\u0640\u064b-\u0652\u0670\u00ad\u200b-\u200f\u202a-\u202e\u2066-\u2069]"
)
# The PDFs print numbers against words, as in "2013-5-13سنة ثانية".
_DIGIT_WORD_SEAM_RE = re.compile("(?<=\\d)(?=[\u0621-\u064a])|(?<=[\u0621-\u064a])(?=\\d)")
_QUOTE_MARKS_RE = re.compile("[\"“”«»'’‘`]")
_LETTER_FORMS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ء": None})
_FIRST_YEAR = 1920
_MAX_YEARS_AHEAD = 2
_CLAUSE_LENGTH = 230

_MONTHS = {
    "كانون الثاني": 1, "يناير": 1,
    "شباط": 2, "فبراير": 2,
    "اذار": 3, "مارس": 3,
    "نيسان": 4, "ابريل": 4,
    "ايار": 5, "مايو": 5,
    "حزيران": 6, "يونيو": 6,
    "تموز": 7, "يوليو": 7,
    "اب": 8, "اغسطس": 8,
    "ايلول": 9, "سبتمبر": 9,
    "تشرين الاول": 10, "اكتوبر": 10,
    "تشرين الثاني": 11, "نوفمبر": 11,
    "كانون الاول": 12, "ديسمبر": 12,
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))

_COUNT_WORDS = {
    "واحد": 1, "واحده": 1, "اثنين": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4,
    "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6, "سبع": 7, "سبعه": 7, "ثمان": 8, "ثماني": 8,
    "ثمانيه": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10, "عشرين": 20, "عشرون": 20,
    "ثلاثين": 30, "ثلاثون": 30, "اربعين": 40, "اربعون": 40, "خمسين": 50, "خمسون": 50,
    "ستين": 60, "ستون": 60, "سبعين": 70, "سبعون": 70, "ثمانين": 80, "ثمانون": 80,
    "تسعين": 90, "تسعون": 90, "مئه": 100, "مايه": 100, "مائه": 100,
}
_COUNT_WORD = "|".join(sorted(_COUNT_WORDS, key=len, reverse=True))
# "ثلاثين", "خمسة عشر", "مئة وعشرين", "30", "/30/"
_COUNT = rf"(?:[(/\s]*\d{{1,3}}[)/\s]*|(?:{_COUNT_WORD})(?:\s+و?\s*(?:{_COUNT_WORD}))*)"
_UNIT = r"(?:يوما?|ايام|اسبوعين|اسبوعا?|اسابيع|شهرين|شهرا?|اشهر|شهور|سنتين|سنه|سنوات|عامين|عاما?|اعوام)"
PERIOD_PATTERN = rf"(?:ال)?(?:(?P<count>{_COUNT})\s*)?(?P<unit>{_UNIT})\b(?:\s+(?:واحده?|كامله?|فقط))*"
_DUAL_UNITS = {"اسبوعين", "شهرين", "سنتين", "عامين"}

# Year first is how the parliament pages print a date: 2005 / 1 / 2 is 2 January.
_YEAR_FIRST = r"/?\s*(?P<y1>(?:19|20)\d{2})\s*/?\s*[/\-.\s]\s*(?P<m1>\d{1,2})\s*/?\s*[/\-.\s]\s*(?P<d1>\d{1,2})(?!\d)"
# "-12-31 .2011": the page printed the year last although it belongs first.
_YEAR_MOVED = r"[-/]\s*(?P<m2>\d{1,2})\s*[-/]\s*(?P<d2>\d{1,2})\s+\.?\s*(?P<y2>(?:19|20)\d{2})(?!\d)"
_DAY_FIRST = r"/?\s*(?P<d3>\d{1,2})\s*[/\-.]\s*(?P<m3>\d{1,2})\s*[/\-.]\s*(?P<y3>(?:19|20)\d{2})(?!\d)"
_WITH_MONTH_NAME = (
    rf"(?P<d4>\d{{1,2}}|اول|الاول\s+من|بدايه(?:\s+شهر)?|مطلع(?:\s+شهر)?)\s*/?\s*(?:من\s+)?(?:شهر\s+)?"
    rf"(?P<m4>{_MONTH})\s*/?\s*(?:من\s+)?(?:لعام|لسنه|عام|سنه)?\s*/?\s*(?P<y4>(?:19|20)\d{{2}})"
)
_START_OF_YEAR = r"(?:اول|بدايه|مطلع)\s+(?:عام|سنه|العام|السنه)\s*/?\s*(?P<y5>(?:19|20)\d{2})"
DATE_PATTERN = (
    rf"[\s.:\-]*(?:{_YEAR_FIRST}|{_YEAR_MOVED}|{_DAY_FIRST}|{_WITH_MONTH_NAME}|{_START_OF_YEAR})"
)
_DATE_RE = re.compile(DATE_PATTERN)

# "صدوره" and "نشر هذا القانون" mean this law; "صدور القوانين المعدلة" means others.
_ISSUE_OR_PUBLICATION = r"(?P<kind>صدور|اصدار|نشر)(?:ه\b|\s*(?:هذا|هذه)\b|\s+في\s+(?:الجريده|نشره))"
_OWN_INSTRUMENT = r"(?:القانون|المرسوم|القرار|النظام|التعديل|التعديلات)"
_FROM_WHEN = r"(?:(?:اعتبارا?|بدا|ابتداا?|ابتدا)\s+)?(?:و?من\s+)?(?:تاريخ\s+)?"

_WHOLE_LAW_VERB_RE = re.compile(
    r"(?:"
    r"يعمل\s+(?:ب(?:ه|ها|هذا|هذه|احكامه|احكامها|موجبه)\b|باحكام\s+(?:هذا|هذه)\b)|"
    r"(?:ت|ي)سري\s+(?:مفعوله|احكامه|(?:احكام\s+)?(?:هذا|هذه)\s+(?:القانون|المرسوم|القرار))|"
    r"يبدا\s+(?:العمل|تطبيق|نفاذ|سريان)\s*(?:ب(?:ه|هذا|احكامه)|احكام\s+هذا|هذا)|"
    r"يطبق\s+هذا\s+(?:القانون|المرسوم|القرار)|"
    rf"ينشر\s+(?:هذا|هذه)\s+{_OWN_INSTRUMENT}(?:(?!\b(?:الماده|ماده|دمشق)\b).){{0,120}}?\bو\s*"
    r"(?:يعمل|يطبق|ينفذ|بعد|يعد|يعتبر|يصبح|يكون|يسري|تسري)\b"
    r")"
)
_IN_FORCE_WORD_RE = re.compile(r"\b(?:نافذه?ا?|نافدا|نفاذا?)\b")
_IN_FORCE_LEAD_RE = re.compile(
    rf"(?:[يت]عتبر|[يت]عد|يع\s+د|[يت]صبح|[يت]كون)"
    rf"(?:\s+(?:به|(?:(?:هذا|هذه)\s+)?{_OWN_INSTRUMENT}(?:\s+التشريعي)?))?\s*$"
)
_PUBLICATION_LEAD_RE = re.compile(
    rf"[يت]نشر|(?:هذا|هذه)\s+{_OWN_INSTRUMENT}|الجريده\s+الرسميه"
)
_CLAUSE_END_RE = re.compile(r"\b(?:الماده|ماده)\s*[-–()/:.\s]*\d|\bدمشق\b|رئيس\s+الجمهوريه|\bينشر\b")
# "ويعمل بأحكام المادة الثالثة منه بعد ستة أشهر" delays one article, not the law.
_PART_OF_LAW_RE = re.compile(r"\s*(?:باحكام|احكام|ب)?\s*(?:الماده|المواد|الفقره|الفقرات)\b")
# Laws of the union with Egypt can start on a different day in each region.
_SYRIAN_REGION_RE = re.compile(r"الاقليم\s+(?:السوري|الشمالي)")
_EGYPTIAN_REGION_RE = re.compile(r"الاقليم\s+(?:المصري|الجنوبي)")

_DELAY_RE = re.compile(
    rf"(?:(?:بعد|عقب)\s+(?:(?:مرور|مضي|انقضا|انتها|مده|فتره|مهله)\s+)*[(\s]*|^\s*(?:ب[هع]\s+|نافذا\s+)?)"
    rf"{PERIOD_PATTERN}(?:(?!لمده|لغايه).){{0,30}}?\b(?:ل|من\s+)?{_ISSUE_OR_PUBLICATION}"
)
_NEXT_MONTH_RE = re.compile(
    rf"(?:اول|الاول\s+من|بدايه|مطلع)\s+(?:يوم\s+من\s+)?(?:ال)?شهر\s+"
    rf"(?:التالي|(?:الذي\s+)?(?:يلي|يعقب)|اللاحق)\s*(?:ل|شهر\s+)?\s*(?:تاريخ\s+)?(?:{_ISSUE_OR_PUBLICATION})?"
)
_NEXT_YEAR_RE = re.compile(
    rf"(?:اول|بدايه|مطلع)\s+(?:السنه|العام)(?:\s+الماليه?)?\s+"
    rf"(?:التاليه?|(?:الذي|التي)\s+(?:ي|ت)لي)\s*(?:ل|عام\s+|سنه\s+)?\s*(?:تاريخ\s+)?(?:{_ISSUE_OR_PUBLICATION})?"
)
_NEXT_DAY_RE = re.compile(
    rf"اليوم\s+(?:التالي|الذي\s+يلي)\s*(?:ل|من\s+)?\s*(?:تاريخ\s+)?(?:يوم\s+)?{_ISSUE_OR_PUBLICATION}"
)
_NAMED_START_RE = re.compile(
    rf"\b(?:(?:اعتبارا?|بدا|ابتدا{{1,2}})\s+من|من)\s*(?:(?:تاريخ|يوم|صباح)\s+)*{DATE_PATTERN}"
)
_FROM_ISSUE_RE = re.compile(
    rf"(?:\bمن\s*(?:تاريخ|يوم)?\s*|\bفور\s+){_ISSUE_OR_PUBLICATION}|"
    r"\bمن\s+(?:تاريخه|تاريخ\s+صدورها)\b"
)

_UNTIL_RE = re.compile(rf"(?:لغايه|حتي)\s*(?:(?:غايه|نهايه|تاريخ|يوم)\s+)*{DATE_PATTERN}")
# "ويعفى المكلفون ... حتى": the deadline belongs to another verb, not to the law.
_OTHER_VERB_RE = re.compile(
    r"\bو[يت](?!وم\b|نتهي|ستمر|عمل|بقي|ظل|سري|طبق|نفذ|عتبر|عد\b|كون|صبح)[\u0621-\u064a]{2,}"
)
_FOR_PERIOD_RE = re.compile(
    rf"(?:\bو?لمده|^\s*{_OWN_INSTRUMENT}\s+(?:التشريعي\s+)?مده)\s*{PERIOD_PATTERN}(?:\s*(?:{_FROM_WHEN}){_ISSUE_OR_PUBLICATION})?"
)
_STATED_TERM_RE = re.compile(
    rf"انتها\s+(?:فتره|مده)\s+نفاذ\s+هذا\s+المرسوم\s+(?:التشريعي\s+)?(?:و?المحدده)\s+بتاريخ\s*{DATE_PATTERN}"
)


@dataclass(frozen=True)
class Period:
    """A length of time as a law states it, such as thirty days or two years."""

    days: int = 0
    months: int = 0

    def after(self, start: date) -> date:
        return add_months(start, self.months) + timedelta(days=self.days)


def normalise_clause_text(text: str) -> str:
    """Fold spelling variants so that one rule reads every form of a clause."""
    folded = (text or "").translate(_DIGIT_MAP)
    folded = _DROPPED_MARKS_RE.sub("", folded).translate(_LETTER_FORMS)
    folded = _DIGIT_WORD_SEAM_RE.sub(" ", _QUOTE_MARKS_RE.sub(" ", folded))
    return re.sub(r"\s+", " ", folded).strip()


def add_months(value: date, months: int) -> date:
    index = value.month - 1 + months
    year, month = value.year + index // 12, index % 12 + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def named_date(match: re.Match[str]) -> Optional[date]:
    """Build the date from whichever printed form matched."""
    parts = match.groupdict()
    if parts["y1"]:
        return _safe_date(int(parts["y1"]), int(parts["m1"]), int(parts["d1"]))
    if parts["y2"]:
        return _safe_date(int(parts["y2"]), int(parts["m2"]), int(parts["d2"]))
    if parts["y3"]:
        return _safe_date(int(parts["y3"]), int(parts["m3"]), int(parts["d3"]))
    if parts["y4"]:
        day = int(parts["d4"]) if parts["d4"].isdigit() else 1
        return _safe_date(int(parts["y4"]), _MONTHS[parts["m4"]], day)
    return date(int(parts["y5"]), 1, 1)


def find_named_date(text: str) -> Optional[date]:
    match = _DATE_RE.search(text)
    return named_date(match) if match else None


def _count_value(raw: Optional[str]) -> int:
    digits = re.search(r"\d+", raw or "")
    if digits:
        return int(digits.group(0))
    words = re.findall(_COUNT_WORD, raw or "")
    return sum(_COUNT_WORDS[word] for word in words)


def read_period(match: re.Match[str]) -> Optional[Period]:
    unit = match.group("unit")
    count = _count_value(match.group("count")) or (2 if unit in _DUAL_UNITS else 1)
    if unit.startswith(("يوم", "ايام")):
        return Period(days=count)
    if unit.startswith(("اسبوع", "اسابيع")):
        return Period(days=7 * count)
    if unit.startswith(("سن", "عام", "اعوام")):
        return Period(months=12 * count)
    return Period(months=count)


def _whole_law_clauses(text: str) -> list[str]:
    """Return the text after each verb that puts the whole law into force."""
    starts = [match.end() for match in _WHOLE_LAW_VERB_RE.finditer(text)]
    for match in _IN_FORCE_WORD_RE.finditer(text):
        before = text[max(0, match.start() - 160) : match.start()]
        lead = _IN_FORCE_LEAD_RE.search(before)
        # A text that opens with the clause has no earlier subject to confuse it with.
        opens_text = lead is not None and not text[: match.start()][: -len(lead.group(0))].strip(" و")
        if lead and (opens_text or _PUBLICATION_LEAD_RE.search(before)):
            starts.append(match.end())
    clauses: list[str] = []
    for start in sorted(starts):
        clause = text[start : start + _CLAUSE_LENGTH]
        end = _CLAUSE_END_RE.search(clause)
        clause = clause[: end.start()] if end else clause
        if _PART_OF_LAW_RE.match(clause):
            continue
        syrian = _SYRIAN_REGION_RE.search(clause)
        if syrian:
            clauses.append(clause[syrian.end() :])
        elif not _EGYPTIAN_REGION_RE.search(clause):
            clauses.append(clause)
    return clauses


def _start_in_clause(
    clause: str,
    *,
    issue_date: Optional[date],
    publication_date: Optional[date],
    year_hint: Optional[int],
) -> Optional[date]:
    def anchor(kind: Optional[str]) -> Optional[date]:
        if kind == "نشر" and publication_date:
            return publication_date
        return issue_date or publication_date

    def plausible(value: Optional[date]) -> Optional[date]:
        if value is None or value.year < _FIRST_YEAR:
            return None
        if year_hint is not None and value.year > year_hint + _MAX_YEARS_AHEAD:
            return None
        return value

    def delayed(match: re.Match[str]) -> Optional[date]:
        base, period = anchor(match.group("kind")), read_period(match)
        return period.after(base) if base and period else None

    def next_month(match: re.Match[str]) -> Optional[date]:
        base = anchor(match.group("kind"))
        return add_months(base.replace(day=1), 1) if base else None

    def next_year(match: re.Match[str]) -> Optional[date]:
        base = anchor(match.group("kind"))
        return date(base.year + 1, 1, 1) if base else None

    def next_day(match: re.Match[str]) -> Optional[date]:
        base = anchor(match.group("kind"))
        return base + timedelta(days=1) if base else None

    # The rule that is stated first in the clause is the one for the whole law.
    # A rule earlier in this list wins when two begin at the same place.
    rules = (
        (_DELAY_RE, delayed),
        (_NEXT_MONTH_RE, next_month),
        (_NEXT_YEAR_RE, next_year),
        (_NEXT_DAY_RE, next_day),
        (_NAMED_START_RE, lambda match: plausible(named_date(match))),
        (_FROM_ISSUE_RE, lambda match: anchor(match.group("kind"))),
    )
    found: list[tuple[int, int, date]] = []
    for order, (pattern, resolve) in enumerate(rules):
        match = pattern.search(clause)
        value = resolve(match) if match else None
        if match and value:
            found.append((match.start(), order, value))
    return min(found)[2] if found else None


def parse_in_force_date(
    body: str,
    *,
    issue_date: Optional[date] = None,
    publication_date: Optional[date] = None,
    year_hint: Optional[int] = None,
) -> Optional[date]:
    """Return the first day the law applies, only when its own text states it."""
    for clause in reversed(_whole_law_clauses(normalise_clause_text(body))):
        start = _start_in_clause(
            clause,
            issue_date=issue_date,
            publication_date=publication_date,
            year_hint=year_hint,
        )
        if start:
            return start
    return None


def parse_end_of_application(
    body: str,
    *,
    start: Optional[date],
    issue_date: Optional[date] = None,
    publication_date: Optional[date] = None,
) -> Optional[date]:
    """Return the first day a limited-time law no longer applies."""
    if start is None:
        return None
    text = normalise_clause_text(body)
    for clause in reversed(_whole_law_clauses(text)):
        end = _end_in_clause(
            clause, start=start, issue_date=issue_date, publication_date=publication_date
        )
        if end and end > start:
            return end
    stated = _STATED_TERM_RE.search(text)
    last_day = named_date(stated) if stated else None
    if last_day and last_day >= start:
        return last_day + timedelta(days=1)
    return None


def _end_in_clause(
    clause: str,
    *,
    start: date,
    issue_date: Optional[date],
    publication_date: Optional[date],
) -> Optional[date]:
    until = _UNTIL_RE.search(clause)
    last_day = named_date(until) if until else None
    if last_day and not _OTHER_VERB_RE.search(clause[: until.start()]):
        return last_day + timedelta(days=1)
    for_period = _FOR_PERIOD_RE.search(clause)
    period = read_period(for_period) if for_period else None
    if not period:
        return None
    kind = for_period.group("kind")
    anchors = {"نشر": publication_date, "صدور": issue_date, "اصدار": issue_date}
    return period.after(anchors.get(kind) or start)

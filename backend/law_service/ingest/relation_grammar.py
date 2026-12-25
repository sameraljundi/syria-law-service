"""Decide which verb governs a citation, and whether it acts on the whole law.

All patterns read text folded by `normalise_clause_text`, so "إلغاء" is "الغا"
and "المادة" is "الماده" here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Change(Enum):
    NONE = "none"
    AMEND = "amend"
    REPEAL = "repeal"
    REPLACE = "replace"


@dataclass(frozen=True)
class Governor:
    """The change that a citation undergoes, and the words that name its object."""

    change: Change
    object_text: str = ""


_NOT_GOVERNED = Governor(Change.NONE)
_L = r"\u0621-\u064a"
_START = rf"(?<![{_L}])[وف]?"
_END = rf"(?![{_L}])"

_REPEAL = (
    r"[يت]لغي|يلغي\s+العمل|الغي|الغيت|ب?الغا|"
    r"ي\s?نهي\s+العمل|ينتهي\s+العمل|ب?انها\s+العمل|يبطل\s+العمل|يوقف\s+العمل"
)
_AMEND = (
    r"[يت]مدد|[يت]وجل|[يت]طوي\s+(?:احكام\s+)?(?:نص\s+)?(?:الماده|المواد|الفقره|البند)|"
    r"[يتن]\s?ع\s?د\s?ل|[يت]ضاف|[يت]ستبدل|[يت]ستعاض|[يت]حذف|[يت]شطب|[يت]صحح|"
    r"[يت]حل\s+(?:عباره|كلمه|تسميه|جمله)|[يت]صبح\s+(?:نص\s+)?(?:الماده|الفقره|البند)|"
    r"(?:تعديل|اضافه)\s+(?:بعض\s+)?(?:احكام\s+)?(?:نص\s+)?(?:الماده|المادتين|المواد|البند|الفقره|فقره|ماده)"
)
_TITLE_AMEND = r"ب?تعديل(?:ات)?|ب?اضافه|استبدال|ب?تمديد|ب?تاجيل"
# "القانون رقم 5 المتعلق بإلغاء السقوف": the noun describes a law and orders nothing.
_DESCRIBES_LAW_RE = re.compile(
    r"(?:المتعلق|المتضمن|الخاص|القاضي|المتصل)(?:ه|ين|تين)?\s+(?:ب)?$"
)
_BODY_VERB_RE = re.compile(rf"{_START}(?:(?P<repeal>{_REPEAL})|(?P<amend>{_AMEND})){_END}")
_TITLE_VERB_RE = re.compile(
    rf"{_START}(?:(?P<repeal>{_REPEAL})|(?P<amend>{_AMEND}|{_TITLE_AMEND})){_END}"
)
# "لا يلغى القانون رقم 1" keeps the law.
_NEGATED_RE = re.compile(rf"(?<![{_L}])[وف]?(?:لا|لم|لن)\s+$")
_REPLACES_RE = re.compile(rf"{_START}[يت]حل\s+(?:هذا\s+\S+\s+(?:التشريعي\s+)?)?محل\s+(?:احكام\s+)?$")

# Another verb takes over the sentence, or the replacement text begins.
_NEW_VERB_RE = re.compile(
    rf"{_START}(?:[يت](?:طبق|نتقل|نقل|عاد|عود|سوي|حل|عتبر|عد|ستمر|بقي|ظل|خضع|ستثني|سري|حدد|صدر|"
    r"تولي|نشر|عمل|حدث|قوم|جوز|حق|تم|كلف|منح|عفي|ستفيد|شترط|ؤول|وول|تالف|راعي)|"
    rf"تطبيق|اعاده\s+العمل|مع\s+مراعاه|باستثنا|فيما\s+عدا){_END}"
)
_NEW_TEXT_RE = re.compile(
    rf"(?:كما\s+يلي|ما\s+يلي|بما\s+يلي|علي\s+النحو|علي\s+الشكل|بالنص\s+(?:الاتي|التالي)|النص\s+(?:الاتي|التالي)|"
    rf"بحيث|{_START}[لو]?[يت]صبح){_END}"
)
# "وتعديلاته بالقانون رقم 40": the later citation made an earlier change.
_CHANGED_BY = (
    r"(?:(?:ال)?معد\s?ل(?:ه|ين|تان|تين|ات)?(?:\s+له)?|و?تعديل(?:ه|ها|اته|اتها|اتهما)|المضاف(?:ه)?|الملغي|ملغي)"
)
_EARLIER_CHANGE_RE = re.compile(
    rf"{_CHANGED_BY}(?:\s+\S+){{0,2}}?\s*"
    r"(?:ب|بموجب|بموجب\s+احكام|باحكام|وفق|في|(?:ب|بموجب\s+)(?:الماد|المواد|الفقر).{0,45}?\sمن)\s*$"
)
_BARE_ITEM_RE = re.compile(r"^[\sم،,/)]*(?:وتعديلات\S*\s*[،,]?\s*)?و(?:ب?احكام\s+|ب)?\s*$")
_ONLY_JOINS_RE = re.compile(r"^[\sم،,/)]*و(?:ب|بموجب\s+)?\s*$")
# "يضاف التعويض الممنوح بموجب المرسوم 7 إلى الرواتب": the allowance moves, the decree stays.
_ADDS_RE = re.compile(r"^[وف]?[يت]ضاف$")
_GRANTED_BY_RE = re.compile(r"^(?:(?!\sالي\s).)*\sالممنوح(?:ه)?\s(?:(?!\sالي\s).)*$")
_PASSIVE_REPEAL_RE = re.compile(r"ملغ(?:ي|اه|يه)\s+ب")
# The cited law is only the ground or the scope of what is changed.
_GROUND_RE = re.compile(
    rf"{_START}(?:استنادا?|وفقا?|طبقا?|بنا\s+علي|تطبيقا?|تنفيذا?|عملا|خلافا?|بمقتضي|سندا?|"
    r"(?:ال)?(?:مستند|مشمول|خاضع|مستفيد|محال|معين|مرخص|عامل|حاصل)(?:ه|ين|ون|ات)?|المشار\s+الي(?:ه|ها|هم)\s+في\s+هذا|"
    r"الي\s+عضويه(?:(?!الماد).)*\sبموجب\s+احكام)"
    rf"{_END}"
)
_CREATED_BY_RE = re.compile(r"(?:المحدث|المنشا|المشكل|الموسس)(?:ه|ين|تين)?\s+(?:سابقا\s+)?(?:ب(?:موجب\s+)?|وفق\s+)(?:احكام\s+)?$")
_BODY_CREATED_BY_RE = re.compile(r"(?:في|لدي)\s+(?:المؤسسه|الموسسه|الهيئه|الشركه|الجامعه)\s")
_OTHER_LAW_RE = re.compile(
    r"^.*\sمن\s+(?:ال)?قانون\s+(?:\S+\s+){1,7}?و(?=\s*$|(?:ال)?(?:ماد|مواد|فقر|بند|عقوب|احكام))"
)
_NAMED_LAW = r"(?:ال)?(?:قانون|نظام)\s+(?:(?!و?تعديل)[^\s\d]+\s+){0,10}?(?:و?الصادر(?:ه)?\s+)"
# "الاعفاء المنصوص عليه في القانون 10 والمرسوم 103": the scope covers every law named.
_SHARED_SCOPE_RE = re.compile(
    r"(?:الوارد|المنصوص\s+علي|المحدد|المقرر|المخالف|المتعارض|الممنوح)\S*\s+(?:لهذا\s+\S+\s+(?:التشريعي\s+)?)?"
    r"(?:في|ب|بموجب)\s*(?:احكام\s+)?(?:(?:ال)?قانون\s.*)?$"
)
_SWAPS_PLACE_RE = re.compile(rf"{_START}[يت]حل\b.{{0,120}}\bمحل\b")
_KEPT_IN_FORCE_RE = re.compile(rf"{_START}[يت](?:بقي|ظل)\b.{{0,60}}نافذ")
_DEEMED_AMENDED_RE = re.compile(
    rf"{_START}[يت](?:عتبر|عد)\s+(?:احكام\s+)?$"
)
_DEEMED_TAIL_RE = re.compile(r"^.{0,40}?معدلا?\s+(?:بما|وفق|حكما)")

# Words that make the object a part of the law and not the law itself.
_PART_RE = re.compile(
    r"الماد|المواد|(?:^|\s|و|ب)ماده\s|فقر|البند|البنود|بند\s|عبار|كلمه|جمله|الجدول|الجداول|جدول\s|"
    r"الرسم|الرسوم|رسم\s|الاعفا|بالاعفا|السقوف|التعديل\s|مديري|قسم\s|لجنه|اللجان|وظيف|"
    r"الباب|الفصل|القسم|الاحكام\s+(?:الخاصه|المتعلقه|الوارده)|الوارد|المنصوص|المذكور|المبالغ|"
    r"(?:النصوص|الاحكام)\s+(?:المخالفه|المتعارضه)\s+(?:في|من)\s|"
    r"التسميه|تسميه|"
    r"الحكم\s|النص\s|نص\s|شرط|التعويض|النسب|نسبه"
)
_LIST_OPENING_RE = re.compile(
    rf"{_START}(?:{_REPEAL})\s*(?:ب|باحكام\s+)?(?:(?:ال)?(?:نصوص|قوانين|تشريعات|مراسيم|احكام|صكوك)\s*)?"
    r"(?:\S+\s+){0,2}?(?:(?:الاتيه|التاليه)[^.:]{0,60}[.:]|(?:الاتي|التالي|ما\s+يلي)?\s*(?:[^.:]{0,60})?:)"
)
_LIST_ITEM_RE = re.compile(
    r"(?:^|[\s.:،,؛])(?:[\u0621-\u064a]|\d{1,2})?\s*[-–.)/:•]\s*(?:\d{1,2}\s*)?(?:احكام\s+)?"
    r"(?P<part>(?:الماد\S*|المواد|الفقر\S*|البند|البنود)\s[^.:]{0,90}?\sمن\s+(?:احكام\s+)?)?"
    rf"(?:{_NAMED_LAW}(?:ب|بموجب\s+))?$"
)

# "المادة 12 -" opens an article. "المادة 12 من" only names one.
_HEADING_RE = re.compile(
    r"(?P<lead>(?:\S+\s+)?)(?:الماده|ماده)\s*(?P<num>[-–()/:.\s]*\d{1,4}[-–()/:.\s]*)(?P<next>\S*)"
)
_NAMES_ARTICLE_LEAD_RE = re.compile(
    rf"(?:^|[\s،,(])(?:و|ف)?(?:{_REPEAL}|{_AMEND}|في|من|الي|علي|احكام|باحكام|نص|لنص|بنص|بموجب|عن|لاحكام|ل|ب|و|بالماده)\s*$"
)
_NAMES_ARTICLE_NEXT_RE = re.compile(r"^(?:من|المعدل|وتعديل|المضاف|مكرر|و|او|الوارد|المذكور|المشار)")
_SENTENCE_END_RE = re.compile(r"؛|۔|(?<=[\u0621-\u064a)])\s*\.\s+(?=[\u0621-\u064a])(?!\s*(?:19|20)\d\d)")


def _clause_before(text: str, start: int, window: int) -> str:
    """Return the words of the same sentence and article that precede a citation."""
    before = text[max(0, start - window) : start]
    cut = 0
    for heading in _HEADING_RE.finditer(before):
        if _NAMES_ARTICLE_NEXT_RE.match(heading.group("next")):
            continue
        if _NAMES_ARTICLE_LEAD_RE.search(before[: heading.start("num")].rsplit("ماده", 1)[0].removesuffix("ال")):
            continue
        if not heading.group("next"):
            continue
        cut = heading.end("num")
    before = before[cut:]
    ends = [match.end() for match in _SENTENCE_END_RE.finditer(before)]
    return before[ends[-1] :] if ends else before


def _repeal_list_item(text: str, start: int, window: int) -> Governor | None:
    """Read one item of "ينهى العمل بالنصوص الآتية: 1- ... 2- المادة 3 من ..."."""
    before = text[max(0, start - window) : start]
    opening = None
    for opening in _LIST_OPENING_RE.finditer(before):
        pass
    if opening is None:
        return None
    between = before[opening.end() :]
    if any(
        not _NAMES_ARTICLE_NEXT_RE.match(heading.group("next"))
        for heading in _HEADING_RE.finditer(between)
    ):
        return None
    if _NEW_VERB_RE.search(between) or _BODY_VERB_RE.search(between):
        return None
    item = _LIST_ITEM_RE.search(between)
    if between.strip() and item is None:
        return None
    part = item.group("part") if item else None
    return Governor(Change.AMEND, part) if part else Governor(Change.REPEAL)


def _last_verb(clause: str, *, in_title: bool) -> re.Match[str] | None:
    last = None
    for verb in (_TITLE_VERB_RE if in_title else _BODY_VERB_RE).finditer(clause):
        if in_title or not _DESCRIBES_LAW_RE.search(clause[: verb.start()] + _leading_ba(verb)):
            last = verb
    return last


def _leading_ba(verb: re.Match[str]) -> str:
    return " " if not verb.group(0).startswith("ب") else "ب"


def _made_earlier_change(text: str, start: int, previous: list[tuple[int, int]]) -> bool:
    """True for the second law of "المعدلة بالقانون 36 والمرسوم التشريعي 94"."""
    while previous:
        segment = text[previous[-1][1] : start]
        if _EARLIER_CHANGE_RE.search(segment):
            return True
        # A comma starts the next item. The PDFs often print it inside the citation.
        if "،" in text[previous[-1][0] : start] or not _ONLY_JOINS_RE.match(segment):
            return False
        start = previous[-1][0]
        previous = previous[:-1]
    return False


def read_governor(
    text: str,
    *,
    start: int,
    end: int,
    earlier: list[tuple[int, int]],
    window: int,
    in_title: bool,
) -> Governor:
    """Find the change verb that acts on the citation at `start`, if there is one."""
    after = text[end : end + 90]
    clause = _clause_before(text, start, window)
    if _KEPT_IN_FORCE_RE.search(clause[-60:] + " " + after[:60]):
        return _NOT_GOVERNED
    if _DEEMED_AMENDED_RE.search(clause) and _DEEMED_TAIL_RE.match(after):
        return Governor(Change.AMEND)
    if _REPLACES_RE.search(clause):
        return Governor(Change.REPLACE)
    listed = None if in_title else _repeal_list_item(text, start, window)
    if listed is not None:
        return listed
    verb = _last_verb(clause, in_title=in_title)
    if verb is None or _NEGATED_RE.search(clause[: verb.start()]):
        return _NOT_GOVERNED
    offset = start - len(clause)
    bridge = clause[verb.end() :]
    previous = [span for span in earlier if span[0] >= offset + verb.end()]
    # Each citation in a list is read from the end of the one before it.
    segment = text[previous[-1][1] : start] if previous else bridge
    if not after.startswith("وتعديل") and _made_earlier_change(text, start, previous):
        return _NOT_GOVERNED
    if not _governs(bridge, segment, continues_list=bool(previous)):
        return _NOT_GOVERNED
    if _ADDS_RE.match(verb.group(0)) and _GRANTED_BY_RE.match(bridge):
        return _NOT_GOVERNED
    if _is_bare_item(text, start, previous) and _GROUND_RE.search(
        text[offset + verb.end() : previous[0][0]]
    ):
        return _NOT_GOVERNED
    # "المادة 8 من قانون الموازنة والمرسوم 30": the article belongs to the first law.
    object_text = _OTHER_LAW_RE.sub("", segment)
    if verb.group("amend"):
        return Governor(Change.AMEND, object_text)
    if _CREATED_BY_RE.search(object_text):
        if _BODY_CREATED_BY_RE.search(object_text):
            return _NOT_GOVERNED
        return Governor(Change.AMEND, object_text)
    if _PART_RE.search(object_text) or _shares_partial_scope(text, start, offset + verb.end(), previous):
        return Governor(Change.AMEND, object_text)
    return Governor(Change.REPEAL, object_text)


def _is_bare_item(text: str, start: int, previous: list[tuple[int, int]]) -> bool:
    """True when only "و" or "وأحكام" joins this law to the one before it."""
    return bool(previous) and bool(_BARE_ITEM_RE.match(text[previous[-1][1] : start]))


def _shares_partial_scope(
    text: str, start: int, verb_end: int, previous: list[tuple[int, int]]
) -> bool:
    """True when "the exemption in law A and law B" names only a part of each law."""
    if not _is_bare_item(text, start, previous):
        return False
    return bool(_SHARED_SCOPE_RE.search(text[verb_end : previous[0][0]]))


def _governs(bridge: str, segment: str, *, continues_list: bool) -> bool:
    if _NEW_VERB_RE.search(bridge) or _NEW_TEXT_RE.search(bridge):
        return False
    if _SWAPS_PLACE_RE.search(bridge) or _PASSIVE_REPEAL_RE.search(segment):
        return False
    if _EARLIER_CHANGE_RE.search(segment):
        return False
    if _GROUND_RE.search(segment) and not _CREATED_BY_RE.search(segment):
        return False
    if not continues_list:
        return True
    # A later citation belongs to the verb only when "و" joins it to the list.
    return bool(re.search(rf"(?:^|[\s،,/)]){_JOINED_OBJECT}$", segment))


_JOINED_OBJECT = (
    r"(?:و(?:ب|باحكام\s+|احكام\s+|كذلك\s+|الي\s+)?|"
    rf"و{_NAMED_LAW}(?:ب|بموجب\s+)|"
    r"(?:و|علي\s+|في\s+)(?:احكام\s+|نص\s+|عباره\s+|باحكام\s+|ب|الي\s+)?(?:ال)?(?:ماد|مواد|فقر|بند|بنود|جدول|رسوم|رسم|اعفا|احكام|اضافه).*)"
)


_RANGE_RE = re.compile(
    r"(?:من\s+)?(?:الماده\s+)?(\d{1,4})\s*[)/]?\s*(?:الي|حتي|وحتي|ولغايه|لغايه)\s*(?:غايه\s+)?(?:الماده\s+)?[(/]?\s*(\d{1,4})"
)
_REVERSED_RANGE_RE = re.compile(r"من\s+(\d{1,4})\s*[-–]\s*(\d{1,4})")
_ARTICLE_LIST_RE = re.compile(
    r"(?:الماد\w*|المواد|ماده|مواد|ينالمادت)\s*(?:ذوات\s+الارقام|ذات\s+الارقام|ذات\s+الرقم|رقم|ارقام)?"
    r"(?P<list>(?:[\s\d()/،,.:–-]|و(?=[\s\d(/])|الي(?=[\s\d(/])|و?حتي(?=[\s\d(/])|من(?=\s+[\d(/]))+)"
)
_ORDINALS = {
    "الاولي": 1, "الثانيه": 2, "الثالثه": 3, "الرابعه": 4, "الخامسه": 5, "السادسه": 6,
    "السابعه": 7, "الثامنه": 8, "التاسعه": 9, "العاشره": 10,
}
_ORDINAL_ARTICLE_RE = re.compile(rf"الماده\s+({'|'.join(_ORDINALS)}){_END}(?!\s+عشر)")
_MAX_RANGE = 120


def _expand(first: int, last: int) -> list[int]:
    low, high = min(first, last), max(first, last)
    return list(range(low, high + 1)) if high - low <= _MAX_RANGE else [first, last]


def article_numbers(object_text: str) -> tuple[str, ...]:
    """Return the article numbers that the object of a change names."""
    numbers: list[int] = []
    for match in _ARTICLE_LIST_RE.finditer(object_text):
        listed = match.group("list")
        spans = _RANGE_RE.search(listed) or _REVERSED_RANGE_RE.search(listed)
        if spans:
            numbers.extend(_expand(int(spans.group(1)), int(spans.group(2))))
            listed = listed[: spans.start()] + " " + listed[spans.end() :]
        numbers.extend(int(n) for n in re.findall(r"\d{1,4}", listed))
    numbers.extend(_ORDINALS[name] for name in _ORDINAL_ARTICLE_RE.findall(object_text))
    return tuple(str(number) for number in sorted(set(numbers)) if number)


_CITED_ARTICLES_RE = re.compile(
    r"(?P<articles>(?:الماد\w*|المواد)[^\u0621-\u064a]*(?:(?:رقم|ذوات\s+الارقام|و|الي|حتي|"
    + "|".join(_ORDINALS)
    + r")[^\u0621-\u064a]*)*)من\s+(?:احكام\s+)?(?:(?:ال)?قانون\s+(?:\S+\s+){0,9}?"
    r"(?:الصادر\w*\s+)?(?:ب|بموجب\s+)?)?$"
)


def cited_articles(text: str, start: int) -> tuple[str, ...]:
    """Return the articles that a plain citation names, as in "المادة 16 من القانون"."""
    match = _CITED_ARTICLES_RE.search(text[max(0, start - 160) : start])
    return article_numbers(match.group("articles")) if match else ()

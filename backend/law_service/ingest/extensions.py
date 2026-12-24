"""Move the end of a limited-time law when a later law extends it.

A law such as Legislative Decree 28/2013 runs for one year. Later laws say
"يمدد العمل بالمرسوم التشريعي رقم 28 ... سنة ثانية". Each of them moves the end
of the law it names. End dates are exclusive: the first day after the law ends.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Iterable, Optional

from law_service.ingest.application_period import (
    DATE_PATTERN,
    PERIOD_PATTERN,
    Period,
    add_months,
    find_named_date,
    named_date,
    normalise_clause_text,
    read_period,
)
from law_service.ingest.articles import split_articles
from law_service.ingest.identity import classify_kind

_YEAR_NUMBER = {"ثانيه": 2, "ثالثه": 3, "رابعه": 4, "خامسه": 5, "سادسه": 6, "سابعه": 7}
_EXTENDS_RE = re.compile(
    r"(?:يمدد|تمدد)\s+(?:العمل|مده\s+العمل|نفاذ|سريان)\s+(?:باحكام\s+|احكام\s+|ب)?"
    r"(?P<kind>(?:ال)?(?:مرسوم\s+التشريعي|قانون|مرسوم|قرار))\s+رقم\s*"
    r"[()/\s]*(?P<number>\d{1,4})[()/\s]*(?P<rest>.*)"
)
_NEXT_ARTICLE_RE = re.compile(r"\b(?:الماده|ماده)\s*[-–()/:.\s]*\d")
_CITED_YEAR_RE = re.compile(r"^\s*(?:لعام|لسنه)\s*[(/\s]*(?P<year>(?:19|20)\d{2})")
_CITED_DATE_RE = re.compile(
    rf"^\s*(?:الصادر\s+|المورخ\s+)?(?:ب?تاريخ|في)\s*(?P<date>{DATE_PATTERN})"
)
_NTH_YEAR_RE = re.compile(rf"\bل?سنه\s+(?P<nth>{'|'.join(_YEAR_NUMBER)})\b")
_UNTIL_RE = re.compile(
    rf"\bو?(?:لغايه|حتي)\s*(?:(?:غايه|نهايه|تاريخ|يوم)\s+)*{DATE_PATTERN}"
)
_FOR_PERIOD_RE = re.compile(rf"\bلمده\s*{PERIOD_PATTERN}")
_FROM_OWN_ISSUE_RE = re.compile(r"من\s+تاريخ\s+(?:صدور|نشر|نفاذ)\s*(?:ه\b|هذا)")
_OPERATIVE_DEADLINE_RE = re.compile(
    rf"خلال\s+(?:(?:مده|فتره|مهله)\s+)?(?:لا\s+تتجاوز\s+|اقصاها\s+)?{PERIOD_PATTERN}"
    r"[^.]{0,20}?من\s+تاريخ\s+(?:صدور|نفاذ)"
)
_PUBLICATION_ARTICLE_RE = re.compile(r"\bينشر\s+هذا\b")


@dataclass(frozen=True)
class Extension:
    """What one law says about extending another."""

    source_id: str
    source_start: date
    target_id: str
    cited_date: Optional[date]
    nth_year: int = 0
    until: Optional[date] = None
    period: Optional[Period] = None
    from_own_issue: bool = False
    is_whole_law: bool = True


def read_extension(law: Any) -> Optional[Extension]:
    """Read the extension that a prepared law makes, if it makes one."""
    text = normalise_clause_text(law.body)
    match = _EXTENDS_RE.search(text)
    if not match:
        return None
    rest = match.group("rest")
    next_article = _NEXT_ARTICLE_RE.search(rest)
    clause = rest[: next_article.start()] if next_article else rest
    cited_year = _CITED_YEAR_RE.match(clause)
    cited = _CITED_DATE_RE.match(clause)
    cited_date = find_named_date(cited.group("date")) if cited else None
    year = int(cited_year.group("year")) if cited_year else cited_date.year if cited_date else 0
    if not year:
        return None
    # The date that names the extended law is not the date it is extended to.
    clause = clause[cited.end() :] if cited else clause
    _, prefix, _, _ = classify_kind(match.group("kind"))
    until = _UNTIL_RE.search(clause)
    nth = _NTH_YEAR_RE.search(clause)
    period = _FOR_PERIOD_RE.search(clause)
    last_day = named_date(until) if until else None
    return Extension(
        source_id=law.law_id,
        source_start=law.effective_from,
        target_id=f"{prefix}-{int(match.group('number'))}-{year}",
        cited_date=cited_date,
        nth_year=_YEAR_NUMBER[nth.group("nth")] if nth else 0,
        until=last_day + timedelta(days=1) if last_day else None,
        period=read_period(period) if period else None,
        from_own_issue=bool(_FROM_OWN_ISSUE_RE.search(clause)),
        is_whole_law=_only_extends(law.body),
    )


def _only_extends(body: str) -> bool:
    """True when every article either extends another law or publishes this one."""
    texts = [normalise_clause_text(text) for _, text in split_articles(body).articles]
    return all(_EXTENDS_RE.search(text) or _PUBLICATION_ARTICLE_RE.search(text) for text in texts)


def _operative_deadline(law: Any) -> Optional[date]:
    """End of the period that a law without a stated term gives in its first article.

    It is used only for a law that a later law extends "from the end of its
    application", because that wording says the law did have an end.
    """
    text = normalise_clause_text(law.body)
    articles = [match.start() for match in _NEXT_ARTICLE_RE.finditer(text)]
    if not articles:
        return None
    first = text[articles[0] : articles[1] if len(articles) > 1 else None]
    until = _UNTIL_RE.search(first)
    last_day = named_date(until) if until else None
    if last_day and last_day >= law.effective_from:
        return last_day + timedelta(days=1)
    deadline = _OPERATIVE_DEADLINE_RE.search(first)
    period = read_period(deadline) if deadline else None
    return period.after(law.effective_from) if period else None


def _extended_end(extension: Extension, target: Any) -> Optional[date]:
    if extension.until:
        return extension.until
    if extension.nth_year:
        return add_months(target.effective_from, 12 * extension.nth_year)
    if not extension.period:
        return None
    if extension.from_own_issue:
        return extension.period.after(extension.source_start)
    old_end = target.effective_to or _operative_deadline(target)
    return extension.period.after(old_end) if old_end else None


def _with_end(law: Any, end: date, *, extended_by: str = "") -> Any:
    keywords = [word for word in law.keywords if not word.startswith("end_date:")]
    keywords.append(f"end_date:{end.isoformat()}")
    if extended_by:
        keywords.append(f"extended_by:{extended_by}")
    return replace(law, effective_to=end, keywords=tuple(keywords))


def _signed_on(law: Any, day: date) -> bool:
    """True when the signature under the law carries this date."""
    signature = normalise_clause_text(law.body)
    place = signature.rfind("دمشق")
    if place < 0:
        return False
    pattern = re.compile(rf"(?:الموافق|و)\s*(?:ل|في)?\s*(?P<date>{DATE_PATTERN})")
    return any(
        find_named_date(match.group("date")) == day
        for match in pattern.finditer(signature[place : place + 160])
    )


def _with_issue_date(law: Any, day: date) -> Any:
    old = f"issue_date:{law.effective_from.isoformat()}"
    keywords = tuple(f"issue_date:{day.isoformat()}" if word == old else word for word in law.keywords)
    return replace(law, effective_from=day, keywords=keywords)


def _with_confirmed_issue_date(target: Any, extension: Extension) -> Any:
    """Trust the signature over the web page when a later law cites the same day."""
    day = extension.cited_date
    page_date = f"issue_date:{target.effective_from.isoformat()}"
    if not day or day == target.effective_from or page_date not in target.keywords:
        return target
    if not _signed_on(target, day):
        return target
    corrected = _with_issue_date(target, day)
    if target.effective_to is None:
        return corrected
    shift = target.effective_from - day
    return _with_end(corrected, target.effective_to - shift)


def apply_extensions(laws: Iterable[Any]) -> list[Any]:
    """Return the laws with every extension carried to the law it extends."""
    ordered = list(laws)
    by_id = {law.law_id: law for law in ordered}
    found = [extension for extension in map(read_extension, ordered) if extension]
    for extension in sorted(found, key=lambda item: item.source_start):
        target = by_id.get(extension.target_id)
        if target is None or extension.target_id == extension.source_id:
            continue
        target = _with_confirmed_issue_date(target, extension)
        end = _extended_end(extension, target)
        if end is None or end <= (target.effective_to or target.effective_from):
            by_id[target.law_id] = target
            continue
        by_id[target.law_id] = _with_end(target, end, extended_by=extension.source_id)
        source = by_id[extension.source_id]
        if extension.is_whole_law and end > source.effective_from:
            by_id[source.law_id] = _with_end(source, end)
    return [by_id[law.law_id] for law in ordered]

"""Recover canonical law identity and Gregorian dates from filenames and page metadata."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from law_service.domain import InstrumentType

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PAGE_SUFFIX_RE = re.compile(r"_\d+$")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")

# Longer instrument phrases first so `المرسوم التشريعي` wins over `المرسوم`.
_FILENAME_KIND = (
    r"المرسوم\s+التشريعي|المرسوم\s+التشريعى|مرسوم\s+تشريعي|"
    r"المرسوم\s+الاشتراعي|المرسوم\s+الإشتراعي|المرسوم\s+االشتراعي|مرسوم\s+اشتراعي|"
    r"القرار\s+الجمهوري|قرار\s+جمهوري|"
    r"القرار\s+بقانون|قرار\s+بقانون|"
    r"القانون|قانون|المرسوم|مرسوم|القرار|قرار"
)
_NUM = r"[_/]?\s*\(?\s*(?P<num>\d{1,5})\s*\)?\s*[_/]?"
_FILENAME_META_RE = re.compile(
    rf"(?P<kind>{_FILENAME_KIND})"
    rf"\s*(?:رقم)?\s*{_NUM}\s*(?:لعام|لسنة|للعام|/)\s*(?P<year>(?:19|20)\d{{2}})",
    re.I,
)
_FILENAME_NUM_RE = re.compile(
    rf"(?P<kind>{_FILENAME_KIND})\s*(?:رقم)?\s*{_NUM}",
    re.I,
)

_PAGE_KIND = (
    r"مرسوم\s+تشريعي|مرسوم\s+اشتراعي|مرسوم\s+االشتراعي|"
    r"قرار\s+بقانون|قانون|مرسوم|قرار"
)
_PAGE_META_RE = re.compile(
    rf"(?P<kind>{_PAGE_KIND})\s*رقم\s*/?\s*(?P<num>\d{{1,5}})\s*/?\s*للعام\s*(?P<year>(?:19|20)\d{{2}})",
    re.I,
)
_SECTION_RE = re.compile(r"القسم\s*:\s*([^\n]+)")

_ISO_DATE_RE = re.compile(r"(19|20)\d{2}-\d{2}-\d{2}")
_FLEX_ISO_RE = re.compile(r"((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})")
_ISSUE_DATE_RE = re.compile(
    r"التاريخ\s*-\s*(?:ميالدي|ميلادي)\s*:?\s*((?:19|20)\d{2}-\d{1,2}-\d{1,2})"
)
_PUBLICATION_DATE_RE = re.compile(
    r"نشر\s+بتاريخ\s*:?\s*((?:19|20)\d{2}-\d{1,2}-\d{1,2})"
)
_PARLIAMENT_DATE_RES = (_ISSUE_DATE_RE, _PUBLICATION_DATE_RE)
_NOT_IN_FORCE_RE = re.compile(r"غير\s*نافذ")
_PAGE_STATUS_RE = re.compile(
    r"معلومات\s+عن\s+هذا\s+القانون\s*:?\s*([^\n]+)"
)
_MARSOUM_DATE_RE = re.compile(r"(?im)^Date\s*:\s*((?:19|20)\d{2}-\d{2}-\d{2})")
_SLASH_DATE_RE = re.compile(
    r"(?:الموافق\s*لـ?\s*)?(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*((?:19|20)\d{2})"
)

_MONTHS_AR = {
    "كانون الثاني": 1,
    "يناير": 1,
    "شباط": 2,
    "فبراير": 2,
    "آذار": 3,
    "مارس": 3,
    "نيسان": 4,
    "أبريل": 4,
    "ابريل": 4,
    "أيار": 5,
    "مايو": 5,
    "ايار": 5,
    "حزيران": 6,
    "يونيو": 6,
    "تموز": 7,
    "يوليو": 7,
    "آب": 8,
    "أغسطس": 8,
    "اغسطس": 8,
    "أيلول": 9,
    "سبتمبر": 9,
    "ايلول": 9,
    "تشرين الأول": 10,
    "تشرين الاول": 10,
    "أكتوبر": 10,
    "اكتوبر": 10,
    "تشرين الثاني": 11,
    "نوفمبر": 11,
    "كانون الأول": 12,
    "كانون الاول": 12,
    "ديسمبر": 12,
}
_AR_MONTH_DATE_RE = re.compile(
    r"(\d{1,2})\s+(" + "|".join(sorted(_MONTHS_AR, key=len, reverse=True)) + r")\s+((?:19|20)\d{2})"
)


@dataclass(frozen=True)
class InstrumentIdentity:
    law_id: str
    law_number: str
    year: int
    number: str
    instrument_type: InstrumentType
    issuing_authority: str
    title_hint: str
    source: str


@dataclass(frozen=True)
class DateParse:
    value: date
    precision: str  # day | month | year


def _ascii_digits(text: str) -> str:
    return (text or "").translate(_DIGIT_MAP)


def classify_kind(kind_raw: str) -> tuple[InstrumentType, str, str, str]:
    kind = re.sub(r"\s+", " ", (kind_raw or "").strip())
    if "جمهوري" in kind:
        return (
            InstrumentType.PRESIDENTIAL_DECREE,
            "PRES-DEC",
            "Presidential Decree",
            "President of the Republic",
        )
    if "تشريعي" in kind or "تشريعى" in kind or "اشتراعي" in kind or "االشتراعي" in kind or "الإشتراعي" in kind:
        return (
            InstrumentType.LEGISLATIVE_DECREE,
            "LEG-DECREE",
            "Legislative Decree",
            "President of the Republic (Legislative)",
        )
    if "بقانون" in kind:
        return (
            InstrumentType.PARLIAMENTARY_LAW,
            "LAW",
            "Law",
            "People's Assembly",
        )
    if kind.startswith("قرار") or kind.startswith("القرار") or kind == "قرار":
        return (
            InstrumentType.NATIONAL_REGULATION,
            "REG",
            "Decision",
            "Competent national authority",
        )
    if "قانون" in kind or kind in {"القانون", "قانون"}:
        return (
            InstrumentType.PARLIAMENTARY_LAW,
            "LAW",
            "Law",
            "People's Assembly",
        )
    return (
        InstrumentType.PRESIDENTIAL_DECREE,
        "PRES-DEC",
        "Presidential Decree",
        "President of the Republic",
    )


def _identity_from_parts(
    *,
    kind_raw: str,
    number: str,
    year: int,
    title_hint: str,
    source: str,
) -> InstrumentIdentity:
    inst, prefix, label, authority = classify_kind(kind_raw)
    num = str(int(number))
    return InstrumentIdentity(
        law_id=f"{prefix}-{num}-{year}",
        law_number=f"{label} {num}/{year}",
        year=year,
        number=num,
        instrument_type=inst,
        issuing_authority=authority,
        title_hint=title_hint,
        source=source,
    )


def _year_hint_from_path(path: Path) -> Optional[int]:
    for part in (path.parent.name, path.parent.parent.name if path.parent.parent else ""):
        if _YEAR_RE.fullmatch(part or ""):
            return int(part)
    return None


def is_standalone_implementing_instructions(path: Path) -> bool:
    title = clean_source_title(path)
    return title.startswith("التعليمات التنفيذية") or title.startswith("تعليمات تنفيذية")


def _filename_match_is_own_instrument(title: str, match: re.Match[str]) -> bool:
    """Accept a filename match only when it names this file, not a later citation."""
    prefix = title[: match.start()].strip(" \t-–—:")
    if not prefix:
        return True
    if match.start() <= 8:
        return True
    # Named codes often lead with the popular title, then the instrument.
    if " - " in title[: match.start()] or title[: match.start()].rstrip().endswith(("-", "–")):
        return True
    return False


def parse_filename_identity(
    path: Path,
    *,
    year_hint: Optional[int] = None,
) -> Optional[InstrumentIdentity]:
    stem = _PAGE_SUFFIX_RE.sub("", path.stem)
    stem = _ascii_digits(stem)
    title = re.sub(r"^\d+_", "", stem).strip() or stem
    if is_standalone_implementing_instructions(path):
        # Cited parent laws are not this document's identity.
        match = _FILENAME_META_RE.search(title)
        if (
            match
            and _filename_match_is_own_instrument(title, match)
            and match.group("kind").startswith(("القرار", "قرار"))
        ):
            return _identity_from_parts(
                kind_raw=match.group("kind"),
                number=match.group("num"),
                year=int(match.group("year")),
                title_hint=title,
                source="filename",
            )
        return None
    match = _FILENAME_META_RE.search(title)
    if match and _filename_match_is_own_instrument(title, match):
        return _identity_from_parts(
            kind_raw=match.group("kind"),
            number=match.group("num"),
            year=int(match.group("year")),
            title_hint=title,
            source="filename",
        )
    match = _FILENAME_NUM_RE.search(title)
    year = year_hint or _year_hint_from_path(path)
    if match and year and _filename_match_is_own_instrument(title, match):
        return _identity_from_parts(
            kind_raw=match.group("kind"),
            number=match.group("num"),
            year=year,
            title_hint=title,
            source="filename",
        )
    return None


def parse_page_identity(metadata_text: str, *, title_hint: str = "") -> Optional[InstrumentIdentity]:
    text = _ascii_digits(metadata_text or "")
    match = _PAGE_META_RE.search(text)
    if not match:
        return None
    kind = match.group("kind")
    section = _SECTION_RE.search(text)
    if section:
        section_kind = section.group(1).strip()
        if section_kind:
            kind = section_kind
    return _identity_from_parts(
        kind_raw=kind,
        number=match.group("num"),
        year=int(match.group("year")),
        title_hint=title_hint or match.group(0),
        source="page",
    )


def resolve_identity(
    path: Path,
    metadata_text: str,
    *,
    title_hint: str = "",
    year_hint: Optional[int] = None,
    source_kind: str = "parliament",
) -> Optional[InstrumentIdentity]:
    """Recover the instrument on this file, not a later cited parent law."""
    if is_standalone_implementing_instructions(path):
        return parse_filename_identity(path, year_hint=year_hint)
    filename_id = parse_filename_identity(path, year_hint=year_hint)
    page_id = parse_page_identity(metadata_text, title_hint=title_hint)
    if filename_id and page_id and filename_id.number == page_id.number and filename_id.year == page_id.year:
        # Keep the filename instrument type when number and year already agree.
        return filename_id
    if filename_id:
        return filename_id
    return page_id


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_signing_date_from_arabic(text: str) -> Optional[date]:
    """Parse Levantine signing dates such as `15 كانون الأول 2026`."""
    probe = _ascii_digits(text or "")
    match = _AR_MONTH_DATE_RE.search(probe)
    if not match:
        return None
    day = int(match.group(1))
    month = _MONTHS_AR[match.group(2)]
    year = int(match.group(3))
    return _safe_date(year, month, day)


def _parse_flex_iso(raw: str) -> Optional[date]:
    match = _FLEX_ISO_RE.fullmatch((raw or "").strip())
    if not match:
        match = _FLEX_ISO_RE.search(raw or "")
    if not match:
        return None
    return _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def parse_issue_date(metadata_text: str) -> Optional[date]:
    match = _ISSUE_DATE_RE.search(_ascii_digits(metadata_text or ""))
    return _parse_flex_iso(match.group(1)) if match else None


def parse_publication_date(metadata_text: str) -> Optional[date]:
    match = _PUBLICATION_DATE_RE.search(_ascii_digits(metadata_text or ""))
    return _parse_flex_iso(match.group(1)) if match else None


def parse_gregorian_date(
    *,
    metadata_text: str,
    marsoum_headers: Optional[dict[str, str]] = None,
    path: Optional[Path] = None,
    year_hint: Optional[int] = None,
    body: str = "",
) -> DateParse:
    """Pick the first reliable Gregorian date, recording precision."""
    headers = marsoum_headers or {}
    meta = _ascii_digits(metadata_text or "")
    body_ascii = _ascii_digits(body or "")

    for pattern in _PARLIAMENT_DATE_RES:
        match = pattern.search(meta)
        if match:
            parsed = _parse_flex_iso(match.group(1))
            if parsed:
                return DateParse(parsed, "day")

    header_date = headers.get("date", "").strip()
    if _ISO_DATE_RE.fullmatch(header_date):
        return DateParse(date.fromisoformat(header_date), "day")

    marsoum_match = _MARSOUM_DATE_RE.search(meta)
    if marsoum_match:
        return DateParse(date.fromisoformat(marsoum_match.group(1)), "day")

    signing = parse_signing_date_from_arabic(body_ascii) or parse_signing_date_from_arabic(meta)
    if signing and (year_hint is None or signing.year == year_hint):
        return DateParse(signing, "day")

    slash = _SLASH_DATE_RE.search(body_ascii) or _SLASH_DATE_RE.search(meta)
    if slash:
        day, month, year = int(slash.group(1)), int(slash.group(2)), int(slash.group(3))
        parsed = _safe_date(year, month, day)
        if parsed and (year_hint is None or parsed.year == year_hint):
            return DateParse(parsed, "day")

    if path is not None:
        parent = path.parent.name
        grand = path.parent.parent.name if path.parent.parent else ""
        if parent.isdigit() and 1 <= int(parent) <= 12 and _YEAR_RE.fullmatch(grand or ""):
            return DateParse(date(int(grand), int(parent), 1), "month")
        if _YEAR_RE.fullmatch(parent):
            year_hint = year_hint or int(parent)

    year = year_hint or 1900
    if year < 1900 or year > 2100:
        year = 1900
    return DateParse(date(year, 1, 1), "year")


def page_status_line(metadata_text: str) -> str:
    match = _PAGE_STATUS_RE.search(metadata_text or "")
    return match.group(1).strip() if match else ""


def page_source_not_in_force(metadata_text: str) -> bool:
    line = page_status_line(metadata_text)
    if line:
        return bool(_NOT_IN_FORCE_RE.search(line))
    return bool(re.search(r"(?m)^\s*غير\s*نافذ\s*$", metadata_text or ""))


def page_status_is_active(metadata_text: str) -> bool:
    if page_source_not_in_force(metadata_text):
        return False
    line = page_status_line(metadata_text)
    if line:
        return "نافذ" in line
    return bool(re.search(r"(?m)^\s*نافذ\s*$", metadata_text or ""))


def clean_source_title(path: Path, title_hint: str = "") -> str:
    stem = _PAGE_SUFFIX_RE.sub("", path.stem)
    stem = re.sub(r"^\d+_", "", stem).strip()
    title = (title_hint or stem or path.stem).strip()
    title = re.sub(r"^\d+_", "", title).strip()
    return title or stem or path.stem


def filename_aliases(path: Path, title_ar: str) -> tuple[str, ...]:
    stem = clean_source_title(path)
    aliases = [title_ar, stem]
    amending = bool(re.search(r"تعديل|إلغاء|الغاء", f"{title_ar} {stem}"))
    # Named codes only for the instrument itself, not later amending titles.
    blob = f"{title_ar} {stem}"
    if not amending:
        if "القانون المدني" in blob or stem.endswith("المدني"):
            aliases.append("القانون المدني")
        if "قانون الإدارة المحلية" in blob:
            aliases.append("قانون الإدارة المحلية")
            aliases.append("الإدارة المحلية")
    return tuple(dict.fromkeys(a.strip() for a in aliases if a and a.strip()))

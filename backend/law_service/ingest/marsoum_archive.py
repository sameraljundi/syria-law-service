"""Check decrees read from Syrian Memory scans against the archive's own records.

The archive's texts and titles were read from pictures by a program, so a digit
can be wrong. The name of the uploaded file was written by a person. It gives the
number and year when the title disagrees with it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

TEXT_FROM_SCAN_MARKER = "text_from_scan"
SCAN_TEXT_DOUBTFUL_MARKER = "scan_text_doubtful"
ID_CORRECTED_PREFIX = "id_corrected_from:"

_INDEX_NAMES = ("results.json", "results-2026.json")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MARKS_RE = re.compile(r"[\u0640\u064b-\u0652\u200e\u200f\u202a-\u202e]")
_DECREE_RE = re.compile(
    r"(?P<lead>مرسوم\s*(?:التشريعي\s*|تشريعي\s*)?(?:رقم)?\s*[-_(/\[ ]*)(?P<number>\d{1,4})"
    r"(?P<middle>[-_)/\] ]*\s*(?:لعام|لسنة|عام)\s*[-_(/ ]*)(?P<year>(?:19|20)\d\d)"
)
_DECREE_NUMBER_RE = re.compile(r"مرسوم\s*(?:التشريعي\s*|تشريعي\s*)?(?:رقم)?\s*[-_(/\[ ]*(\d{1,4})")
_PREAMBLE_RE = re.compile(r"بناء|بموجب|استناد|وعلى|يرسم")
_YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_SIGNATURE_RE = re.compile(r"رئيس\s+الجمهورية")
_SIGNATURE_WINDOW = 200
_SCAN_TYPES = ("image/", "application/pdf")


@dataclass(frozen=True)
class ArchiveRecord:
    """The files that the archive holds for one document."""

    file_names: tuple[str, ...] = ()
    is_scan: bool = False


@dataclass(frozen=True)
class ScanCheck:
    """What the text says about its own number and year."""

    doubtful: bool = False
    wrong_year: bool = False


def _plain(text: str) -> str:
    return _MARKS_RE.sub("", text or "").translate(_DIGITS)


def _files(record: dict[str, Any]) -> list[dict[str, Any]]:
    files = record.get("files")
    return [item for item in files if isinstance(item, dict)] if isinstance(files, list) else []


@lru_cache(maxsize=4)
def _read_index(folder: Path) -> dict[str, ArchiveRecord]:
    records: dict[str, ArchiveRecord] = {}
    for name in _INDEX_NAMES:
        index_path = folder / name
        if not index_path.is_file():
            continue
        for record in json.loads(index_path.read_text(encoding="utf-8")):
            files = _files(record)
            records[str(record.get("id") or "")] = ArchiveRecord(
                file_names=tuple(str(item.get("fileName") or "") for item in files),
                is_scan=any(str(item.get("contentType") or "").startswith(_SCAN_TYPES) for item in files),
            )
    return records


def read_archive_record(path: Path, document_id: str) -> ArchiveRecord:
    """Return the archive's record for a saved text, or an empty one."""
    for folder in path.parents:
        if any((folder / name).is_file() for name in _INDEX_NAMES):
            return _read_index(folder).get(document_id, ArchiveRecord())
    return ArchiveRecord()


def correct_title(title: str, record: ArchiveRecord) -> str:
    """Give the title the number and year of the file name when they disagree."""
    readable = title.translate(_DIGITS)
    named = _DECREE_RE.search(readable)
    cited = {(match.group("number"), match.group("year")) for match in _DECREE_RE.finditer(readable)}
    if named is None:
        return title
    found = [match for match in map(_DECREE_RE.search, map(_plain, record.file_names)) if match]
    # A file can also carry the number of a decree that this one amends.
    if not found or any((match.group("number"), match.group("year")) in cited for match in found):
        return title
    number, year = found[0].group("number"), found[0].group("year")
    return _DECREE_RE.sub(lambda m: f"{m.group('lead')}{number}{m.group('middle')}{year}", readable, count=1)


def _own_heading(text: str) -> str:
    preamble = _PREAMBLE_RE.search(text)
    return text[: preamble.start()] if preamble else text[:200]


def _signature(text: str) -> str:
    """Return what follows the president's title at the end of the decree."""
    places = list(_SIGNATURE_RE.finditer(text, max(0, len(text) - _SIGNATURE_WINDOW)))
    return text[places[0].end() :] if places else ""


def check_scan_text(
    body: str, *, number: Optional[str], year: int, archive_year: Optional[int]
) -> ScanCheck:
    """Compare a decree's heading and signature with its number and year.

    `number` is None for a decision, whose first lines can cite a decree.
    """
    text = _plain(body)
    heading = _own_heading(text)
    numbered = _DECREE_NUMBER_RE.search(heading)
    years = set(_YEAR_RE.findall(heading))
    signed = set(_YEAR_RE.findall(_signature(text)))
    expected = {str(year), str(archive_year or year)}
    wrong_year = any(found and not found & expected for found in (years, signed))
    wrong_number = number is not None and numbered is not None and numbered.group(1) != number
    return ScanCheck(doubtful=wrong_year or wrong_number, wrong_year=wrong_year)

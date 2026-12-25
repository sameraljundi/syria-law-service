"""Normalize extracted Arabic law text: NFKC, bidi, and parliament chrome."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_BIDI_CONTROLS = dict.fromkeys(
    map(
        ord,
        "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u061c\ufeff",
    ),
    None,
)

# Whole-line footer markers. These must not match inside a law sentence such as
# "تحدد شروط الاستخدام وأصوله".
_FOOTER_LINE_MARKERS = (
    "عدد المشاهدات",
    "التعليقات",
    "إرسال تعليق",
    "شروط الاستخدام",
    "خريطة الموقع",
    "مجلس الشعب السوري",
    "جميع الحقوق محفوظة",
)

_CHROME_LINE_RE = re.compile(
    r"^(?:"
    r"\d{1,2}|"
    r"<<|>>|<|>|"
    r"أح|أث|ث|أر|خ|ج|س|"
    r"حزيران\s+\d{4}|"
    r"ل?ا?\s*يوجد حدث مرتبط باليوم|"
    r"لايوجد حدث مرتبط باليوم|"
    r"اليوجد حدث مرتبط باليوم|"
    r"Change Language|"
    r"عن المجلس|رئيس المجلس|الرئيسية|عودة لنتائج البحث|"
    r"أعضاء مجلس الشعب|مجموعة التشريعات السورية|مكتبة البرلماني|"
    r"البحث ضمن الموقع|مكتبة المجلس|رزنامة نشاطات المجلس|"
    r"تبليغ عن خطأ في التشريعات|تدقيق وتنسيق|"
    r"إرسال تعليق\s*:?|الاسم الكامل\s*:?|البريد الإلكتروني\s*:?|البلد\s*:.*|تعليقك\s*:?|"
    r"التعليقات\s*:?|"
    r".*المحامي ناهل المصري.*|"
    r".*املمحامي ناهل املصري.*|"
    r"\.?mz[.\s]*(?:nm)?|"
    r"pdf\._\d+|"
    r"التاريخ\s*[-–]?\s*(?:هجري|ميلادي|ميالدي)\s*:?\s*[\d\-/\s]*:?|"
    r"نشر\s+بتاريخ\s*:?\s*[\d\-/\s]*:?|"
    r"القسم\s*:.*|"
    r"معلومات عن هذا القانون\s*:?.*"
    r")$"
)

_SCRAP_LINE_RE = re.compile(
    r"^(?:[اكلفقثىة]|لا|قا|لل|ال|ـ|\s|[\u064B-\u0652]){1,24}$"
)

_APPENDIX_HEADING_RE = re.compile(
    r"^(?:"
    r"التعليمات التنفيذية(?:\s+للقانون|\s+للمرسوم|\s+لمرسوم)?|"
    r"قوانين تلغي هذا القانون|"
    r"قوانين ملغاة|"
    r"قوانين معدلة|"
    r"قوانين مرتبطة|"
    r"اقرأ أيضاً?|"
    r"وفيما يلي ضوء على التعليمات"
    r")"
)

_BODY_START_RE = re.compile(
    r"^(?:"
    r"رئيس الجمهورية|رئيس مجلس|مجلس الشعب|"
    r"المادّ?ة|مادّ?ة|\(المادة|/مادة|"
    r"باب |الفصل |"
    r"يرسم ما يلي|يقرر ما يلي|يصدر ما يلي|"
    r"وفيما يلي نص"
    r")"
)

_MARKDOWN_RE = re.compile(r"\*\*|(?m:^[ \t]*#{1,6}[ \t]+)")
_MARSOUM_RULE_RE = re.compile(r"^={10,}\s*$", re.M)


@dataclass(frozen=True)
class CleanedDocument:
    """Cleaned extraction with a metadata window kept for identity and dates."""

    raw_cleaned: str
    metadata_text: str
    body: str
    marsoum_headers: dict[str, str]


def _strip_markdown(text: str) -> str:
    """Remove the bold and heading signs that the scan reader added around headings."""
    return _MARKDOWN_RE.sub("", text)


def strip_bidi_controls(text: str) -> str:
    return (text or "").translate(_BIDI_CONTROLS)


def repair_arabic_letters(text: str) -> str:
    """Compatibility wrapper: letter repair now happens during dual PDF extraction."""
    return _normalize_unicode(text)


def _normalize_unicode(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = strip_bidi_controls(text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def parse_marsoum_headers(text: str) -> tuple[dict[str, str], str]:
    """Split a Syrian Memory sidecar into headers and body when present."""
    headers: dict[str, str] = {}
    match = _MARSOUM_RULE_RE.search(text)
    head = text[: match.start()] if match else ""
    body = text[match.end() :] if match else text
    if match or re.search(r"(?im)^Title\s*:", text[:800]):
        for line in (head or text[:800]).splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            if key.lower() in {"title", "date", "type", "lang", "issuer", "url", "id"}:
                headers[key.lower()] = value.strip()
        if match:
            return headers, body.strip()
    return headers, text


def _is_footer_line(stripped: str) -> bool:
    compact = re.sub(r"\s+", " ", stripped)
    return any(compact.startswith(marker) or marker in compact[:40] for marker in _FOOTER_LINE_MARKERS)


def _cut_footer(text: str) -> str:
    """Drop the parliament page footer, starting at the views line when present."""
    lines = (text or "").splitlines()
    cut = len(lines)
    views_at = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        # The views line starts the parliament footer. Comment-form headings can
        # appear earlier, with signature text still following them.
        if stripped.startswith("عدد المشاهدات"):
            views_at = index
            break
    if views_at is not None:
        cut = views_at
    else:
        # Without a views line, only trim a trailing run of whole-line footer markers.
        index = len(lines) - 1
        while index >= 0 and (not lines[index].strip() or _is_footer_line(lines[index].strip())):
            if lines[index].strip() and _is_footer_line(lines[index].strip()):
                cut = index
            index -= 1
    return "\n".join(lines[:cut])


def _drop_chrome_lines(text: str) -> str:
    kept: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        if _CHROME_LINE_RE.match(stripped) or _SCRAP_LINE_RE.match(stripped):
            continue
        kept.append(stripped)
    collapsed: list[str] = []
    blank = False
    for line in kept:
        if not line:
            if not blank and collapsed:
                collapsed.append("")
            blank = True
            continue
        collapsed.append(line)
        blank = False
    return "\n".join(collapsed).strip()


# A line that is only a signature or a signing date. "الشرع" must not match "الشرعية".
_TATWEEL_RE = re.compile("\u0640+")
_SIGNATURE_LINE_RE = re.compile(
    r"^(?:"
    r"(?:صدر\s+في\s+)?دمشق(?:\s+في)?(?:هجري|ميلادي|الموافق|[\s\d/\-:.،همول])*+|"
    r"صدر\s+في\s.{0,40}|"
    r"(?:رئيس\s+(?:الجمهورية|الدولة|مجلس\s+الوزراء|مجلس\s+الرئاسة|المجلس\s+الوطني.{0,30}))"
    r"(?:\s+العربية\s+السورية)?|"
    r"(?:الرئيس\s+|الفريق\s+|الدكتور\s+)?(?:بشار|حافظ)\s+ا?ل[أاآ]?سد|"
    r"(?:الرئيس\s+)?[أا]حمد\s+(?:حسين\s+)?الشرع|"
    r"(?:تم\s+التدقيق.{0,40})?المحامي\s.{0,30}"
    r")[\s.،]*$"
)
_PUBLICATION_ARTICLE_RE = re.compile(r"(?:ينشر|يبلغ)\s+هذا\s")
_SIGNATURE_WINDOW = 6
_DECISION_HEADER_RE = re.compile(r"^قرار\s+رقم")
# "التعليمات التنفيذية: التعليمات التنفيذية للقانون." defines a term.
_INSTRUCTIONS_DEFINITION_RE = re.compile(r"^التعليمات التنفيذية\s*(?::|\.\.)\s*\S")
_ARTICLE_LINE_RE = re.compile(r"^[(/\s]*(?:المادّ?ة|مادّ?ة)[\s()/:.\-–—ـ]*(\d{1,4})")
_ARABIC_WORD_RE = re.compile(r"[\u0621-\u064A]{4,}")


def _is_signature_line(line: str) -> bool:
    return bool(_SIGNATURE_LINE_RE.match(_TATWEEL_RE.sub("", line.strip())))


def _follows_signature(lines: list[str], index: int) -> bool:
    """True when a signature, signing date, or publication article ends just above."""
    above = [line.strip() for line in lines[:index] if line.strip()][-_SIGNATURE_WINDOW:]
    return any(_is_signature_line(line) for line in above) or any(
        _PUBLICATION_ARTICLE_RE.search(line) for line in above[-2:]
    )


def _own_articles_continue(lines: list[str], index: int) -> bool:
    """True when the numbering of the law's own articles goes on after this line."""

    def _numbers(part: list[str]) -> list[int]:
        return [int(m.group(1)) for m in map(_ARTICLE_LINE_RE.match, part) if m]

    before = _numbers(lines[:index])
    after = _numbers(lines[index:])
    return bool(before and after) and after[0] == before[-1] + 1


def _is_appendix_heading(lines: list[str], index: int) -> bool:
    """True when this line titles a separate document or link list after the law."""
    stripped = lines[index].strip()
    is_instructions = stripped.startswith("التعليمات التنفيذية")
    is_attached = bool(re.match(r"^القرار\b", stripped)) and "التعليمات التنفيذية" in stripped
    if not (_APPENDIX_HEADING_RE.match(stripped) or is_attached):
        return False
    if _own_articles_continue(lines, index):
        return False
    if is_instructions or is_attached:
        return not _INSTRUCTIONS_DEFINITION_RE.match(stripped) and _follows_signature(lines, index)
    prior_has_body = any(
        re.match(r"(?:المادة|مادة|رئيس الجمهورية|يرسم ما يلي)", line) for line in lines[:index]
    )
    # A page whose first remaining heading is a repeal list has no law body.
    return index > 3 or not prior_has_body


def _drop_scrap_after_signature(lines: list[str]) -> list[str]:
    """Drop stray marks under the signature. Names and law text are always kept."""
    signature_at = None
    for index, line in enumerate(lines):
        if _is_signature_line(line):
            signature_at = index
    if signature_at is None:
        return lines
    if any(_ARABIC_WORD_RE.search(line) for line in lines[signature_at + 1 :]):
        return lines
    return lines[: signature_at + 1]


def _cut_page_appendix(text: str) -> str:
    """Drop trailing parliament appendices that are not part of the law text."""
    lines = text.splitlines()
    cut = next(
        (index for index in range(len(lines)) if _is_appendix_heading(lines, index)),
        len(lines),
    )
    kept = lines[:cut]
    while kept and (not kept[-1].strip() or _DECISION_HEADER_RE.match(kept[-1].strip())):
        kept.pop()
    return "\n".join(_drop_scrap_after_signature(kept)).strip()


_ORDINAL_CITATION_RE = re.compile(r"^(?:المادة|مادة)\s+(?:[^\d\s(]+ة|\d+)\s*من[ه\s]")
_MIN_WORDS_AFTER_OPENING = 15


def _is_body_start(lines: list[str], index: int) -> bool:
    """True when this line opens the law, not when it signs it or cites an article."""
    stripped = lines[index].strip()
    if not _BODY_START_RE.match(stripped) or _ORDINAL_CITATION_RE.match(stripped):
        return False
    if not stripped.startswith("رئيس"):
        return True
    following = sum(len(line.split()) for line in lines[index + 1 :])
    return following >= _MIN_WORDS_AFTER_OPENING


def _extract_legal_body(cleaned: str) -> str:
    text = _cut_footer(cleaned)
    نافذ_idx = text.find("نافذ")
    if نافذ_idx != -1:
        text = text[نافذ_idx + len("نافذ") :]
    text = _drop_chrome_lines(text)
    text = _cut_page_appendix(text)

    marker = "وفيما يلي نص"
    marker_idx = text.find(marker)
    if marker_idx != -1:
        after = text[marker_idx:]
        newline = after.find("\n")
        text = after[newline + 1 :] if newline != -1 else after

    lines = text.splitlines()
    start = next((i for i in range(len(lines)) if _is_body_start(lines, i)), 0)
    body = "\n".join(lines[start:]).strip()
    return body or text.strip()


def clean_extracted_text(raw: str, *, source_kind: str = "parliament") -> CleanedDocument:
    """Clean extracted text and keep a metadata block for identity/date parsing."""
    normalized = _normalize_unicode(raw)
    marsoum_headers, without_sidecar = parse_marsoum_headers(normalized)
    metadata_text = _normalize_unicode(raw)
    if source_kind == "marsoum":
        body = _drop_chrome_lines(_cut_footer(_strip_markdown(without_sidecar)))
    else:
        body = _extract_legal_body(normalized)
    return CleanedDocument(
        raw_cleaned=without_sidecar.strip(),
        metadata_text=metadata_text,
        body=body.strip(),
        marsoum_headers=marsoum_headers,
    )

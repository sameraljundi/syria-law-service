"""Shared display/manifest text cleaning (CJK bleed, site footers)."""
from __future__ import annotations

import re

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3000-\u303f]")

# Syrian Parliament (and similar) website chrome scraped into law text.
_FOOTER_LINE_RE = re.compile(
    r"(?i)^\s*(?:"
    r"mz"
    r"|شروط\s*ال(?:ا)?ستخدام"
    r"|الخصوصية"
    r"|ال?تصال\s*بنا"
    r"|خريطة\s*الموقع"
    r"|جميع\s*الحقوق\s*محفوظة.*"
    r"|مجلس\s*الشعب\s*السوري\s*$"
    r"|.*مجلس\s*الشعب\s*السوري\s*$"
    r"|\d{4}\s*[-–]\s*\d{4}\s*©.*"
    r"|©\s*\d{4}.*"
    r"|.*عدد\s*المشاهدات.*"
    r"|:?\s*إرسال\s*تعليق\s*:?"
    r"|:?\s*ال(?:ا)?سم\s*الكامل\s*:?"
    r"|:?\s*البريد\s*الا?لكترون\w*\s*:?"
    r"|:?\s*البلد\s*:?"
    r"|:?\s*تعليقك\s*:?"
    r"|:?\s*الكود\s*:?"
    r"|يرجى\s*ادخال\s*رمز\s*التحقق.*"
    r"|حالة\s*الحرف\s*غير\s*مهمة.*"
    r"|وبعد\s*الانتهاء\s*انقر.*"
    r"|سوريا\s*$"
    r")\s*$"
)

_FOOTER_START_RE = re.compile(
    r"(?is)"
    r"(?:"
    r"(?:^|\n)\s*mz\s*(?:\n|$)"
    r"|(?:^|\n)\s*شروط\s*ال(?:ا)?ستخدام"
    r"|(?:^|\n)\s*الخصوصية\s*(?:\n|$)"
    r"|(?:^|\n)\s*ال?تصال\s*بنا"
    r"|(?:^|\n)\s*خريطة\s*الموقع"
    r"|\d{4}\s*[-–]\s*\d{4}\s*©"
    r"|جميع\s*الحقوق\s*محفوظة"
    r"|عدد\s*المشاهدات"
    r"|إرسال\s*تعليق"
    r"|يرجى\s*ادخال\s*رمز\s*التحقق"
    r")"
)

_GARBAGE_RE = re.compile(
    r"(请稍后重试|请使用中文|请重新开始|翻译结束|保持原有|您希望继续|请提供需要翻译|请严格按照)"
)


def strip_cjk(text: str) -> str:
    if not text:
        return ""
    if not CJK_RE.search(text) and not _GARBAGE_RE.search(text):
        return text
    ratio = len(CJK_RE.findall(text)) / max(len(text), 1)
    if ratio >= 0.25:
        return ""
    cleaned = CJK_RE.sub("", text)
    cleaned = _GARBAGE_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def strip_site_footer(text: str) -> str:
    """Remove parliament/website footer and comment-form chrome from scraped text."""
    if not text:
        return ""
    # Truncate from first strong footer anchor when the tail looks like site chrome.
    m = _FOOTER_START_RE.search(text)
    if m:
        tail = text[m.start() :]
        footer_signals = (
            "عدد المشاهدات",
            "رمز التحقق",
            "خريطة الموقع",
            "إرسال تعليق",
            "الحقوق محفوظة",
            "شروط",
        )
        if any(s in tail for s in footer_signals) or m.start() > max(80, int(len(text) * 0.35)):
            text = text[: m.start()]

    lines: list[str] = []
    for line in text.splitlines():
        if _FOOTER_LINE_RE.match(line):
            continue
        # Drop lines that are only a view-count number + label fragments
        if re.search(r"عدد\s*المشاهدات", line):
            continue
        lines.append(line)

    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def clean_display_text(text: str) -> str:
    """Full display cleanup: footers then CJK."""
    return strip_cjk(strip_site_footer(text or ""))

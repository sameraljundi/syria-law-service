"""Lightweight law text extraction and article chunking (no torch/qdrant)."""
from __future__ import annotations

import os
import re
import unicodedata

SUPPORTED_EXTS = [".txt", ".html", ".htm", ".pdf", ".rtf"]
MIN_ARTICLES = 3
FALLBACK_CHUNK_CHARS = 1200
FALLBACK_OVERLAP = 150

_BIDI_CHARS = re.compile(
    r"[\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069]"
)
_DIGIT_MAP = {ord(c): str(i % 10) for i, c in enumerate(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
)}
_AR_ARTICLE_KW = re.compile(r"(?:املادة|(?:ال)?مادة)")
_AR_PAREN_BEFORE_KW = re.compile(
    r"\)(\d{1,3})\(\s*(?:املادة|(?:ال)?مادة)\b"
)
_AR_PAREN_STD_BEFORE_KW = re.compile(
    r"\((\d{1,3})\)\s*(?:املادة|(?:ال)?مادة)\b"
)
_NUM_AFTER = re.compile(r"^\s*[\(\[\.\-–:]?\s*(\d{1,3})[\)\]\.\-–:]?\s*(?:[\.\-–:]|$|\s)")
_NUM_BEFORE = re.compile(r"(\d{1,3})\s*[\)\]\.\-–:]?\s*$")
_MAX_ARTICLE_NUM = 500


def _strip_bidi(text: str) -> str:
    return _BIDI_CHARS.sub("", text)


def _normalize_ar(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _strip_bidi(text)
    text = text.replace("\u0640", "")
    text = text.translate(_DIGIT_MAP)
    return text


def _strip_rtf(text: str) -> str:
    text = re.sub(r"\{[^{}]*\}", "", text)
    text = re.sub(r"\\[a-zA-Z]+\-?\d*\s?", " ", text)
    text = re.sub(r"[\\{}]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_html(text: str) -> str:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup(["script", "style", "head", "nav", "footer"]):
            tag.decompose()
        return soup.get_text(separator="\n")
    except Exception:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"[ \t]+", " ", text)


def resolve_source(base_path: str) -> str | None:
    if not base_path:
        return None
    candidates = [base_path]
    if not os.path.isabs(base_path):
        candidates.append(os.path.join("/app", base_path))
    for path in candidates:
        if os.path.isfile(path):
            return path
        root, ext = os.path.splitext(path)
        if ext and os.path.isfile(root + ext):
            return root + ext
        for candidate_ext in SUPPORTED_EXTS:
            if os.path.isfile(root + candidate_ext):
                return root + candidate_ext
    return None


def en_translated_json_path(source_path: str) -> str:
    root, _ext = os.path.splitext(source_path)
    return f"{root}_en_translated.json"


def read_file(filepath: str) -> str:
    ext = os.path.splitext(filepath)[1].lower()
    try:
        if ext == ".pdf":
            import fitz  # PyMuPDF
            doc = fitz.open(filepath)
            return _normalize_ar("\n".join(page.get_text("text") for page in doc))
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read()
        if ext in (".html", ".htm"):
            return _normalize_ar(_strip_html(raw))
        if ext == ".rtf":
            return _normalize_ar(_strip_rtf(raw))
        return _normalize_ar(raw)
    except Exception as e:
        print(f"  [WARN] Could not read {filepath}: {e}")
        return ""


def _valid_article_number(num: str) -> bool:
    try:
        n = int(num)
    except ValueError:
        return False
    return 1 <= n <= _MAX_ARTICLE_NUM


def _collect_ar_article_boundaries(text: str) -> list[tuple[str, int]]:
    boundaries: list[tuple[str, int]] = []
    covered: set[int] = set()

    def _add(num: str, pos: int) -> None:
        if not _valid_article_number(num):
            return
        if pos in covered:
            return
        covered.add(pos)
        boundaries.append((num, pos))

    for m in _AR_PAREN_BEFORE_KW.finditer(text):
        _add(m.group(1), m.start())
    for m in _AR_PAREN_STD_BEFORE_KW.finditer(text):
        _add(m.group(1), m.start())
    for m in _AR_ARTICLE_KW.finditer(text):
        pos = m.start()
        if any(abs(pos - p) <= 20 for p in covered):
            continue
        after = text[m.end(): m.end() + 12]
        before = text[max(0, m.start() - 12): m.start()]
        num = None
        am = _NUM_AFTER.match(after)
        if am:
            num = am.group(1)
        else:
            bm = _NUM_BEFORE.search(before)
            if bm:
                num = bm.group(1)
        if num:
            _add(num, pos)
    boundaries.sort(key=lambda x: x[1])
    return boundaries


def _chunk_arabic(text: str) -> dict:
    boundaries = _collect_ar_article_boundaries(text)
    chunks = {}
    for idx, (num, start) in enumerate(boundaries):
        end = boundaries[idx + 1][1] if idx + 1 < len(boundaries) else len(text)
        body = text[start:end].strip()
        chunks[num] = f"المادة {num}:\n{body}"
    return chunks


def chunk_by_article(text: str, language: str) -> dict:
    if language == "ar":
        return _chunk_arabic(_normalize_ar(text))
    chunks = {}
    split_pattern = r"(Article\s+\d+|Section\s+\d+)"
    parts = re.split(split_pattern, text)
    for i in range(1, len(parts), 2):
        art_key = parts[i].strip()
        art_text = parts[i + 1].strip() if i + 1 < len(parts) else ""
        num_match = re.search(r"\d+", art_key)
        if num_match:
            chunks[num_match.group()] = f"{art_key}: {art_text}"
    return chunks


def chunk_fixed_size(text: str) -> dict:
    text = re.sub(r"\s+", " ", text).strip()
    chunks = {}
    if not text:
        return chunks
    step = FALLBACK_CHUNK_CHARS - FALLBACK_OVERLAP
    idx = 0
    for start in range(0, len(text), step):
        piece = text[start : start + FALLBACK_CHUNK_CHARS].strip()
        if piece:
            idx += 1
            chunks[f"chunk-{idx}"] = piece
    return chunks

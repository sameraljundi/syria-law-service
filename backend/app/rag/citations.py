# backend/app/rag/citations.py
"""Strip article citations that are not backed by retrieved chunks."""

import re

from app.agents.utils import compact_law_label

_ART_EN = re.compile(
    r"\b(?:Art(?:icle)?\.?\s*|art\.?\s*)(\d+)\b",
    re.IGNORECASE,
)
_ART_AR = re.compile(r"(?:\(\s*)?(?:المادة|م\.?)\s*(\d+)")
_ART_EN_PAREN = re.compile(r"\(\s*[^)]*?(?:Art\.?\s*|Article\s*)(\d+)[^)]*\)", re.IGNORECASE)
_PLACEHOLDER_EN = re.compile(r"english translation pending", re.I)
_STOP = frozenset(
    "the and for with from this that law article under syrian legislation according".split()
)


def _normalize_art(num: str) -> str:
    return str(num).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def allowed_articles(results: list) -> set[str]:
    allowed: set[str] = set()
    for hit in results:
        art = str(hit.get("payload", {}).get("article_number") or "")
        if not art or art == "overview" or art.startswith("chunk-"):
            continue
        if re.match(r"^[\d\u0660-\u0669]+$", art):
            allowed.add(_normalize_art(art))
    return allowed


def has_statutory_articles(results: list) -> bool:
    return bool(allowed_articles(results))


def _chunk_body(payload: dict) -> str:
    ar = (payload.get("text_arabic") or "").strip()
    en = (payload.get("text_english") or "").strip()
    if en and not _PLACEHOLDER_EN.search(en):
        return f"{ar}\n{en}".strip()
    return ar


def _law_label(payload: dict, lang: str = "en") -> str:
    return compact_law_label(payload, lang)


def _significant_tokens(text: str) -> set[str]:
    return {
        w
        for w in re.findall(r"[\w\u0600-\u06FF]{3,}", text.lower())
        if w not in _STOP and not w.isdigit()
    }


def _digits(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def _claim_grounded_in(claim: str, source: str) -> bool:
    if not source.strip():
        return False
    claim_digits = _digits(claim)
    if claim_digits and claim_digits & _digits(source):
        return True
    claim_tokens = _significant_tokens(claim)
    if not claim_tokens:
        return False
    source_tokens = _significant_tokens(source)
    return len(claim_tokens & source_tokens) >= 2


def _replace_citation(line: str, match: re.Match, replacement: str) -> str:
    start, end = match.span()
    return line[:start] + replacement + line[end:]


def _ground_article_citations(text: str, results: list, lang: str) -> str:
    """Drop or retarget Art./المادة cites when the cited chunk does not support the claim."""
    chunks: dict[str, str] = {}
    overview_body = ""
    overview_label = ""
    for hit in results:
        p = hit.get("payload", {})
        art = str(p.get("article_number") or "")
        body = _chunk_body(p)
        if art == "overview":
            overview_body = body
            overview_label = _law_label(p, lang) + (" (overview)" if lang == "en" else " — ملخص")
        elif re.match(r"^[\d\u0660-\u0669]+$", art):
            chunks[_normalize_art(art)] = body

    if not chunks:
        return text

    patterns = (_ART_AR, _ART_EN) if lang == "ar" else (_ART_EN, _ART_AR)
    lines = text.split("\n")
    grounded_lines = []
    for line in lines:
        updated = line
        for pattern in patterns:
            for match in list(pattern.finditer(updated)):
                art = _normalize_art(match.group(1))
                chunk = chunks.get(art, "")
                if _claim_grounded_in(updated, chunk):
                    continue
                retarget = next(
                    (a for a, body in chunks.items() if a != art and _claim_grounded_in(updated, body)),
                    None,
                )
                if retarget:
                    repl = f"Article {retarget}" if lang == "en" else f"المادة {retarget}"
                    updated = _replace_citation(updated, match, repl)
                elif overview_body and _claim_grounded_in(updated, overview_body):
                    repl = overview_label if lang == "en" else overview_label
                    updated = _replace_citation(updated, match, repl)
                else:
                    updated = _replace_citation(updated, match, "")
        grounded_lines.append(updated)
    return "\n".join(grounded_lines)


def sanitize_article_citations(text: str, results: list, lang: str) -> str:
    """Remove Art./المادة N when N was not in retrieved payloads or does not support the claim."""
    allowed = allowed_articles(results)

    cleaned = text
    for pattern in (_ART_EN_PAREN, _ART_EN, _ART_AR):
        cleaned = pattern.sub(
            lambda m: m.group(0) if _normalize_art(m.group(1)) in allowed else "",
            cleaned,
        )

    cleaned = _ground_article_citations(cleaned, results, lang)

    if not has_statutory_articles(results) and cleaned.strip():
        note = (
            "\n\n_ملاحظة: لم تتضمن النصوص المسترجعة مواداً مرقّمة؛ الاستشهادات أعلاه على مستوى القانون/الملخص._"
            if lang == "ar"
            else "\n\n_Note: Retrieved text has no numbered articles; citations are at law/overview level only._"
        )
        if note.strip() not in cleaned:
            cleaned += note
    return cleaned

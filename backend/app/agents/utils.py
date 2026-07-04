# backend/app/agents/utils.py
import re
from langchain_core.messages import SystemMessage

def get_persona_messages(messages):
    """
    Ensures every LLM interaction starts with our Investor Persona instructions.
    """
    persona = SystemMessage(content=(
        "You are an elite Investment Advisor for a sophisticated Investor. "
        "Your tone is strategic, direct, and data-driven. "
        "Drop all paralegal, tax accountant, or bureaucratic jargon. "
        "Focus exclusively on capital mobility, ROI, and risk management. "
        "If the investor asks a question, provide actionable intelligence, not procedural fluff."
    ))
    
    # Ensure we don't duplicate system messages if they already exist
    if not any(isinstance(m, SystemMessage) for m in messages):
        return [persona] + messages
    return messages


def memory_preamble(memory_context: str) -> str:
    """
    Renders retrieved long-term memories as a system-prompt fragment.
    Returns an empty string when there is nothing to inject.
    """
    if not memory_context:
        return ""
    return (
        "\n\nKnown context about this user from previous interactions:\n"
        f"{memory_context}\n"
        "Use this context only when relevant to the current question.\n"
    )


def compact_law_label(payload: dict, lang: str = "en") -> str:
    """Short stable law name for citations (avoids duplicating num/year in long title_ar)."""
    num = str(payload.get("law_number") or "").strip()
    year = str(payload.get("year") or "").strip()
    doc_id = (payload.get("document_id") or "").upper()
    kind = (payload.get("instrument_type") or "").lower()

    if lang == "ar":
        if ("DECREE" in doc_id or "decree" in kind) and num and year:
            return f"المرسوم التشريعي رقم {num} لعام {year}"
        if num and year:
            return f"القانون رقم {num} لعام {year}"
        return (payload.get("title_ar") or payload.get("title_en") or doc_id).strip()

    if num and year:
        if "DECREE" in doc_id or "decree" in kind:
            return f"Legislative Decree {num}/{year}"
        return f"Law {num}/{year}"
    return (payload.get("title_en") or payload.get("title_ar") or doc_id).strip()


def provision_citation(payload: dict, lang: str = "en") -> str:
    """Human-readable citation, localized."""
    ref = compact_law_label(payload, lang)
    art = str(payload.get("article_number") or "").strip()
    if art == "overview":
        return f"{ref} (overview)" if lang == "en" else f"{ref} (ملخص)"
    if art and re.match(r"^[\d\u0660-\u0669]+$", art):
        art_n = art.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        if lang == "ar":
            return f"{ref}، المادة {art_n}"
        return f"{ref}, Art. {art_n}"
    return ref


def normalize_law_references(text: str, results: list, lang: str) -> str:
    """Fix LLM-truncated Arabic law names and English Art. in Arabic answers."""
    if not text or not results:
        return text

    primary = results[0].get("payload", {})
    label = compact_law_label(primary, lang)
    base = label.split("،")[0].strip()

    if lang == "ar":
        year = str(primary.get("year") or "").strip()
        if year:
            text = re.sub(r"(\d+)\s*لعا\b(?!\w)", rf"\1 لعام {year}", text)
        text = re.sub(
            r"المرسوم التشريعي\s+(?:\d+\s*)?(?:رقم\s*)?ر?ق?\s*لع(?:ا|ام)(?:\s*\d{0,4})?",
            base,
            text,
        )
        text = re.sub(r"رق\s*لعا\b", base, text)
        text = re.sub(r"\[([^\]]*?)Art\.\s*(\d+)\]", r"[\1المادة \2]", text)
        text = re.sub(r"\bArt\.\s*(\d+)\b", r"المادة \1", text)

    return text


def _format_amended_by(amended_by) -> str:
    """amended_by may be a list of canonical_ids or readable refs; render compactly."""
    if not amended_by:
        return ""
    if isinstance(amended_by, str):
        amended_by = [amended_by]
    pretty = []
    for ref in amended_by:
        # Turn 'SYR_LAW_29_2011_COMPANIES' → 'Law 29/2011' when it matches the pattern
        m = re.search(r"LAW_(\d+)_(\d{4})", str(ref).upper())
        if m:
            pretty.append(f"Law {m.group(1)}/{m.group(2)}")
        else:
            pretty.append(str(ref))
    return ", ".join(pretty)


def amendment_banner(payload: dict, lang: str = "en") -> str:
    """
    Deterministic amendment/effective-date warning for a retrieved provision.
    Returns an empty string for clean, unamended in-force text.
    """
    status = (payload.get("status") or "in_force").lower()
    amended_by = _format_amended_by(payload.get("amended_by"))
    effective = payload.get("effective_date")
    custom_note = payload.get("amendment_note")

    if status in ("in_force", "") and not amended_by and not custom_note:
        # Still surface an effective date when present
        if effective:
            return (f"🗓️ نافذ اعتباراً من {effective}." if lang == "ar"
                    else f"🗓️ Effective from {effective}.")
        return ""

    parts = []
    if status == "amended" or amended_by:
        if lang == "ar":
            note = "⚠️ تم تعديل هذا النص"
            if amended_by:
                note += f" بموجب {amended_by}"
            parts.append(note + ".")
        else:
            note = "⚠️ This provision has been amended"
            if amended_by:
                note += f" by {amended_by}"
            parts.append(note + ".")
    elif status == "repealed":
        parts.append("⛔ تم إلغاء هذا النص." if lang == "ar" else "⛔ This provision has been repealed.")

    if effective:
        parts.append((f"🗓️ تاريخ النفاذ: {effective}." if lang == "ar"
                      else f"🗓️ Effective date: {effective}."))
    if custom_note:
        parts.append(str(custom_note))
    return " ".join(parts)


_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_CJK_RE = re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF\uF900-\uFAFF]")
# Qwen sometimes appends a Chinese "translation" after Arabic — strip from here.
_CJK_LEAK_MARKERS = (
    "不得使用上述格式",
    "以下是中文回答",
    "中文回答",
)


def resolve_user_lang(query: str, accept_language: str = "en") -> str:
    """Prefer Arabic when the query is written in Arabic script."""
    if _ARABIC_RE.search(query or ""):
        return "ar"
    if "ar" in (accept_language or "").lower():
        return "ar"
    return "en"


def sanitize_output_language(text: str, lang: str) -> str:
    """Remove CJK leakage from Qwen when the user expects Arabic or English only."""
    if not text:
        return text

    # Qwen often glues Chinese units onto Arabic (e.g. 140平方米) — normalize first.
    text = re.sub(r"(\d+)\s*平方米", r"\1 م²", text)
    text = re.sub(r"(\d+)\s*米(?!²)", r"\1 م", text)

    for marker in _CJK_LEAK_MARKERS:
        idx = text.find(marker)
        if idx >= 0:
            text = text[:idx].rstrip()

    cut_at = None
    if lang in ("ar", "en"):
        m = _CJK_RE.search(text)
        if m:
            cut_at = m.start()
            text = text[:cut_at].rstrip(" ,.;:\n-—")

    if cut_at is not None and text:
        # Prefer ending at the last complete sentence rather than a mid-clause chop.
        best = -1
        for sep in ("。", ".", "؟", "?", "!", ":", "؛", "\n"):
            pos = text.rfind(sep)
            if pos > best:
                best = pos
        if best > max(20, len(text) // 4):
            text = text[: best + 1].strip()

    return text.strip()
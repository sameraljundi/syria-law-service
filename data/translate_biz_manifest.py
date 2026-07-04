#!/usr/bin/env python3
"""Translate business guide chunk text from English to Arabic via local Ollama.

Do NOT use qwen2.5:7b for Arabic fields — it frequently emits Chinese (CJK) into
keywords_ar / text_ar / summaries (seen in production manifests).

Recommended models (pick one installed in Ollama):
  OLLAMA_MODEL=aya:8b
  OLLAMA_MODEL=aya-expanse:8b
  OLLAMA_MODEL=hf.co/Omartificial-Intelligence-Space/ALLaM-7B-Instruct-preview-Q4_K_M-GGUF:Q4_K_M

Example:
  OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
  # force re-translate sections that still lack clean Arabic:
  FORCE_RETRANSLATE=1 OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

# --- CONFIGURATION ---
SCRIPT_DIR = Path(__file__).resolve().parent
INPUT_FILE = Path(os.getenv("INPUT_FILE", SCRIPT_DIR / "business_guides_master.json"))
OUTPUT_FILE = Path(os.getenv("OUTPUT_FILE", SCRIPT_DIR / "business_guides_master.json"))
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
# Prefer Arabic-capable models. Override with OLLAMA_MODEL.
MODEL_NAME = os.getenv("OLLAMA_MODEL", "aya:8b")
TRANSLATE_LIMIT = int(os.getenv("TRANSLATE_LIMIT", "0"))  # 0 = no limit
FORCE_RETRANSLATE = os.getenv("FORCE_RETRANSLATE", "0").lower() in ("1", "true", "yes")
MAX_RETRIES = int(os.getenv("TRANSLATE_RETRIES", "2"))

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")

SYSTEM_PROMPT = """
You are an expert legal and business translator specializing in Syrian regulatory frameworks.
Your task is to translate the provided English text, summary, title, and keywords into Modern Standard Arabic.

CRITICAL INSTRUCTIONS:
1. Maintain all Markdown formatting, legal layout structures, numbers, and bullet points.
2. Ensure accurate institutional terminology (e.g., Syrian Investment Authority, Law No. 18 of 2021).
3. You MUST output ONLY a valid JSON object matching the exact structure requested. No conversational text.
4. Output Arabic script ONLY. NEVER use Chinese, Japanese, Korean, or any CJK characters.
5. If you are unsure of a term, keep the English proper noun — do not switch languages.
"""


BODY_SYSTEM_PROMPT = """
You are an expert legal and business translator for Syrian regulatory guides.
Translate English to Modern Standard Arabic only.
Output ONLY the Arabic translation — no JSON, no markdown fences, no commentary.
NEVER output Chinese, Japanese, Korean, or any CJK characters.
"""


def _has_cjk(text: str) -> bool:
    return bool(text and CJK_RE.search(text))


def _meta_has_cjk(meta: dict) -> bool:
    if _has_cjk(str(meta.get("chunk_title_ar") or "")):
        return True
    if _has_cjk(str(meta.get("summary_ar") or "")):
        return True
    for kw in meta.get("keywords_ar") or []:
        if _has_cjk(str(kw)):
            return True
    return False


def _section_needs_translation(section: dict) -> bool:
    """Translate empty Arabic fields, or re-translate CJK-contaminated ones."""
    text_en = (section.get("text_en") or "").strip()
    if not text_en:
        return False
    text_ar = (section.get("text_ar") or "").strip()
    if FORCE_RETRANSLATE:
        return True
    if not text_ar:
        return True
    # Re-do sections polluted by prior qwen/Chinese bleed.
    for key in ("text_ar", "chunk_summary_ar", "chunk_title_ar"):
        if _has_cjk(str(section.get(key) or "")):
            return True
    for kw in section.get("keywords_ar") or []:
        if _has_cjk(str(kw)):
            return True
    return False


def _ollama_generate(prompt: str, *, json_format: bool = True, system: str | None = None) -> str:
    payload: dict = {
        "model": MODEL_NAME,
        "prompt": prompt,
        "system": system or SYSTEM_PROMPT,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 8192},
    }
    if json_format:
        payload["format"] = "json"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("response", "")


def translate_metadata(title_en: str, summary_en: str, keywords_en: list) -> dict | None:
    user_prompt = f"""
Translate TITLE_EN, SUMMARY_EN, and KEYWORDS_EN into Modern Standard Arabic only.

TITLE_EN:
{title_en}

SUMMARY_EN:
{summary_en}

KEYWORDS_EN:
{json.dumps(keywords_en)}

Return JSON with exactly: "chunk_title_ar", "summary_ar", "keywords_ar".
Use Arabic script only — never Chinese or other CJK characters.
"""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            meta = json.loads(_ollama_generate(user_prompt, json_format=True))
            if not isinstance(meta, dict):
                raise ValueError("metadata is not an object")
            if _meta_has_cjk(meta):
                print(f"  [!] Metadata contains CJK (attempt {attempt}/{MAX_RETRIES}) — retrying")
                continue
            return meta
        except (urllib.error.URLError, json.JSONDecodeError, KeyError, TimeoutError, ValueError) as e:
            print(f"\n[!] Metadata translation failed (attempt {attempt}): {e}")
    return None


def _strip_model_wrappers(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, str):
                return obj
            for key in ("text_ar", "translation", "arabic", "content"):
                if isinstance(obj.get(key), str):
                    return obj[key]
            for val in obj.values():
                if isinstance(val, str) and len(val) > 20:
                    return val
        except json.JSONDecodeError:
            pass
    return text


def _chunk_text(text: str, size: int = 600) -> list[str]:
    if len(text) <= size:
        return [text]
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for word in words:
        extra = len(word) + (1 if current else 0)
        if length + extra > size and current:
            chunks.append(" ".join(current))
            current, length = [], 0
        current.append(word)
        length += len(word) + (1 if len(current) > 1 else 0)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _translate_body_part(text_en: str) -> str:
    user_prompt = f"""Translate this English business guide excerpt to Modern Standard Arabic only.
Preserve numbers, section numbering, and bullet structure.
Never use Chinese or any CJK characters.

{text_en}
"""
    return _strip_model_wrappers(
        _ollama_generate(user_prompt, json_format=False, system=BODY_SYSTEM_PROMPT)
    ).strip()


def translate_body(text_en: str) -> str | None:
    try:
        parts: list[str] = []
        for part in _chunk_text(text_en):
            translated = None
            for attempt in range(1, MAX_RETRIES + 1):
                candidate = _translate_body_part(part)
                if not candidate:
                    continue
                if _has_cjk(candidate):
                    print(f"  [!] Body part contains CJK (attempt {attempt}/{MAX_RETRIES}) — retrying")
                    continue
                translated = candidate
                break
            if not translated:
                return None
            parts.append(translated)
        return "\n".join(parts) if parts else None
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"\n[!] Body translation failed. Error: {e}")
        return None


def translate_content(
    text_en: str,
    summary_en: str,
    title_en: str,
    keywords_en: list,
) -> dict | None:
    meta = translate_metadata(title_en, summary_en, keywords_en)
    if not meta:
        return None
    text_ar = translate_body(text_en)
    if not text_ar:
        return None
    return {
        "chunk_title_ar": meta.get("chunk_title_ar", ""),
        "summary_ar": meta.get("summary_ar", ""),
        "keywords_ar": meta.get("keywords_ar", []),
        "text_ar": text_ar,
    }


def _iter_chunks(manifest: dict):
    for doc in manifest.get("documents", []):
        doc_id = doc.get("doc_id", "Unknown")
        for section in doc.get("sections", []):
            yield doc, doc_id, section


def main() -> None:
    print(f"Loading {INPUT_FILE}...")
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    if "qwen" in MODEL_NAME.lower() and "aya" not in MODEL_NAME.lower():
        print(
            f"[warn] MODEL={MODEL_NAME} often emits Chinese into Arabic fields.\n"
            "       Prefer: OLLAMA_MODEL=aya:8b  or your ALLaM tag.\n"
        )

    pending = [
        (doc, doc_id, section)
        for doc, doc_id, section in _iter_chunks(manifest)
        if _section_needs_translation(section)
    ]
    total = len(pending)

    print(f"Found {total} section chunks to translate using {MODEL_NAME} at {OLLAMA_URL}")
    if FORCE_RETRANSLATE:
        print("(FORCE_RETRANSLATE=1 — redoing all sections with text_en)\n")
    else:
        print("(includes empty Arabic and any CJK-contaminated Arabic fields)\n")
    if total == 0:
        print("Nothing to do — all sections already have clean text_ar.")
        return

    for index, (doc, doc_id, section) in enumerate(pending, start=1):
        if TRANSLATE_LIMIT and index > TRANSLATE_LIMIT:
            print(f"\nStopped after TRANSLATE_LIMIT={TRANSLATE_LIMIT}")
            break
        chunk_id = section.get("chunk_id", "unknown")
        print(f"Processing chunk {index}/{total} | {doc_id} | {chunk_id}")

        start_time = time.time()
        translated = translate_content(
            text_en=section.get("text_en", ""),
            summary_en=section.get("chunk_summary_en", ""),
            title_en=section.get("chunk_title_en", ""),
            keywords_en=section.get("keywords_en", []),
        )

        if not translated:
            continue

        section["chunk_title_ar"] = translated.get("chunk_title_ar", "")
        section["text_ar"] = translated.get("text_ar", "")
        section["chunk_summary_ar"] = translated.get("summary_ar", "")
        if translated.get("keywords_ar"):
            section["keywords_ar"] = translated.get("keywords_ar", [])

        elapsed = time.time() - start_time
        print(f"  -> Translated in {elapsed:.2f}s")

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"\nTranslation pipeline complete. Wrote {OUTPUT_FILE}")
    print("\nNext step — ingest into Qdrant (from repo root or data/):")
    print("  python ingestion/business_guides_ingest.py")
    print("  python ../ingestion/business_guides_ingest.py   # if cwd is data/")


if __name__ == "__main__":
    main()

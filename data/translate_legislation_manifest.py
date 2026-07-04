#!/usr/bin/env python3
"""Translate legislation metadata from Arabic to English via local Ollama.

Fills paired-language gaps in data/legislation_master.json:
  - Document: title_en, summary_en (from title_ar / summary_ar)
  - Article:  article_summary_en, keywords_en (from article_summary_ar / keywords_ar)

Uses qwen3:14b or llama3.1:8b for formal Syrian legal English.

Usage:
  python data/translate_legislation_manifest.py --limit 5
  OLLAMA_MODEL=llama3.1:8b python data/translate_legislation_manifest.py --articles-only --limit 20
  python data/translate_legislation_manifest.py --doc-id SYR_LAW_148_1949
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

# --- CONFIGURATION ---
SCRIPT_DIR = Path(__file__).resolve().parent
INPUT_FILE = Path(os.getenv("INPUT_FILE", SCRIPT_DIR / "legislation_master.json"))
OUTPUT_FILE = Path(os.getenv("OUTPUT_FILE", SCRIPT_DIR / "legislation_master.json"))
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
ALLOWED_MODELS = ("qwen3:14b", "llama3.1:8b")
MODEL_NAME = os.getenv("OLLAMA_MODEL", "qwen3:14b")

DOC_SYSTEM_PROMPT = """
You are an expert Syrian legal translator. Translate Arabic legislation catalog metadata into formal English legal language.

Rules:
1. Preserve law numbers, decree numbers, years, and article references exactly (Western digits, e.g. 148/1949).
2. Use standard Syrian / civil-law English terminology (e.g. Legislative Decree, Civil Code, Court of Cassation).
3. title_en: concise official-style English title for the instrument.
4. summary_en: 1-3 sentences describing scope/subject matter (not a verbatim title repeat).
5. Output ONLY valid JSON with the exact keys requested. No markdown fences or commentary.
"""

ARTICLE_SYSTEM_PROMPT = """
You are an expert Syrian legal translator. Translate Arabic article-level metadata into formal English legal language.

Rules:
1. Preserve law/article numbers and proper nouns exactly.
2. article_summary_en: faithful 1-2 sentence summary of the Arabic text.
3. keywords_en: 3-5 English legal keywords matching the Arabic keywords' meaning.
4. Output ONLY valid JSON with the exact keys requested. No markdown fences or commentary.
"""


def _validate_model() -> None:
    if MODEL_NAME not in ALLOWED_MODELS:
        allowed = ", ".join(ALLOWED_MODELS)
        raise SystemExit(
            f"OLLAMA_MODEL must be one of: {allowed}. Got {MODEL_NAME!r}. "
            f"Example: OLLAMA_MODEL=qwen3:14b python {Path(__file__).name}"
        )


def _ollama_generate(prompt: str, *, system: str, json_format: bool | None = None) -> str:
    # qwen3:14b returns {} with Ollama format=json; llama3.1:8b handles it well.
    if json_format is None:
        json_format = MODEL_NAME == "llama3.1:8b"
    payload: dict[str, Any] = {
        "model": MODEL_NAME,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 4096},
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


def _parse_json_response(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text or text == "{}":
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) and obj else None
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
            return obj if isinstance(obj, dict) and obj else None
        except json.JSONDecodeError:
            return None


def translate_document_fields(
    *,
    title_ar: str,
    summary_ar: str,
    need_title: bool,
    need_summary: bool,
    reference: str = "",
) -> dict[str, Any] | None:
    keys = []
    if need_title:
        keys.append('"title_en"')
    if need_summary:
        keys.append('"summary_en"')
    if not keys:
        return {}

    user_prompt = f"""
Translate the Arabic legislation metadata below into English.
Return JSON with exactly these keys: {", ".join(keys)}.

REFERENCE (context, do not translate literally unless needed):
{reference or "N/A"}

TITLE_AR:
{title_ar}

SUMMARY_AR:
{summary_ar}
"""
    try:
        raw = _ollama_generate(user_prompt, system=DOC_SYSTEM_PROMPT)
        parsed = _parse_json_response(raw)
        if not parsed:
            print(f"\n[!] Empty/invalid document JSON from model (first 120 chars): {raw[:120]!r}")
        return parsed
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"\n[!] Document translation failed: {e}")
        return None


def translate_article_fields(
    *,
    article_summary_ar: str,
    keywords_ar: list[str],
    law_title_ar: str,
    article_number: str,
    need_summary: bool,
    need_keywords: bool,
) -> dict[str, Any] | None:
    keys = []
    if need_summary:
        keys.append('"article_summary_en"')
    if need_keywords:
        keys.append('"keywords_en" (array of strings)')
    if not keys:
        return {}

    user_prompt = f"""
Translate article metadata from Arabic to English.
Law: {law_title_ar}
Article number: {article_number}
Return JSON with exactly these keys: {", ".join(keys)}.

ARTICLE_SUMMARY_AR:
{article_summary_ar}

KEYWORDS_AR:
{json.dumps(keywords_ar, ensure_ascii=False)}
"""
    try:
        raw = _ollama_generate(user_prompt, system=ARTICLE_SYSTEM_PROMPT)
        parsed = _parse_json_response(raw)
        if not parsed:
            print(f"\n[!] Empty/invalid article JSON from model (first 120 chars): {raw[:120]!r}")
        return parsed
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"\n[!] Article translation failed: {e}")
        return None


def _needs_doc_title(doc: dict) -> bool:
    return bool((doc.get("title_ar") or "").strip()) and not (doc.get("title_en") or "").strip()


def _needs_doc_summary(doc: dict) -> bool:
    summary_ar = (doc.get("summary_ar") or "").strip()
    summary_en = (doc.get("summary_en") or "").strip()
    return bool(summary_ar) and not summary_en


def _needs_article_summary(article: dict) -> bool:
    return bool((article.get("article_summary_ar") or "").strip()) and not (
        article.get("article_summary_en") or ""
    ).strip()


def _needs_article_keywords(article: dict) -> bool:
    kws = article.get("keywords_ar") or []
    existing = article.get("keywords_en")
    return bool(kws) and not existing


def _iter_documents(manifest: dict) -> Iterator[dict]:
    for doc in manifest.get("documents", []):
        if isinstance(doc, dict):
            yield doc


def _iter_articles(doc: dict) -> Iterator[tuple[str, dict]]:
    articles = doc.get("articles") or {}
    if not isinstance(articles, dict):
        return
    for art_num, article in articles.items():
        if isinstance(article, dict):
            yield str(art_num), article


def _save_manifest(manifest: dict, path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def _count_pending(manifest: dict, *, docs: bool, articles: bool, doc_id: str | None) -> tuple[int, int]:
    doc_count = 0
    art_count = 0
    for doc in _iter_documents(manifest):
        if doc_id and doc.get("canonical_id") != doc_id:
            continue
        if docs and (_needs_doc_title(doc) or _needs_doc_summary(doc)):
            doc_count += 1
        if articles:
            for _, article in _iter_articles(doc):
                if _needs_article_summary(article) or _needs_article_keywords(article):
                    art_count += 1
    return doc_count, art_count


def run_documents(
    manifest: dict,
    *,
    limit: int,
    force: bool,
    doc_id: str | None,
) -> int:
    processed = 0
    for doc in _iter_documents(manifest):
        if doc_id and doc.get("canonical_id") != doc_id:
            continue

        need_title = force or _needs_doc_title(doc)
        need_summary = force or _needs_doc_summary(doc)
        if force:
            need_title = bool((doc.get("title_ar") or "").strip())
            need_summary = bool((doc.get("summary_ar") or "").strip())
        if not need_title and not need_summary:
            continue

        if limit and processed >= limit:
            break

        cid = doc.get("canonical_id", "unknown")
        print(f"Document {processed + 1} | {cid}")
        t0 = time.time()

        translated = translate_document_fields(
            title_ar=doc.get("title_ar", ""),
            summary_ar=doc.get("summary_ar", ""),
            need_title=need_title,
            need_summary=need_summary,
            reference=doc.get("reference", "") or f"{doc.get('law_number')}/{doc.get('year')}",
        )
        if not translated:
            continue

        if need_title and translated.get("title_en"):
            doc["title_en"] = str(translated["title_en"]).strip()
        if need_summary and translated.get("summary_en"):
            doc["summary_en"] = str(translated["summary_en"]).strip()
        elif (
            need_summary
            and not (doc.get("summary_en") or "").strip()
            and (doc.get("summary_ar") or "").strip() == (doc.get("title_ar") or "").strip()
            and (doc.get("title_en") or "").strip()
        ):
            doc["summary_en"] = doc["title_en"]

        doc.setdefault("translation_meta", {})
        if isinstance(doc["translation_meta"], dict):
            doc["translation_meta"]["en_model"] = MODEL_NAME
            doc["translation_meta"]["en_translated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        print(f"  -> done in {time.time() - t0:.1f}s")
        _save_manifest(manifest, OUTPUT_FILE)
        processed += 1

    return processed


def run_articles(
    manifest: dict,
    *,
    limit: int,
    force: bool,
    doc_id: str | None,
) -> int:
    processed = 0
    for doc in _iter_documents(manifest):
        if doc_id and doc.get("canonical_id") != doc_id:
            continue
        cid = doc.get("canonical_id", "unknown")
        title_ar = doc.get("title_ar", "")

        for art_num, article in _iter_articles(doc):
            need_summary = force or _needs_article_summary(article)
            need_keywords = force or _needs_article_keywords(article)
            if force:
                need_summary = bool((article.get("article_summary_ar") or "").strip())
                need_keywords = bool(article.get("keywords_ar"))
            if not need_summary and not need_keywords:
                continue

            if limit and processed >= limit:
                return processed

            print(f"Article {processed + 1} | {cid} | art {art_num}")
            t0 = time.time()

            translated = translate_article_fields(
                article_summary_ar=article.get("article_summary_ar", ""),
                keywords_ar=article.get("keywords_ar") or [],
                law_title_ar=title_ar,
                article_number=art_num,
                need_summary=need_summary,
                need_keywords=need_keywords,
            )
            if not translated:
                continue

            if need_summary and translated.get("article_summary_en"):
                article["article_summary_en"] = str(translated["article_summary_en"]).strip()
            if need_keywords and translated.get("keywords_en"):
                kws = translated["keywords_en"]
                if isinstance(kws, list):
                    article["keywords_en"] = [str(k).strip() for k in kws if str(k).strip()]

            print(f"  -> done in {time.time() - t0:.1f}s")
            _save_manifest(manifest, OUTPUT_FILE)
            processed += 1

    return processed


def main() -> None:
    _validate_model()

    parser = argparse.ArgumentParser(description="Translate legislation_master.json AR → EN via Ollama")
    parser.add_argument("--docs-only", action="store_true", help="Translate document title_en / summary_en only")
    parser.add_argument("--articles-only", action="store_true", help="Translate article metadata only")
    parser.add_argument("--doc-id", default="", help="Single canonical_id filter (e.g. SYR_LAW_148_1949)")
    parser.add_argument("--limit", type=int, default=int(os.getenv("TRANSLATE_LIMIT", "0")), help="Max items per scope (0=all)")
    parser.add_argument("--force", action="store_true", help="Re-translate even when English fields exist")
    args = parser.parse_args()

    if args.docs_only and args.articles_only:
        parser.error("Use only one of --docs-only or --articles-only")

    translate_docs = not args.articles_only
    translate_articles = not args.docs_only
    doc_id = args.doc_id.strip() or None

    print(f"Loading {INPUT_FILE}...")
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    pending_docs, pending_articles = _count_pending(
        manifest, docs=translate_docs, articles=translate_articles, doc_id=doc_id
    )
    print(f"Model: {MODEL_NAME} @ {OLLAMA_URL}")
    print(f"Pending documents: {pending_docs} | Pending articles: {pending_articles}")

    if pending_docs == 0 and pending_articles == 0:
        print("Nothing to do — English paired fields already populated.")
        return

    doc_n = 0
    art_n = 0
    if translate_docs and pending_docs:
        print(f"\n--- Document metadata (limit={args.limit or 'none'}) ---")
        doc_n = run_documents(manifest, limit=args.limit, force=args.force, doc_id=doc_id)

    if translate_articles and pending_articles:
        print(f"\n--- Article metadata (limit={args.limit or 'none'}) ---")
        art_n = run_articles(manifest, limit=args.limit, force=args.force, doc_id=doc_id)

    print(f"\nTranslation complete. Documents={doc_n}, Articles={art_n}")
    print(f"Wrote {OUTPUT_FILE}")
    print("\nNext steps:")
    print("  1. python ingestion/etl_pipeline.py --incremental")
    print("  2. See data/REMINDER_AFTER_TRANSLATION.md (sync PG + re-enable pg_law_lookup)")


if __name__ == "__main__":
    main()

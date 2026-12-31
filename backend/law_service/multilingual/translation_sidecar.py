"""Decoupled hash-pinned unofficial translation overlay and glossary-guided query expansion.

Module A stays 100% Arabic and LLM-free. Non-Arabic views (`en`, `fr`, `kmr-Latn`) live in
this sidecar pinned strictly to `(law_id, article_number, article_sha256, target_lang, glossary_version)`
so any Arabic edit immediately invalidates cached translations.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

import yaml

ALLOWED_TARGET_LANGS: frozenset[str] = frozenset({"en", "fr", "kmr-Latn"})
FEDLEX_STYLE_DISCLAIMER = (
    "Unofficial translation for informational purposes only. "
    "Arabic is the sole official language of the Syrian Arab Republic; "
    "only the Arabic Official Gazette text has legal force."
)


@dataclass(frozen=True)
class TranslationRecord:
    law_id: str
    article_number: str
    article_sha256: str
    target_lang: str
    glossary_version: str
    translated_text: str
    translated_title: Optional[str] = None
    is_authoritative: bool = False
    authoritative_language: str = "ar"
    translation_match_status: str = "exact_hash_match"
    disclaimer: str = FEDLEX_STYLE_DISCLAIMER


class LegalGlossary:
    """Controlled 4-language terminology glossary loader and query-expansion helper."""

    def __init__(self, glossary_path: Path | str = "config/legal_glossary.yaml") -> None:
        data = yaml.safe_load(Path(glossary_path).read_text(encoding="utf-8"))
        self.version: str = str(data.get("version", "1.0"))
        self.disclaimer: str = str(data.get("disclaimer", FEDLEX_STYLE_DISCLAIMER))
        self.terms: list[dict[str, str]] = list(data.get("terms") or [])

    def expand_query_to_arabic(self, query: str, source_lang: str = "en") -> str:
        """Append matched Arabic statutory terms for `en`, `fr`, or `kmr-Latn` queries."""
        lang = source_lang.strip()
        if lang == "ar" or lang not in ALLOWED_TARGET_LANGS:
            return query
        q_cf = query.casefold()
        matched_ar: list[str] = []
        for entry in self.terms:
            src_term = (entry.get(lang) or "").strip()
            ar_term = (entry.get("ar") or "").strip()
            if src_term and ar_term and src_term.casefold() in q_cf:
                if ar_term not in matched_ar:
                    matched_ar.append(ar_term)
        if not matched_ar:
            return query
        return f"{query} {' '.join(matched_ar)}"


class HashPinnedTranslationSidecar:
    """In-memory / pluggable cache enforcing exact `article_sha256` matching."""

    def __init__(self, glossary_version: str = "1.0") -> None:
        self._glossary_version = glossary_version
        self._store: dict[tuple[str, str, str, str, str], TranslationRecord] = {}
        self._latest_by_article: dict[tuple[str, str, str], str] = {}

    def put(
        self,
        *,
        law_id: str,
        article_number: str,
        article_sha256: str,
        target_lang: str,
        translated_text: str,
        translated_title: Optional[str] = None,
    ) -> TranslationRecord:
        if target_lang not in ALLOWED_TARGET_LANGS:
            raise ValueError(
                f"Unsupported target_lang '{target_lang}'; expected one of {sorted(ALLOWED_TARGET_LANGS)}"
            )
        norm_hash = article_sha256.strip().lower()
        key = (law_id, article_number, norm_hash, target_lang, self._glossary_version)
        rec = TranslationRecord(
            law_id=law_id,
            article_number=article_number,
            article_sha256=norm_hash,
            target_lang=target_lang,
            glossary_version=self._glossary_version,
            translated_text=translated_text,
            translated_title=translated_title,
        )
        self._store[key] = rec
        self._latest_by_article[(law_id, article_number, target_lang)] = norm_hash
        return rec

    def get(
        self,
        *,
        law_id: str,
        article_number: str,
        current_article_sha256: str,
        target_lang: str,
    ) -> Mapping[str, object]:
        norm_hash = current_article_sha256.strip().lower()
        key = (law_id, article_number, norm_hash, target_lang, self._glossary_version)
        exact = self._store.get(key)
        if exact is not None:
            return {
                "law_id": exact.law_id,
                "article_number": exact.article_number,
                "article_sha256": exact.article_sha256,
                "target_lang": exact.target_lang,
                "glossary_version": exact.glossary_version,
                "translated_title": exact.translated_title,
                "translated_text": exact.translated_text,
                "is_authoritative": False,
                "authoritative_language": "ar",
                "translation_match_status": "exact_hash_match",
                "disclaimer": exact.disclaimer,
            }

        had_older = (law_id, article_number, target_lang) in self._latest_by_article
        return {
            "law_id": law_id,
            "article_number": article_number,
            "article_sha256": norm_hash,
            "target_lang": target_lang,
            "glossary_version": self._glossary_version,
            "translated_text": None,
            "is_authoritative": False,
            "authoritative_language": "ar",
            "translation_match_status": "stale_arabic_updated" if had_older else "not_available",
            "disclaimer": FEDLEX_STYLE_DISCLAIMER,
        }

#!/usr/bin/env python3
"""Translate Arabic articles of Syrian Investment Law 18/2021 to English using local LLM."""

import sys
import json
import os
import urllib.request
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fitz
from ingestion.etl_pipeline import chunk_by_article, _normalize_ar

pdf_path_ar = ROOT / "data" / "raw" / "The_Syrian Investment_Law_No_18_ar.pdf"
output_path = ROOT / "data" / "raw" / "The_Syrian Investment_Law_No_18_en_translated.json"

doc = fitz.open(pdf_path_ar)
text_ar = _normalize_ar("\n".join(page.get_text("text") for page in doc))
chunks_ar = chunk_by_article(text_ar, "ar")

print(f"Loaded {len(chunks_ar)} Arabic articles.")

base_url = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
model = os.getenv("LLM_MODEL", "qwen2.5:7b")

_SYSTEM = """You are a professional legal translator. Translate the given Arabic article of the Syrian Investment Law (Law 18 of 2021) into accurate, formal English.
Rules:
- Keep the article title formatted as "Article X:" (e.g. "Article 27:").
- Do NOT output any preamble, explanations, notes, or meta-talk. ONLY output the translated article text."""

translations = {}
if output_path.is_file():
    try:
        translations = json.loads(output_path.read_text(encoding="utf-8"))
        print(f"Loaded {len(translations)} existing translations.")
    except Exception:
        pass

for key in sorted(chunks_ar.keys(), key=int):
    if key in translations:
        continue
    print(f"Translating Article {key}...")
    ar_text = chunks_ar[key]
    
    payload = {
        "model": model,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": f"Translate this article to English:\n\n{ar_text}"},
        ],
    }
    
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120.0) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
            content = res_data["choices"][0]["message"]["content"].strip()
            translations[key] = content
            # Save progress incrementally
            output_path.write_text(json.dumps(translations, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"Failed to translate Article {key}: {e}")
        break

print(f"Translation completed. Total translated: {len(translations)}")

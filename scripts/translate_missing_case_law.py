#!/usr/bin/env python3
"""Translate missing Arabic case law principles using the local LLM.

Usage:
  python scripts/translate_missing_case_law.py
"""

import json
import os
import sys
from pathlib import Path

script_path = Path(__file__).resolve()
ROOT = script_path.parents[1]

# Handle path differences between local run and docker run
if (ROOT / "app" / "agents").exists():
    # We are inside the docker container where /app is actually backend
    DATA_DIR = ROOT / "data"
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
else:
    # We are running locally from the repo root
    DATA_DIR = ROOT / "data"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from app.agents.llm import get_llm
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

DEFAULT_MANIFEST = DATA_DIR / "case_law_manifest.json"
TRANSLATIONS_FILE = DATA_DIR / "translations.json"

prompt = PromptTemplate.from_template(
    """You are an expert Syrian legal translator.
Translate the following Syrian General Assembly of the Court of Cassation legal principle from English to formal Arabic legal language (الفصحى القانونية).
Maintain the exact legal meaning and structure.

CRITICAL: Output ONLY the formal Arabic translation. Do not include any english, do not include any introductions, do not include markdown blocks, just the raw Arabic text.

English Principle:
{principle}

Arabic Translation:"""
)

def main():
    if not DEFAULT_MANIFEST.exists():
        print(f"Manifest not found: {DEFAULT_MANIFEST}", file=sys.stderr)
        return 1

    manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    judgments = manifest.get("judgments", [])
    
    missing = [j for j in judgments if not (j.get("principle_ar") or "").strip()]
    print(f"Found {len(missing)} judgments missing principle_ar.")
    if not missing:
        print("Nothing to do.")
        return 0

    llm = get_llm(temperature=0.1)
    chain = prompt | llm | StrOutputParser()
    
    # Load existing translations to resume if interrupted
    translations = {}
    if TRANSLATIONS_FILE.exists():
        try:
            translations = json.loads(TRANSLATIONS_FILE.read_text(encoding="utf-8"))
            print(f"Loaded {len(translations)} existing translations.")
        except Exception:
            pass

    to_process = [j for j in missing if j["canonical_id"] not in translations]
    print(f"Translating {len(to_process)} judgments...")

    for i, j in enumerate(to_process):
        cid = j["canonical_id"]
        en_text = j.get("principle", "")
        print(f"[{i+1}/{len(to_process)}] Translating {cid} ...")
        
        try:
            res = chain.invoke({"principle": en_text})
            translations[cid] = res.strip()
            
            # Save progress continuously
            TRANSLATIONS_FILE.write_text(json.dumps(translations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception as e:
            print(f"  -> Error translating {cid}: {e}", file=sys.stderr)

    print(f"Saved translations to {TRANSLATIONS_FILE}")
    print("Next step: Run `python scripts/merge_case_principle_ar.py data/translations.json --tier machine`")

if __name__ == "__main__":
    raise SystemExit(main())

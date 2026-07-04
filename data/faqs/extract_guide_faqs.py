#!/usr/bin/env python3
"""
Extracts text from all Investor Guide PDFs and uses the local LLM
(via the running backend's Ollama) to generate structured FAQ entries.
Output is merged into data/faqs/faq_corpus.json
"""
import fitz  # pymupdf
import json, re, os, sys, time, socket

PDF_DIR  = "data/raw/investor Guide English"
CORPUS   = "data/faqs/faq_corpus.json"
OUT_RAW  = "data/faqs/investor_guide_raw_faqs.json"

# Map filename → persona + category tags
PDF_META = {
    "the-investors-handbook_en.pdf": {
        "persona": "foreign_investor",
        "sector": "general",
        "category": "investor_workflows",
        "law_prefix": "HANDBOOK",
    },
    "banking-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "banking",
        "category": "sector_guide",
        "law_prefix": "BANKING",
    },
    "electricity-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "electricity",
        "category": "sector_guide",
        "law_prefix": "ELEC",
    },
    "gas-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "gas",
        "category": "sector_guide",
        "law_prefix": "GAS",
    },
    "oil-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "oil",
        "category": "sector_guide",
        "law_prefix": "OIL",
    },
    "real-estate-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "real_estate",
        "category": "sector_guide",
        "law_prefix": "REALESTATE",
    },
    "telecom-technology-sector_en.pdf": {
        "persona": "foreign_investor",
        "sector": "telecom_technology",
        "category": "sector_guide",
        "law_prefix": "TELECOM",
    },
}

# ── PDF Text Extraction ────────────────────────────────────────────────────────

def extract_pdf_text(path: str) -> str:
    doc = fitz.open(path)
    pages = []
    for page in doc:
        text = page.get_text("text")
        # clean excessive blank lines
        text = re.sub(r'\n{3,}', '\n\n', text)
        pages.append(text.strip())
    return "\n\n".join(pages)


def chunk_text(text: str, max_chars: int = 6000) -> list[str]:
    """Split on double newlines, accumulate into chunks under max_chars."""
    paragraphs = text.split("\n\n")
    chunks, current = [], ""
    for para in paragraphs:
        if len(current) + len(para) < max_chars:
            current += para + "\n\n"
        else:
            if current.strip():
                chunks.append(current.strip())
            current = para + "\n\n"
    if current.strip():
        chunks.append(current.strip())
    return chunks


# ── LLM Call (via Ollama directly — backend may be using it) ──────────────────

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
LLM_MODEL   = os.getenv("LLM_MODEL", "")   # auto-detect below

def get_model() -> str:
    import urllib.request
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=5) as r:
            data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            # prefer larger models
            for pref in ["gemma3", "llama3", "mistral", "qwen"]:
                for m in models:
                    if pref in m.lower():
                        return m
            return models[0] if models else "llama3"
    except Exception as e:
        return "llama3"


def llm_generate_faqs(chunk: str, meta: dict, faq_index: int) -> list[dict]:
    """Ask the LLM to generate structured FAQs from a text chunk."""
    import urllib.request, urllib.error

    sector  = meta["sector"].replace("_", " ").title()
    persona = meta["persona"].replace("_", " ")

    system_prompt = f"""You are a legal FAQ writer for a Syrian investment platform.
Generate FAQ entries from the provided excerpt of the official Syrian Investment Agency {sector} sector guide.

Rules:
- Generate 3 to 6 Q&A pairs per excerpt
- Each Q&A must be directly answerable from the provided text — do not invent information
- Questions should be practical and investor-focused (e.g. "What licenses are required?", "What are the capital requirements?")
- Answers must be complete, specific, and cite the guide section or law if mentioned
- Respond ONLY with a valid JSON array — no preamble, no markdown fences

JSON array format (each item):
{{
  "question_en": "...",
  "answer_en": "...",
  "law_refs_mentioned": ["any law numbers or decree numbers explicitly named in the text, as strings"],
  "thematic_tags": ["2-4 tags from: investment_laws, company_law, taxation_law, employment_law, property_law, banking, telecom, energy, real_estate, agriculture, compliance, licensing, formation"]
}}"""

    user_msg = f"Sector: {sector}\nPersona: {persona}\n\nExcerpt:\n{chunk[:5000]}"

    body = json.dumps({
        "model": LLM_MODEL,
        "prompt": f"<|system|>\n{system_prompt}\n<|user|>\n{user_msg}\n<|assistant|>",
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 2048}
    }).encode()

    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            resp_text = json.loads(r.read())["response"].strip()
            # Strip markdown fences if present
            resp_text = re.sub(r'^```[a-z]*\n?', '', resp_text)
            resp_text = re.sub(r'```$', '', resp_text).strip()
            raw_faqs = json.loads(resp_text)
            return raw_faqs if isinstance(raw_faqs, list) else []
    except json.JSONDecodeError as e:
        print(f"    [JSON PARSE ERROR] chunk {faq_index}: {e}")
        return []
    except Exception as e:
        print(f"    [LLM ERROR] chunk {faq_index}: {e}")
        return []


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global LLM_MODEL
    LLM_MODEL = get_model()
    print(f"Using model: {LLM_MODEL}")

    all_new_faqs = []
    faq_counter  = 1

    for filename, meta in PDF_META.items():
        path = os.path.join(PDF_DIR, filename)
        if not os.path.exists(path):
            print(f"  SKIP (not found): {filename}")
            continue

        print(f"\n📄 Processing: {filename}")
        text = extract_pdf_text(path)
        chunks = chunk_text(text, max_chars=5000)
        print(f"   {len(text):,} chars → {len(chunks)} chunks")

        for i, chunk in enumerate(chunks):
            print(f"   Chunk {i+1}/{len(chunks)}...", end=" ", flush=True)
            raw_faqs = llm_generate_faqs(chunk, meta, faq_counter)
            print(f"{len(raw_faqs)} FAQs generated")

            for item in raw_faqs:
                q = item.get("question_en", "").strip()
                a = item.get("answer_en", "").strip()
                if not q or not a or len(a) < 30:
                    continue  # skip degenerate entries

                faq_id = f"FAQ_GUIDE_{meta['law_prefix']}_{faq_counter:03d}"
                faq_counter += 1

                all_new_faqs.append({
                    "id": faq_id,
                    "category": meta["category"],
                    "persona": meta["persona"],
                    "sector": meta["sector"],
                    "source": f"SIA Investor Guide — {filename.replace('_en.pdf','').replace('-',' ').title()}",
                    "question_en": q,
                    "answer_en": a,
                    "law_refs": item.get("law_refs_mentioned", []),
                    "thematic_tags": item.get("thematic_tags", [meta["sector"]]),
                    "risk_level": "medium",
                    "confidence": 0.88,
                    "related_faq_ids": []
                })

            time.sleep(0.5)

    print(f"\n✅ Total new FAQs extracted: {len(all_new_faqs)}")

    # Save raw output first (for inspection)
    with open(OUT_RAW, "w", encoding="utf-8") as f:
        json.dump({"faqs": all_new_faqs}, f, ensure_ascii=False, indent=2)
    print(f"   Raw saved → {OUT_RAW}")

    # Merge into corpus
    with open(CORPUS, encoding="utf-8") as f:
        corpus = json.load(f)

    existing_ids = {e["id"] for e in corpus["faqs"]}
    added = [faq for faq in all_new_faqs if faq["id"] not in existing_ids]
    corpus["faqs"].extend(added)
    corpus["_meta"]["last_updated"] = time.strftime("%Y-%m-%d")
    corpus["_meta"]["total_faqs"] = len(corpus["faqs"])

    with open(CORPUS, "w", encoding="utf-8") as f:
        json.dump(corpus, f, ensure_ascii=False, indent=2)

    print(f"   Merged {len(added)} new FAQs → {CORPUS}")
    print(f"   Total corpus size: {len(corpus['faqs'])} FAQs")


if __name__ == "__main__":
    main()

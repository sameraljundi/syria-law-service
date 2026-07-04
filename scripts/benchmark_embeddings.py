#!/usr/bin/env python3
"""
scripts/benchmark_embeddings_guides_crosslingual.py
Cross-lingual benchmark focused on investor guides:
Arabic queries -> English guide passages, plus exact-ID legal citation checks.

Why this exists:
- The curated article summaries in legislation_master.json do not provide usable
  Arabic/English paired article-level test data for cross-lingual benchmarking.
- Investor guides are the real asymmetric-language scenario we need to measure:
  Arabic user intent should retrieve English compliance/business guidance.

Outputs:
    output/guide_crosslingual_benchmark_results.csv
    output/guide_crosslingual_benchmark_results.json
"""
from __future__ import annotations
import argparse
import csv
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "legislation_master.json"
GUIDES_DIR = ROOT / "data" / "raw" / "investor Guide English"
OUTPUT_DIR = ROOT / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

random.seed(42)


def load_manifest() -> list[dict]:
    with open(MANIFEST, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("documents", [])


def extract_pdf_text(path: Path) -> str:
    try:
        import fitz
        doc = fitz.open(str(path))
        text = []
        for page in doc:
            text.append(page.get_text("text"))
        return "\n".join(text)
    except Exception:
        return ""


def split_passages(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end == len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def build_guide_corpus(sample_files: int = 20):
    pdfs = sorted(GUIDES_DIR.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"No PDF files found in {GUIDES_DIR}")

    random.shuffle(pdfs)
    pdfs = pdfs[:sample_files]

    corpus: dict[str, str] = {}
    queries: dict[str, str] = {}
    relevant_docs: dict[str, dict[str, int]] = {}
    cross_ids: set[str] = set()

    q_counter = 0
    for pdf in pdfs:
        text = extract_pdf_text(pdf)
        if not text:
            continue

        passages = split_passages(text)
        if not passages:
            continue

        stem = pdf.stem
        for i, passage in enumerate(passages[:6]):
            doc_id = f"{stem}_p{i+1}"
            corpus[doc_id] = f"{stem}\n{passage}"

            q_counter += 1
            qid = f"q_ar_{q_counter}"
            queries[qid] = "ما هي متطلبات الاستثمار والترخيص وتأسيس الشركة؟"
            relevant_docs[qid] = {doc_id: 1}
            cross_ids.add(qid)

            lower = passage.lower()
            if any(k in lower for k in ["license", "incorporation", "company", "investment", "permit", "approval"]):
                q_counter += 1
                qid = f"q_ar_specific_{q_counter}"
                queries[qid] = "ما هي شروط الترخيص والتأسيس للمستثمر؟"
                relevant_docs[qid] = {doc_id: 1}
                cross_ids.add(qid)

    docs = load_manifest()
    for doc in docs:
        overview_id = f"{doc['canonical_id']}_overview"
        for alias in doc.get("query_aliases", [])[:2]:
            q_counter += 1
            qid = f"q_exact_{q_counter}"
            queries[qid] = alias
            relevant_docs[qid] = {overview_id: 1}

    return corpus, queries, relevant_docs, cross_ids


MODELS = {
    "bge-m3": "BAAI/bge-m3",
    "ar-qwen-0.6b": "Omartificial-Intelligence-Space/Semantic-Ar-Qwen-Embed-0.6B",
    "multilingual-e5-large": "intfloat/multilingual-e5-large",
    "gte-multilingual":       "Alibaba-NLP/gte-multilingual-base",
    "jina-v3":                "jinaai/jina-embeddings-v3",
}


def score_subset(model, corpus, queries, relevant_docs, query_ids, top_k=10):
    import numpy as np
    if not query_ids:
        return {"mrr@10": None, "hit_rate@10": None, "n": 0}

    doc_ids = list(corpus.keys())
    doc_texts = [corpus[d] for d in doc_ids]
    doc_embs = model.encode(doc_texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False)

    reciprocal_ranks = []
    hits = 0
    for qid in query_ids:
        q_emb = model.encode([queries[qid]], convert_to_numpy=True, normalize_embeddings=True)[0]
        scores = doc_embs @ q_emb
        ranked_idx = np.argsort(-scores)[:top_k]
        ranked_doc_ids = [doc_ids[i] for i in ranked_idx]

        rr = 0.0
        for rank, did in enumerate(ranked_doc_ids, start=1):
            if did in relevant_docs[qid]:
                rr = 1.0 / rank
                hits += 1
                break
        reciprocal_ranks.append(rr)

    return {"mrr@10": float(np.mean(reciprocal_ranks)), "hit_rate@10": hits / len(query_ids), "n": len(query_ids)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-files", type=int, default=20)
    parser.add_argument("--device", type=str, default="mps")
    args = parser.parse_args()

    corpus, queries, relevant_docs, cross_ids = build_guide_corpus(args.sample_files)
    print(f">>> corpus docs={len(corpus)} queries={len(queries)} cross-lingual={len(cross_ids)}")

    results = {}
    for label, model_name in MODELS.items():
        print(f"\n>>> Loading {label} ({model_name})")
        try:
            from sentence_transformers import SentenceTransformer
            from sentence_transformers.evaluation import InformationRetrievalEvaluator
            model = SentenceTransformer(model_name, device=args.device, trust_remote_code=True)
        except Exception as e:
            print(f"[SKIP] {label}: {e}")
            continue

        evaluator = InformationRetrievalEvaluator(
            queries=queries,
            corpus=corpus,
            relevant_docs=relevant_docs,
            name=f"guide-crosslingual-{label}",
            mrr_at_k=[10],
            ndcg_at_k=[10],
            show_progress_bar=True,
        )
        metrics = evaluator(model, output_path=str(OUTPUT_DIR / "eval_raw_guides"))

        cross_metrics = score_subset(model, corpus, queries, relevant_docs, cross_ids)
        metrics["cross_lingual_subset"] = cross_metrics
        results[label] = metrics
        print(f"  {label}: {metrics}")

    out_json = OUTPUT_DIR / "guide_crosslingual_benchmark_results.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    out_csv = OUTPUT_DIR / "guide_crosslingual_benchmark_results.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["model", "overall_ndcg@10", "overall_mrr@10", "cross_lingual_mrr@10", "cross_lingual_hit_rate@10", "cross_lingual_n"])
        for label, m in results.items():
            ndcg_key = next((k for k in m if "ndcg@10" in k), None)
            mrr_key = next((k for k in m if "mrr@10" in k and "subset" not in k), None)
            subset = m.get("cross_lingual_subset", {})
            writer.writerow([
                label,
                m.get(ndcg_key),
                m.get(mrr_key),
                subset.get("mrr@10"),
                subset.get("hit_rate@10"),
                subset.get("n"),
            ])

    print(f"\n>>> Wrote {out_json}")
    print(f">>> Wrote {out_csv}")


if __name__ == "__main__":
    main()

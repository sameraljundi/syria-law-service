#!/usr/bin/env python3
"""
scripts/benchmark_embeddings_guides_crosslingual_hybrid.py
Cross-lingual benchmark for Arabic queries -> English guide passages.

Models:
- BGE-M3
- Jina v3
- Arabic-Qwen baseline
- multilingual-e5-large
- Alibaba GTE-Multilingual (hybrid dense + BM25)

Outputs:
    output/guide_crosslingual_hybrid_results.csv
    output/guide_crosslingual_hybrid_results.json
"""
from __future__ import annotations
import argparse
import csv
import json
import random
import re
from pathlib import Path

import numpy as np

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
        return "\n".join(page.get_text("text") for page in doc)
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

    for doc in load_manifest():
        overview_id = f"{doc['canonical_id']}_overview"
        for alias in doc.get("query_aliases", [])[:2]:
            q_counter += 1
            qid = f"q_exact_{q_counter}"
            queries[qid] = alias
            relevant_docs[qid] = {overview_id: 1}

    return corpus, queries, relevant_docs, cross_ids


MODELS = {
    "bge-m3": {"type": "dense", "name": "BAAI/bge-m3"},
    "jina-v3": {"type": "dense", "name": "jinaai/jina-embeddings-v3"},
    "ar-qwen-0.6b": {"type": "dense", "name": "Omartificial-Intelligence-Space/Semantic-Ar-Qwen-Embed-0.6B"},
    "multilingual-e5-large": {"type": "dense", "name": "intfloat/multilingual-e5-large"},
    "gte-multilingual-base+bm25": {"type": "hybrid", "name": "Alibaba-NLP/gte-multilingual-base"},
}


def score_dense(model, corpus, queries, relevant_docs, query_ids, top_k=10):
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


def score_hybrid(model_name, corpus, queries, relevant_docs, query_ids, top_k=10):
    try:
        from sentence_transformers import SentenceTransformer
        from fastembed import SparseTextEmbedding
    except Exception as e:
        raise RuntimeError(f"Missing dependencies for hybrid scoring: {e}")

    dense_model = SentenceTransformer(model_name, trust_remote_code=True, device="mps")
    sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25")

    doc_ids = list(corpus.keys())
    doc_texts = [corpus[d] for d in doc_ids]
    dense_doc = dense_model.encode(doc_texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False)

    sparse_doc = list(sparse_model.embed(doc_texts))
    sparse_index = []
    for emb in sparse_doc:
        idx = np.array(emb.indices, dtype=np.int64)
        val = np.array(emb.values, dtype=np.float32)
        sparse_index.append((idx, val))

    reciprocal_ranks = []
    hits = 0

    for qid in query_ids:
        q_text = queries[qid]
        q_dense = dense_model.encode([q_text], convert_to_numpy=True, normalize_embeddings=True)[0]
        dense_scores = dense_doc @ q_dense

        q_sparse = next(sparse_model.embed([q_text]))
        q_idx = np.array(q_sparse.indices, dtype=np.int64)
        q_val = np.array(q_sparse.values, dtype=np.float32)
        q_map = {int(i): float(v) for i, v in zip(q_idx, q_val)}

        sparse_scores = np.zeros(len(doc_ids), dtype=np.float32)
        for di, (idx, val) in enumerate(sparse_index):
            score = 0.0
            if len(idx) and len(q_map):
                for j in range(len(idx)):
                    token = int(idx[j])
                    if token in q_map:
                        score += float(val[j]) * q_map[token]
            sparse_scores[di] = score

        def _norm(x: np.ndarray) -> np.ndarray:
            mx = float(np.max(x)) if len(x) else 0.0
            mn = float(np.min(x)) if len(x) else 0.0
            if mx == mn:
                return np.zeros_like(x)
            return (x - mn) / (mx - mn)

        fused = 0.6 * _norm(dense_scores) + 0.4 * _norm(sparse_scores)
        ranked_idx = np.argsort(-fused)[:top_k]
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
    for label, meta in MODELS.items():
        print(f"\n>>> Loading {label} ({meta['name']})")
        try:
            from sentence_transformers import SentenceTransformer
            from sentence_transformers.evaluation import InformationRetrievalEvaluator

            if meta["type"] == "dense":
                model = SentenceTransformer(meta["name"], device=args.device, trust_remote_code=True)
                evaluator = InformationRetrievalEvaluator(
                    queries=queries,
                    corpus=corpus,
                    relevant_docs=relevant_docs,
                    name=f"guide-crosslingual-{label}",
                    mrr_at_k=[10],
                    ndcg_at_k=[10],
                    show_progress_bar=True,
                )
                metrics = evaluator(model, output_path=str(OUTPUT_DIR / "eval_raw_guides_hybrid"))
                metrics["cross_lingual_subset"] = score_dense(model, corpus, queries, relevant_docs, cross_ids)
            else:
                subset = score_hybrid(meta["name"], corpus, queries, relevant_docs, cross_ids)
                metrics = {"cross_lingual_subset": subset}
                metrics.update(subset)

        except Exception as e:
            print(f"[SKIP] {label}: {e}")
            continue

        results[label] = metrics
        print(f"  {label}: {metrics}")

    out_json = OUTPUT_DIR / "guide_crosslingual_hybrid_results.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    out_csv = OUTPUT_DIR / "guide_crosslingual_hybrid_results.csv"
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

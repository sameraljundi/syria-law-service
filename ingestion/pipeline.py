import argparse
import json
import os
import re
import uuid
import shutil
from pathlib import Path
import subprocess
import sys

from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue, PointStruct
from etl_pipeline import COLLECTION_NAME, get_model, qdrant

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))

from schema_config import (  # noqa: E402
    build_case_law_embed_text,
    build_case_law_payload,
    build_official_embed_text,
    build_official_payload,
)

# --- CASE LAW ---
# ingestion/case_law_ingest.py
"""Ingest SYRIA.LAW General Assembly judgments from case_law_manifest.json → Qdrant."""





DEFAULT_CASE_LAW_MANIFEST = "data/case_law_manifest.json"

# subject_area (manifest) → primary linked statute canonical_id
SUBJECT_STATUTE_LINKS: dict[str, str] = {
    "Evidence Law": "SYR_LAW_359_1947_EVIDENCE",
    "Arbitration Law": "SYR_LAW_4_2008_ARBITRATION",
    "Arbitration": "SYR_LAW_4_2008_ARBITRATION",
}

_CITED_LAW_RE = re.compile(
    r"(?:Law|Legislative Decree|Decree|Evidence Code|Arbitration Law)\s+(\d+)\s*/\s*(\d{4})",
    re.I,
)
_CITED_ART_RE = re.compile(r"Article\s+(\d+)", re.I)


def _extract_cited_statutes(text: str) -> list[str]:
    refs: list[str] = []
    for num, year in _CITED_LAW_RE.findall(text or ""):
        refs.append(f"{num}/{year}")
    return sorted(set(refs))


def _extract_cited_articles(text: str) -> list[str]:
    return sorted(set(_CITED_ART_RE.findall(text or "")))


def _linked_statutes(j: dict) -> list[str]:
    linked = []
    subject = j.get("subject_area") or ""
    if subject in SUBJECT_STATUTE_LINKS:
        linked.append(SUBJECT_STATUTE_LINKS[subject])
    for ref in _extract_cited_statutes(j.get("principle") or ""):
        if "359/1947" in ref:
            linked.append("SYR_LAW_359_1947_EVIDENCE")
        elif "4/2008" in ref:
            linked.append("SYR_LAW_4_2008_ARBITRATION")
    return sorted(set(linked))


def _embedding_text(j: dict) -> str:
    return build_case_law_embed_text(j)


def _build_point(j: dict) -> PointStruct:
    cid = j["canonical_id"]
    principle = (j.get("principle") or "").strip()
    payload = build_case_law_payload(j)
    payload.setdefault("linked_statutes", _linked_statutes(j))
    payload.setdefault("cited_articles", _extract_cited_articles(principle))
    payload.setdefault("court", j.get("court", "General Assembly of the Court of Cassation"))
    payload.setdefault(
        "translation_tier",
        j.get("translation_tier", "machine" if j.get("principle_ar") else "english_source"),
    )
    payload.setdefault("principle_ar_source", j.get("principle_ar_source", ""))
    payload.setdefault("source", j.get("source", "SYRIA.LAW"))
    payload.setdefault("source_url", j.get("source_url", ""))
    return PointStruct(
        id=str(uuid.uuid5(uuid.NAMESPACE_DNS, cid)),
        vector=get_model().encode(_embedding_text(j)).tolist(),
        payload=payload,
    )


def _delete_all_case_law() -> None:
    qdrant.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(
            filter=Filter(must=[FieldCondition(key="document_type", match=MatchValue(value="case_law"))])
        ),
    )


def ingest_case_law(manifest_path: str = DEFAULT_CASE_LAW_MANIFEST, *, replace: bool = True) -> int:
    path = Path(manifest_path)
    if not path.exists():
        print(f">>> [CASE LAW] Manifest not found: {manifest_path}")
        return 0

    data = json.loads(path.read_text(encoding="utf-8"))
    judgments = data.get("judgments") or []
    if not judgments:
        print(">>> [CASE LAW] No judgments in manifest.")
        return 0

    if replace:
        print(">>> [CASE LAW] Removing existing case_law points...")
        _delete_all_case_law()

    points = [_build_point(j) for j in judgments]
    for i in range(0, len(points), 128):
        qdrant.upsert(collection_name=COLLECTION_NAME, points=points[i : i + 128])

    print(f">>> [CASE LAW] Ingested {len(points)} judgment(s) from {manifest_path}")
    by_subject: dict[str, int] = {}
    for j in judgments:
        sa = j.get("subject_area") or "Other"
        by_subject[sa] = by_subject.get(sa, 0) + 1
    for sa, count in sorted(by_subject.items(), key=lambda x: -x[1])[:12]:
        print(f"    {sa}: {count}")
    return len(points)

# --- OFFICIAL SOURCES ---
# ingestion/official_sources_ingest.py
"""Ingest official gazette + decree exports (Syrian Memory) into Qdrant."""





DEFAULT_DECREES_MANIFEST = "data/official_sources/decrees_manifest.json"
DEFAULT_GAZETTE_MANIFEST = "data/official_sources/gazette_manifest.json"

_ARTICLE_RE = re.compile(r"(?:^|\n)\s*(?:المادة|مادة)\s*[\(/]?(\d+|[٠-٩]+)", re.M)


def _delete_document_type(document_type: str) -> None:
    qdrant.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(
            filter=Filter(must=[FieldCondition(key="document_type", match=MatchValue(value=document_type))])
        ),
    )


def _embedding_prefix(doc: dict) -> str:
    parts = [
        doc.get("title_ar") or "",
        doc.get("instrument_type") or "",
        doc.get("issuer") or "",
        doc.get("promulgation_date") or "",
        doc.get("linked_catalog_id") or "",
    ]
    if doc.get("law_number") and doc.get("year"):
        parts.append(f"{doc['law_number']}/{doc['year']}")
    return " | ".join(p for p in parts if p)


def _chunk_text(text: str) -> dict[str, str]:
    text = (text or "").strip()
    if not text:
        return {}
    chunks = chunk_by_article(text, "ar")
    if len(chunks) >= 1 and _ARTICLE_RE.search(text):
        return chunks
    if len(chunks) >= 3:
        return chunks
    fixed = chunk_fixed_size(text)
    return {f"chunk-{i}": c for i, c in enumerate(fixed)}


def _build_points(doc: dict) -> list[PointStruct]:
    cid = doc["canonical_id"]
    text = doc.get("text_arabic") or ""
    chunks = _chunk_text(text)
    if not chunks:
        chunks = {"overview": text[:4000] if text else doc.get("title_ar") or cid}

    points: list[PointStruct] = []
    for key, body in chunks.items():
        embed = build_official_embed_text(doc, body)
        points.append(
            PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{cid}_{key}")),
                vector=get_model().encode(embed).tolist(),
                payload=build_official_payload(doc, article_number=key, body=body),
            )
        )
    return points


def _ingest_manifest(path: str) -> int:
    p = Path(path)
    if not p.exists():
        print(f">>> [OFFICIAL] Manifest not found: {path}")
        return 0
    data = json.loads(p.read_text(encoding="utf-8"))
    docs = data.get("documents") or []
    if not docs:
        return 0

    doc_type = docs[0].get("document_type", "official_instrument")

    points: list[PointStruct] = []
    for doc in docs:
        points.extend(_build_points(doc))

    for i in range(0, len(points), 128):
        qdrant.upsert(collection_name=COLLECTION_NAME, points=points[i : i + 128])

    print(f">>> [OFFICIAL] Ingested {len(docs)} document(s) → {len(points)} chunk(s) from {path}")
    return len(points)


def ingest_official_sources(
    *,
    decrees_manifest: str = DEFAULT_DECREES_MANIFEST,
    gazette_manifest: str = DEFAULT_GAZETTE_MANIFEST,
    replace: bool = True,
) -> int:
    if replace:
        print(">>> [OFFICIAL] Removing existing official source points...")
        _delete_document_type("official_instrument")
        _delete_document_type("official_gazette")
    total = 0
    total += _ingest_manifest(decrees_manifest)
    total += _ingest_manifest(gazette_manifest)
    return total

# --- SECTOR GUIDES ---
# Ensure backend paths are accessible
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


GUIDES = [
    {"file": "banking-sector_en.pdf", "doc_id": "SYR_GUIDE_BANKING", "sector": "banking", "title_en": "Banking Sector Investment Guide"},
    {"file": "electricity-sector_en.pdf", "doc_id": "SYR_GUIDE_ELECTRICITY", "sector": "energy", "title_en": "Electricity Sector Investment Guide"},
    {"file": "gas-sector_en.pdf", "doc_id": "SYR_GUIDE_GAS", "sector": "energy", "title_en": "Gas Sector Investment Guide"},
    {"file": "oil-sector_en.pdf", "doc_id": "SYR_GUIDE_OIL", "sector": "energy", "title_en": "Oil Sector Investment Guide"},
    {"file": "real-estate-sector_en.pdf", "doc_id": "SYR_GUIDE_REAL_ESTATE", "sector": "real_estate", "title_en": "Real Estate Sector Investment Guide"},
    {"file": "telecom-technology-sector_en.pdf", "doc_id": "SYR_GUIDE_TELECOM", "sector": "telecom", "title_en": "Telecom & Technology Sector Investment Guide"},
    {"file": "the-investors-handbook_en.pdf", "doc_id": "SYR_GUIDE_HANDBOOK", "sector": "general", "title_en": "The Investor's Handbook"},
]

def ingest_guides():
    ensure_collection()
    model = get_model()
    
    base_dir = "data/raw/investor Guide English"
    points = []
    
    for guide in GUIDES:
        filepath = os.path.join(base_dir, guide["file"])
        print(f"Reading {filepath}...")
        
        text = read_file(filepath)
        if not text:
            print(f"  [ERROR] Failed to read {filepath} or file is empty")
            continue
            
        chunks = chunk_fixed_size(text)
        print(f"  Extracted {len(chunks)} chunks")
        
        for chunk_id, content in chunks.items():
            point_id = str(uuid.uuid4())
            vector = model.encode(content).tolist()
            
            payload = {
                "document_id": guide["doc_id"],
                "domain": "sector_guide",
                "sector": guide["sector"],
                "title_en": guide["title_en"],
                "status": "in_force",
                "source_type": "guide",
                "chunk_id": chunk_id,
                "text_english": content,
            }
            
            points.append(PointStruct(id=point_id, vector=vector, payload=payload))
            
    if points:
        print(f"Upserting {len(points)} points to Qdrant...")
        # Upsert in batches of 100 to avoid request size limits
        batch_size = 100
        for i in range(0, len(points), batch_size):
            batch = points[i:i + batch_size]
            qdrant.upsert(
                collection_name=COLLECTION_NAME,
                points=batch
            )
        print("Done!")
    else:
        print("No points to upsert.")

# --- INCREMENTAL DECREES ---

def process_incoming_decrees(incoming_dir="data/raw/syrian_memory_2026/", archived_dir="data/raw/archived_decrees/"):
    incoming_path = Path(incoming_dir)
    archived_path = Path(archived_dir)
    archived_path.mkdir(parents=True, exist_ok=True)

    json_files = list(incoming_path.glob("*.json"))
    if not json_files:
        print(f">>> No new decrees found in {incoming_dir}")
        return

    print(f">>> Found {len(json_files)} incremental files to process.")
    
    for file_path in json_files:
        print(f"--- Processing {file_path.name} ---")
        
        # Transform the raw scraped JSON to the pipeline schema
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                raw_data = json.load(f)
            
            transformed = []
            tmp_files = []
            for doc in raw_data:
                doc_id = doc.get("id", "unknown")
                # Write the raw text to a temporary txt file
                tmp_text_path = file_path.with_name(f"tmp_text_{doc_id}.txt")
                with open(tmp_text_path, "w", encoding="utf-8") as tf:
                    tf.write(doc.get("text", ""))
                tmp_files.append(tmp_text_path)
                
                # Build compliant schema
                t_doc = {
                    "canonical_id": f"SYR_OFFICIAL_{doc_id}",
                    "title_ar": doc.get("title", ""),
                    "effective_date": doc.get("date", ""),
                    "status": "in_force",
                    "domain": "general",
                    "files": {
                        "ar": str(tmp_text_path)
                    }
                }
                transformed.append(t_doc)
            
            transformed_path = file_path.with_name(f"transformed_{file_path.name}")
            with open(transformed_path, "w", encoding="utf-8") as f:
                json.dump(transformed, f, ensure_ascii=False, indent=2)
                
        except Exception as e:
            print(f">>> ERROR transforming {file_path.name}: {e}")
            continue
        
        # Run the ETL pipeline on this manifest explicitly to bypass the whole corpus
        cmd = [
            "docker", "run", "--rm", 
            "-v", f"{os.getcwd()}:/workspace", 
            "-w", "/workspace", 
            "--network", "syrian-legal-ai_sovereign_net", 
            "-e", "QDRANT_URL=http://qdrant:6333", 
            "syrian-legal-ai-backend", 
            "python", "ingestion/etl_pipeline.py",
            "--manifest", str(transformed_path),
            "--incremental"
        ]
        
        try:
            print(f">>> Running: {' '.join(cmd)}")
            subprocess.run(cmd, check=True)
            print(f">>> Successfully ingested {file_path.name}")

            # Move to archive
            dest = archived_path / file_path.name
            shutil.move(str(file_path), str(dest))
            print(f">>> Archived to {dest}")
            if transformed_path.exists():
                transformed_path.unlink()
            for tmp_f in tmp_files:
                if tmp_f.exists():
                    tmp_f.unlink()
        except subprocess.CalledProcessError as e:
            print(f">>> ERROR: Failed to ingest {file_path.name}")
            print(e)

def main():
    parser = argparse.ArgumentParser(description="Unified Ingestion Pipeline")
    parser.add_argument("--type", choices=["case_law", "official_sources", "sector_guides", "incremental"], required=True)
    parser.add_argument("--path", default="", help="Path to JSON file to ingest")
    args = parser.parse_args()

    if args.type == "case_law":
        path = args.path or DEFAULT_CASE_LAW_MANIFEST
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ingest_case_law(data)
    elif args.type == "official_sources":
        path = args.path or DEFAULT_OFFICIAL_MANIFEST
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ingest_official_sources(data)
    elif args.type == "sector_guides":
        path = args.path or "data/syria_law/legislation/sector_guides"
        ingest_sector_guides(path)
    elif args.type == "incremental":
        process_incoming_decrees()

if __name__ == "__main__":
    main()

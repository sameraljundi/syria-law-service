import argparse
import json
import os
import re
import sys
import unicodedata
import uuid
import hashlib
from pathlib import Path

_INGESTION_DIR = Path(__file__).resolve().parent
if str(_INGESTION_DIR) not in sys.path:
    sys.path.insert(0, str(_INGESTION_DIR))

if __name__ == "__main__" and "--validate-schema" in sys.argv:
    from schema_config import validate_schema_cli

    _p = argparse.ArgumentParser(add_help=False)
    _p.add_argument("--manifest", default="data/legislation_master.json")
    _p.add_argument("--validate-schema", action="store_true")
    _args, _ = _p.parse_known_args()
    raise SystemExit(validate_schema_cli(_args.manifest))

import torch
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.models import (
    PointStruct,
    VectorParams,
    Distance,
    Filter,
    FieldCondition,
    MatchValue,
    FilterSelector,
    PayloadSchemaType,
)

# ==========================================
# 1. Initialize Infrastructure & Models
# ==========================================
from qdrant_connect import get_qdrant_client, qdrant_url

QDRANT_URL = qdrant_url()
COLLECTION_NAME = "sovereign_legal_nodes"
DEFAULT_MANIFEST_PATH = "data/legislation_master.json"

from law_text import (  # noqa: E402
    FALLBACK_CHUNK_CHARS,
    FALLBACK_OVERLAP,
    MIN_ARTICLES,
    SUPPORTED_EXTS,
    _AR_ARTICLE_KW,
    _AR_PAREN_BEFORE_KW,
    _normalize_ar,
    chunk_by_article,
    chunk_fixed_size,
    en_translated_json_path,
    read_file,
    resolve_source,
)

from schema_config import (  # noqa: E402
    allowed_manifest_domains,
    allowed_manifest_statuses,
    build_article_metadata_lines,
    build_law_payload,
    build_overview_lines,
    build_vector_body,
    build_vector_prefix,
    schema_version,
    validate_schema_cli,
)

if torch.backends.mps.is_available() and os.getenv("FORCE_CPU") != "1":
    device = "mps"
elif torch.cuda.is_available():
    device = "cuda"
else:
    device = "cpu"

print(f">>> Using compute device: {device.upper()}")
_model = None


def get_model():
    """Lazy-load BGE-M3 so lightweight ops (e.g. --validate) don't pay the boot cost."""
    global _model
    if _model is None:
        print(">>> Booting BGE-M3 Model...")
        _model = SentenceTransformer("BAAI/bge-m3", device=device)
    return _model


print(f">>> Connecting to Qdrant at {QDRANT_URL}...")
qdrant = get_qdrant_client()


def ensure_collection(recreate: bool = False):
    if recreate and qdrant.collection_exists(COLLECTION_NAME):
        qdrant.delete_collection(COLLECTION_NAME)
        print(f">>> Dropped existing collection '{COLLECTION_NAME}' (--recreate).")
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
        )
        print(f">>> Created new Qdrant collection: {COLLECTION_NAME}")
    else:
        print(f">>> Collection '{COLLECTION_NAME}' already exists.")
    try:
        qdrant.update_collection(
            collection_name=COLLECTION_NAME,
            metadata={
                "embedding_model": os.getenv("EMBEDDING_MODEL", "bge-m3"),
                "schema_version": schema_version(),
            },
        )
    except Exception as e:
        print(f">>> Warning: could not update collection metadata: {e}")


def _ensure_payload_indexes():
    """Qdrant Cloud requires keyword indexes for filtered delete/scroll."""
    for field in ("document_id", "document_type", "status", "domain"):
        try:
            qdrant.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name=field,
                field_schema=PayloadSchemaType.KEYWORD,
            )
            print(f">>> Payload index: {field}")
        except Exception as e:
            print(f">>> Payload index {field} (may exist): {e}")


def _delete_document(canonical_id: str):
    """Remove all existing points for one law so re-ingestion is an authoritative replace."""
    qdrant.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(
            filter=Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=canonical_id))])
        ),
    )


def _existing_document_ids(document_type: str = "legislation") -> set:
    """Scroll the collection and collect document_ids for one document_type."""
    ids = set()
    offset = None
    while True:
        points, offset = qdrant.scroll(
            collection_name=COLLECTION_NAME,
            limit=256,
            offset=offset,
            with_payload=["document_id", "document_type"],
            with_vectors=False,
        )
        for p in points:
            payload = p.payload or {}
            if payload.get("document_type", "legislation") != document_type:
                continue
            did = payload.get("document_id")
            if did:
                ids.add(did)
        if offset is None:
            break
    return ids


def prune_orphans(manifest_ids: set, document_type: str = "legislation"):
    """Delete legislation points that exist in Qdrant but are no longer in the ingest set."""
    stored = _existing_document_ids(document_type=document_type)
    orphans = stored - manifest_ids
    if not orphans:
        print(f">>> Prune ({document_type}): no orphaned documents.")
        return
    for cid in sorted(orphans):
        _delete_document(cid)
        print(f">>> Prune: removed orphaned document '{cid}'.")


# ==========================================
# 4. Ingestion Loop
# ==========================================
_VALID_STATUS = allowed_manifest_statuses()
_VALID_DOMAINS = allowed_manifest_domains()
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_manifest(manifest: dict) -> tuple[list, list]:
    """Lint a manifest or catalog document list. Returns (errors, warnings)."""
    docs = manifest.get("documents", [])
    if isinstance(docs, dict):
        docs = list(docs.values())
    return _validate_documents(docs, strict=True)


def _validate_documents(docs: list, strict: bool = False) -> tuple[list, list]:
    """Validate documents. strict=True for curated manifest; False for bulk catalog."""
    errors, warnings = [], []
    ids = [d.get("canonical_id") for d in docs]
    id_set = set(ids)

    seen = set()
    for cid in ids:
        if not cid:
            errors.append("A document is missing 'canonical_id'.")
        elif cid in seen:
            errors.append(f"Duplicate canonical_id: {cid}")
        seen.add(cid)

    def _check_date(label, value):
        if value and not _DATE_RE.match(str(value)):
            warnings.append(f"{label}: date '{value}' is not YYYY-MM-DD.")

    def _check_refs(label, refs):
        if not refs:
            return
        if isinstance(refs, str):
            refs = [refs]
        for r in refs:
            if r and r not in id_set:
                warnings.append(f"{label}: '{r}' is not a known canonical_id in this ingest set.")

    for d in docs:
        cid = d.get("canonical_id", "?")
        status = d.get("status", "in_force")
        if status not in _VALID_STATUS:
            errors.append(f"{cid}: invalid status '{status}' (allowed: {sorted(_VALID_STATUS)}).")
        domain = d.get("domain", "general")
        if domain and domain not in _VALID_DOMAINS:
            warnings.append(f"{cid}: unrecognized domain '{domain}'.")
        year = d.get("year")
        if year is not None and not (isinstance(year, int) and 1900 <= year <= 2100):
            warnings.append(f"{cid}: year '{year}' looks implausible.")
        files = d.get("files")
        if strict:
            if not isinstance(files, dict):
                errors.append(f"{cid}: missing 'files' object.")
        elif files is not None and not isinstance(files, dict):
            errors.append(f"{cid}: 'files' must be an object when present.")

        _check_date(f"{cid}.effective_date", d.get("effective_date"))
        _check_date(f"{cid}.last_updated", d.get("last_updated"))
        if strict:
            _check_refs(f"{cid}.amended_by", d.get("amended_by"))
            _check_refs(f"{cid}.supersedes", d.get("supersedes"))
            _check_refs(f"{cid}.superseded_by", d.get("superseded_by"))

        overrides = d.get("article_overrides", {})
        if overrides and not isinstance(overrides, dict):
            errors.append(f"{cid}: 'article_overrides' must be an object keyed by article number.")
        elif isinstance(overrides, dict):
            for art, ov in overrides.items():
                if art.startswith("_"):
                    continue
                if not isinstance(ov, dict):
                    errors.append(f"{cid}.article_overrides['{art}']: must be an object.")
                    continue
                ov_status = ov.get("status")
                if ov_status and ov_status not in _VALID_STATUS:
                    errors.append(f"{cid}.article_overrides['{art}']: invalid status '{ov_status}'.")
                _check_date(f"{cid}.article_overrides['{art}'].effective_date", ov.get("effective_date"))
                if strict:
                    _check_refs(f"{cid}.article_overrides['{art}'].amended_by", ov.get("amended_by"))

    return errors, warnings





def _print_validation(errors: list, warnings: list):
    print("\n================ MANIFEST VALIDATION ================")
    if not errors and not warnings:
        print("  ✅ No issues found.")
    for w in warnings:
        print(f"  [WARN]  {w}")
    for e in errors:
        print(f"  [ERROR] {e}")
    print(f"  → {len(errors)} error(s), {len(warnings)} warning(s)")
    print("====================================================")


def inspect_document(source_path: str, canonical_id: str):
    """Print extraction diagnostics for one law so we can tune the chunker regex."""
    with open(source_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    docs = data.get("documents", [])
    if isinstance(docs, dict):
        docs = list(docs.values())
    doc = next((d for d in docs if d["canonical_id"] == canonical_id), None)
    if not doc:
        print(f"No document with canonical_id '{canonical_id}'.")
        return

    ar_path = resolve_source((doc.get("files") or {}).get("ar"))
    print(f"\n=== INSPECT {canonical_id} ===")
    print(f"AR source: {ar_path}")
    if not ar_path:
        print("No Arabic source resolved.")
        return

    text = read_file(ar_path)
    print(f"Extracted length: {len(text)} chars")
    print(f"Contains Arabic-Indic digits (٠-٩): {bool(re.search(chr(0x0660) + '-' + chr(0x0669), text))}")
    print("\n--- First 1500 chars ---")
    print(text[:1500])

    # Diagnostic counts on the (already NFKC-normalized) text
    kw = len(_AR_ARTICLE_KW.findall(text))
    detected = _chunk_arabic(text)
    paren_hits = len(_AR_PAREN_BEFORE_KW.findall(text))
    print("\n--- Detection ---")
    print(f"  'مادة'/'المادة' keyword occurrences : {kw}")
    print(f"  Parliament ')N( المادة' markers       : {paren_hits}")
    print(f"  Article boundaries detected         : {len(detected)}")
    sample_keys = sorted(detected.keys(), key=lambda k: int(k) if str(k).isdigit() else 9999)[:20]
    print(f"  Sample article numbers              : {sample_keys}")
    print("=== END INSPECT ===")


def build_overview_point(doc: dict):
    """Build a searchable 'overview' point from descriptive + register metadata, or None."""
    lines = build_overview_lines(doc)
    if len(lines) <= 1 and not doc.get("summary_en") and not doc.get("validity"):
        return None
    canonical_id = doc["canonical_id"]
    overview_text = "\n".join(lines)
    prefix = build_vector_prefix(doc)
    embed_text = f"{prefix}\n{overview_text}" if prefix else overview_text
    payload = build_law_payload(
        doc,
        article_number="overview",
        text_arabic="",
        text_english=overview_text,
    )
    return PointStruct(
        id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{canonical_id}_overview")),
        vector=get_model().encode(embed_text).tolist(),
        payload=payload,
    )


def process_document(doc: dict) -> tuple[int, str]:
    """Ingest one law into Qdrant. Returns (chunk_count, method_label)."""
    canonical_id = doc["canonical_id"]
    domain = doc.get("domain") or "general"
    status = doc.get("status", "in_force")
    files = doc.get("files") or {}

    ar_path = resolve_source(files.get("ar"))
    en_path = resolve_source(files.get("en"))

    text_ar_inline = doc.get("text_raw", "").strip() if not ar_path else ""


    if not ar_path and not en_path:
        overview_point = build_overview_point(doc)
        if overview_point:
            _delete_document(canonical_id)
            qdrant.upsert(collection_name=COLLECTION_NAME, points=[overview_point])
            print(f"--- {canonical_id}: overview-only (no statutory text) ---")
            return 1, "overview-only"
        print(f"--- Skipping {canonical_id}: no source files found ---")
        return 0, "no source"

    print(f"\n--- Processing: {canonical_id} ({domain}, {status}) ---")
    text_ar = read_file(ar_path) if ar_path else text_ar_inline
    text_en = read_file(en_path) if en_path else ""

    chunks_ar = chunk_by_article(text_ar, "ar") if text_ar else {}
    chunks_en = chunk_by_article(text_en, "en") if text_en else {}

    # Check for translated JSON fallback
    if not chunks_en and ar_path:
        translated_json_path = en_translated_json_path(ar_path)
        if os.path.isfile(translated_json_path):
            try:
                with open(translated_json_path, "r", encoding="utf-8") as f:
                    chunks_en = json.load(f)
                print(f"  [INFO] Loaded {len(chunks_en)} English article translations from JSON.")
            except Exception as e:
                print(f"  [WARN] Failed to load translated JSON from {translated_json_path}: {e}")

    method = "article"
    if len(chunks_ar) < MIN_ARTICLES and text_ar:
        print(f"  [INFO] Only {len(chunks_ar)} articles detected — using fixed-size fallback for AR.")
        chunks_ar = chunk_fixed_size(text_ar)
        method = "fixed"

    if chunks_ar and chunks_en and method == "article":
        ar_keys, en_keys = set(chunks_ar), set(chunks_en)
        if ar_keys != en_keys:
            only_ar = sorted(ar_keys - en_keys)
            only_en = sorted(en_keys - ar_keys)
            print(
                f"  [ALIGN] AR={len(ar_keys)} articles, EN={len(en_keys)} articles — "
                f"{len(ar_keys & en_keys)} paired."
            )
            if only_ar:
                print(f"  [ALIGN] Arabic-only (no EN translation): {only_ar[:15]}")
            if only_en:
                print(f"  [ALIGN] English-only (dropped, no AR counterpart): {only_en[:15]}")
    elif chunks_en and method == "fixed":
        print("  [ALIGN] AR used fixed-size chunking — EN cannot be article-paired; EN ignored.")

    keys = list(chunks_ar.keys()) or list(chunks_en.keys())
    if not keys:
        overview_point = build_overview_point(doc)
        if overview_point:
            _delete_document(canonical_id)
            qdrant.upsert(collection_name=COLLECTION_NAME, points=[overview_point])
            print("  [INFO] No article chunks — indexed overview metadata only.")
            return 1, "overview-only"
        print(f"  [WARN] No content extracted for {canonical_id}.")
        return 0, "empty"

    overrides = doc.get("article_overrides", {})
    doc_points = []
    overview_point = build_overview_point(doc)
    prefix = build_vector_prefix(doc)
    if overview_point:
        doc_points.append(overview_point)

    for key in keys:
        content_ar = chunks_ar.get(key, "")
        content_en = chunks_en.get(key, "English translation pending/unavailable.")
        meta_lines = build_article_metadata_lines(doc, key)
        body_parts = [prefix] if prefix else []
        if meta_lines:
            body_parts.append(meta_lines)
        body_parts.append(build_vector_body(content_ar, content_en))
        combined = "\n".join(body_parts)
        vector = get_model().encode(combined).tolist()

        ov = overrides.get(str(key), {})
        art_status = ov.get("status", status)
        payload = build_law_payload(
            doc,
            article_number=key,
            text_arabic=content_ar,
            text_english=content_en,
            domain=domain,
            status=art_status,
            overrides={
                "amended_by": ov.get("amended_by", doc.get("amended_by", [])),
                "effective_date": ov.get("effective_date", doc.get("effective_date")),
                "superseded_by": ov.get("superseded_by", doc.get("superseded_by")),
                "note": ov.get("note"),
            },
        )
        doc_points.append(
            PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{canonical_id}_{key}")),
                vector=vector,
                payload=payload,
            )
        )

    _delete_document(canonical_id)
    for i in range(0, len(doc_points), 128):
        qdrant.upsert(collection_name=COLLECTION_NAME, points=doc_points[i : i + 128])

    print(f"  [OK] {len(doc_points)} chunk(s) via {method} chunking ({status}).")
    if overrides:
        applied = [k for k in overrides if str(k) in keys]
        missing = [k for k in overrides if str(k) not in keys]
        print(f"  [LIFECYCLE] {len(applied)} article override(s) applied.")
        if missing:
            print(f"  [LIFECYCLE] WARNING: overrides for non-existent articles: {missing}")
    return len(doc_points), f"{method}/{status}"


def _filter_by_canonical_ids(documents: list[dict], canonical_ids: list[str] | None) -> list[dict]:
    if not canonical_ids:
        return documents
    wanted = set(canonical_ids)
    picked = [d for d in documents if d.get("canonical_id") in wanted]
    missing = wanted - {d.get("canonical_id") for d in picked}
    if missing:
        print(f">>> WARNING: canonical_id(s) not in manifest: {sorted(missing)}")
    print(f">>> Single-law mode: {len(picked)} document(s) selected")
    return picked


def run_pipeline(
    manifest_path: str = DEFAULT_MANIFEST_PATH,
    recreate: bool = False,
    prune: bool = False,
    documents: list[dict] | None = None,
    strict_validation: bool = True,
    incremental: bool = False,
):
    if documents is None:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        if isinstance(manifest, list):
            documents = manifest
        else:
            documents = manifest.get("documents", [])
            if isinstance(documents, dict):
                documents = list(documents.values())

    errors, warnings = _validate_documents(documents, strict=strict_validation)
    _print_validation(errors, warnings)
    if errors:
        print(">>> Aborting: fix the validation errors above before ingesting.")
        return

    ensure_collection(recreate=recreate)
    _ensure_payload_indexes()

    sync_state_file = "data/sync_state.json"
    sync_state = {"last_run": "", "processed_documents": {}}
    if incremental and os.path.exists(sync_state_file):
        try:
            with open(sync_state_file, "r", encoding="utf-8") as f:
                sync_state = json.load(f)
        except json.JSONDecodeError:
            print(">>> Warning: Failed to read sync_state.json. Proceeding as if empty.")

    manifest_ids = {d["canonical_id"] for d in documents}
    total_upserted = 0
    summary = []
    
    docs_to_process = []
    
    for doc in documents:
        doc_hash = hashlib.md5(json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()
        cid = doc["canonical_id"]
        
        if incremental and cid in sync_state["processed_documents"]:
            if sync_state["processed_documents"][cid] == doc_hash:
                continue # Skip unmodified documents
                
        docs_to_process.append((doc, doc_hash))

    if incremental:
        print(f">>> Incremental mode: {len(docs_to_process)} / {len(documents)} documents need updating.")

    for doc, doc_hash in docs_to_process:
        count, method = process_document(doc)
        total_upserted += count
        summary.append((doc["canonical_id"], count, method))
        if incremental:
            sync_state["processed_documents"][doc["canonical_id"]] = doc_hash

    if prune:
        print("\n>>> Pruning legislation documents no longer in the ingest set...")
        prune_orphans(manifest_ids, document_type="legislation")

    if total_upserted:
        print(f"\n>>> Ingestion complete. {total_upserted} nodes synced. Vector engine online.")
    else:
        print(">>> No data processed. Check your source files and regex patterns.")

    print("\n================ INGESTION SUMMARY ================")
    print(f"  Documents processed: {len(summary)}")
    ok = sum(1 for _, c, _ in summary if c > 0)
    print(f"  With content        : {ok}")
    print(f"  Total chunks        : {total_upserted}")
    skipped = [(cid, m) for cid, c, m in summary if c == 0]
    if skipped and len(skipped) <= 20:
        for cid, method in skipped:
            print(f"  skipped: {cid} ({method})")
    elif skipped:
        print(f"  skipped: {len(skipped)} documents (see logs above)")
    print("==================================================")
    
    if incremental:
        from datetime import datetime
        sync_state["last_run"] = datetime.utcnow().isoformat() + "Z"
        with open(sync_state_file, "w", encoding="utf-8") as f:
            json.dump(sync_state, f, indent=2)
        print(f">>> Saved sync state to {sync_state_file}")
        
        if docs_to_process:
            # AFTER (robust version)
            import importlib.util, pathlib
            _pu_path = pathlib.Path(__file__).resolve().parent / "pack_updater.py"
            _spec = importlib.util.spec_from_file_location("pack_updater", _pu_path)
            _pu = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_pu)
            update_packs_with_new_docs = _pu.update_packs_with_new_docs

            new_docs = [doc for doc, _ in docs_to_process]
            update_packs_with_new_docs(new_docs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Syrian legal corpus ETL → Qdrant")
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST_PATH, help="Path to legislation_master.json")
    parser.add_argument(
        "--case-law",
        action="store_true",
        help="Ingest case_law_manifest.json judgments (GA Cassation) into Qdrant",
    )
    parser.add_argument(
        "--case-law-manifest",
        default="data/case_law_manifest.json",
        help="Path to case law manifest JSON",
    )
    parser.add_argument(
        "--translate-case-law",
        action="store_true",
        help="Translate all EN principles to Arabic (LLM) before --case-law ingest",
    )
    parser.add_argument(
        "--official-sources",
        action="store_true",
        help="Ingest official gazette + decree exports from data/official_sources/",
    )
    parser.add_argument(
        "--build-official-manifest",
        action="store_true",
        help="Rebuild official source manifests before --official-sources ingest",
    )
    parser.add_argument("--recreate", action="store_true", help="Drop and rebuild the whole collection")
    parser.add_argument("--incremental", action="store_true", help="Only process documents whose hash has changed since the last run")
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Delete legislation no longer in the ingest set (never removes case_law points)",
    )
    parser.add_argument("--validate", action="store_true", help="Validate and exit (no ingestion)")
    parser.add_argument(
        "--validate-schema",
        action="store_true",
        help="Validate manifest fields against config/legal_node_schema.yaml",
    )
    parser.add_argument("--inspect", metavar="CANONICAL_ID", help="Dump extraction diagnostics for one law and exit")
    parser.add_argument(
        "--canonical-id",
        action="append",
        dest="canonical_ids",
        metavar="ID",
        help="Ingest only these canonical_id(s); may be repeated",
    )
    args = parser.parse_args()

    if args.case_law:
        import subprocess
        import sys
        from pathlib import Path

        if args.translate_case_law:
            script = Path(__file__).resolve().parents[1] / "scripts" / "translate_case_principles.py"
            if not script.exists():
                script = Path("/app/scripts/translate_case_principles.py")
            print(f">>> [CASE LAW] Translating principles via {script} ...")
            rc = subprocess.call([sys.executable, str(script), "--all"])
            if rc != 0:
                print(f">>> [CASE LAW] Translation finished with errors (exit {rc}); continuing ingest.")

        ing_dir = Path(__file__).resolve().parent
        if str(ing_dir) not in sys.path:
            sys.path.insert(0, str(ing_dir))
        from pipeline import ingest_case_law

        ensure_collection(recreate=False)
        manifest = args.case_law_manifest
        if not Path(manifest).is_absolute() and not Path(manifest).exists():
            alt = Path(__file__).resolve().parents[1] / manifest
            if alt.exists():
                manifest = str(alt)
        ingest_case_law(manifest)
        raise SystemExit(0)

    if args.official_sources:
        import subprocess
        import sys
        from pathlib import Path

        if args.build_official_manifest:
            script = Path(__file__).resolve().parents[1] / "scripts" / "build_official_sources_manifest.py"
            if not script.exists():
                script = Path("/app/scripts/build_official_sources_manifest.py")
            print(f">>> [OFFICIAL] Building manifests via {script} ...")
            subprocess.call([sys.executable, str(script)])

        ing_dir = Path(__file__).resolve().parent
        if str(ing_dir) not in sys.path:
            sys.path.insert(0, str(ing_dir))
        from pipeline import ingest_official_sources

        ensure_collection(recreate=False)
        ingest_official_sources()
        raise SystemExit(0)

    if args.inspect:
        inspect_document(args.manifest, args.inspect)
        raise SystemExit(0)

    if args.validate_schema:
        raise SystemExit(validate_schema_cli(args.manifest))

    if args.validate:
        with open(args.manifest, "r", encoding="utf-8") as f:
            errors, warnings = validate_manifest(json.load(f))
        _print_validation(errors, warnings)
        raise SystemExit(1 if errors else 0)

    manifest_data = json.load(open(args.manifest, encoding="utf-8"))
    if isinstance(manifest_data, list):
        docs_field = manifest_data
    else:
        docs_field = manifest_data.get("documents", [])
    if isinstance(docs_field, dict):
        docs_field = list(docs_field.values())
    run_pipeline(
        manifest_path=args.manifest,
        recreate=args.recreate,
        prune=args.prune,
        strict_validation=True,
        incremental=args.incremental,
        documents=_filter_by_canonical_ids(
            docs_field,
            args.canonical_ids,
        ) if args.canonical_ids else None,
    )

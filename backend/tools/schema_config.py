"""Load legal_node_schema.yaml — shared field roles for ETL, PG sync, and retrieval."""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


def _repo_root() -> Path:
    p = Path(__file__).resolve()
    for ancestor in p.parents:
        if (ancestor / "config" / "legal_node_schema.yaml").is_file():
            return ancestor
    return p.parents[2]


_REPO_ROOT = _repo_root()
_DEFAULT_PATH = _REPO_ROOT / "config" / "legal_node_schema.yaml"


def _parse_yaml_list_block(lines: List[str], start_idx: int) -> tuple[List[str], int]:
    """Parse indented `- item` list starting after a `key:` line."""
    items: List[str] = []
    i = start_idx
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("- "):
            val = stripped[2:].strip().strip('"').strip("'")
            items.append(val)
            i += 1
        elif stripped == "":
            i += 1
        else:
            break
    return items, i


def _schema_from_yaml_without_pyyaml(path: Path) -> Optional[Dict[str, Any]]:
    """Line-based extraction when PyYAML is missing (supports multiple collections)."""
    if not path.is_file():
        return None
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    skip: List[str] = []
    version = "1.0"
    collections: Dict[str, Any] = {}
    runtime: Dict[str, Any] = {}
    pg: Dict[str, Any] = {}
    current_collection: Optional[str] = None
    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if stripped.startswith("version:"):
            version = stripped.split(":", 1)[1].strip().strip('"').strip("'")
        elif stripped == "skip_fields:":
            skip, i = _parse_yaml_list_block(raw_lines, i + 1)
            continue
        elif indent == 2 and stripped.endswith(":") and not stripped.startswith("-"):
            name = stripped[:-1].strip()
            if name not in ("runtime", "pg", "collections"):
                current_collection = name
                collections.setdefault(current_collection, {})
        elif current_collection and indent == 4 and stripped == "ingest_article_metadata: true":
            collections[current_collection]["ingest_article_metadata"] = True
        elif current_collection and indent == 6 and stripped in (
            "vector_prefix:", "payload:", "vector_body:", "overview_block:",
        ):
            key = stripped[:-1]
            if key == "overview_block":
                i += 1
                continue
            items, i = _parse_yaml_list_block(raw_lines, i + 1)
            collections[current_collection].setdefault("article", {})[key] = items
            continue
        elif stripped == "columns:":
            cols: Dict[str, str] = {}
            col_indent = indent
            i += 1
            while i < len(raw_lines):
                cline = raw_lines[i]
                cst = cline.strip()
                if not cst or cst.startswith("#"):
                    i += 1
                    continue
                cind = len(cline) - len(cline.lstrip())
                if cind <= col_indent:
                    break
                if ":" in cst:
                    k, v = cst.split(":", 1)
                    cols[k.strip()] = v.strip()
                i += 1
            pg.setdefault("laws", {})["columns"] = cols
            continue
        elif stripped == "status_map:":
            smap: Dict[str, str] = {}
            map_indent = indent
            i += 1
            while i < len(raw_lines):
                sline = raw_lines[i]
                sst = sline.strip()
                if not sst or sst.startswith("#"):
                    i += 1
                    continue
                sind = len(sline) - len(sline.lstrip())
                if sind <= map_indent:
                    break
                if ":" in sst:
                    k, v = sst.split(":", 1)
                    smap[k.strip()] = v.strip()
                i += 1
            pg.setdefault("laws", {})["status_map"] = smap
            continue
        elif stripped == "sources:" and indent >= 4:
            items, i = _parse_yaml_list_block(raw_lines, i + 1)
            pg.setdefault("law_amendments", {})["sources"] = items
            continue
        elif stripped.startswith("ctx_fields:") or stripped.startswith("graph_fields:"):
            key = stripped.split(":", 1)[0]
            val = stripped.split(":", 1)[1].strip().strip("[]")
            runtime[key] = [x.strip() for x in val.split(",") if x.strip()]
        i += 1
    if not skip and not collections:
        return None
    return {
        "version": version,
        "skip_fields": skip,
        "collections": collections,
        "runtime": runtime or {
            "ctx_fields": ["text_arabic", "text_english", "title_en", "title_ar"],
            "cite_fields": ["document_id", "law_number", "article_number", "title_ar", "title_en"],
            "rerank_fields": ["text_arabic", "text_english", "title_ar", "title_en", "reference"],
            "graph_fields": ["document_id", "status", "amended_by", "supersedes", "superseded_by"],
        },
        "pg": pg or {
            "laws": {
                "fts": ["title_ar", "title_en", "summary_en", "keywords"],
                "status_map": {"in_force": "active", "amended": "amended", "repealed": "repealed"},
            },
            "law_amendments": {"sources": ["amended_by", "supersedes", "superseded_by"]},
        },
    }


def _builtin_schema() -> Dict[str, Any]:
    """Minimal fallback when PyYAML is unavailable (tests/CI without deps)."""
    path = _DEFAULT_PATH
    if path.is_file():
        try:
            import yaml
            with path.open(encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if isinstance(data, dict):
                return data
        except ImportError:
            parsed = _schema_from_yaml_without_pyyaml(path)
            if parsed:
                return parsed
    json_path = path.with_suffix(".json")
    if json_path.is_file():
        return json.loads(json_path.read_text(encoding="utf-8"))
    return {
        "version": "1.0",
        "skip_fields": ["_schema", "files", "articles"],
        "collections": {
            "sovereign_legal_nodes": {
                "article": {
                    "vector_prefix": [
                        "title_en", "reference", "title_ar", "keywords", "topics",
                        "thematic_tags", "issue_area", "subtopic", "summary_en",
                        "summary_ar", "query_aliases",
                    ],
                    "vector_prefix_list_limit": {"query_aliases": 12},
                    "payload": [
                        "document_type", "document_id", "title_en", "title_ar",
                        "law_number", "year", "domain", "status", "article_number",
                        "text_arabic", "text_english",
                    ],
                    "overview_block": [],
                },
            },
        },
        "runtime": {
            "ctx_fields": ["text_arabic", "text_english", "title_en", "title_ar"],
            "cite_fields": ["document_id", "law_number", "article_number", "title_ar", "title_en"],
            "rerank_fields": ["text_arabic", "text_english", "title_ar", "title_en", "reference"],
        },
        "pg": {
            "laws": {"fts": ["title_ar", "title_en", "summary_en"], "status_map": {"in_force": "active"}},
            "law_amendments": {"sources": ["amended_by"]},
        },
    }


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        import yaml
    except ImportError:
        if path == _DEFAULT_PATH:
            return _builtin_schema()
        logger.warning("PyYAML not installed; schema config unavailable")
        return {}
    if not path.is_file():
        logger.warning("Schema config not found: %s", path)
        return _builtin_schema() if path == _DEFAULT_PATH else {}
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def load_schema(config_path: Optional[str] = None) -> Dict[str, Any]:
    path = Path(config_path) if config_path else _DEFAULT_PATH
    return _load_yaml(path)


def _legal_collection(schema: Dict[str, Any]) -> Dict[str, Any]:
    return (schema.get("collections") or {}).get("sovereign_legal_nodes") or {}


def _guides_collection(schema: Dict[str, Any]) -> Dict[str, Any]:
    return (schema.get("collections") or {}).get("business_guides") or {}


def _named_collection(schema: Dict[str, Any], name: str) -> Dict[str, Any]:
    return (schema.get("collections") or {}).get(name) or {}


def vector_body_fields(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_legal_collection(s).get("article") or {})
    return list(article.get("vector_body") or ["text_arabic", "text_english"])


def guide_vector_prefix_fields(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_guides_collection(s).get("article") or {})
    return list(article.get("vector_prefix") or [])


def guide_vector_body_fields(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_guides_collection(s).get("article") or {})
    return list(article.get("vector_body") or ["text_en", "text_ar"])


def guide_payload_field_names(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_guides_collection(s).get("article") or {})
    return list(article.get("payload") or [])


def collection_vector_prefix_fields(
    collection_name: str,
    schema: Optional[Dict[str, Any]] = None,
) -> List[str]:
    s = schema or load_schema()
    article = (_named_collection(s, collection_name).get("article") or {})
    return list(article.get("vector_prefix") or [])


def collection_vector_body_fields(
    collection_name: str,
    schema: Optional[Dict[str, Any]] = None,
) -> List[str]:
    s = schema or load_schema()
    article = (_named_collection(s, collection_name).get("article") or {})
    return list(article.get("vector_body") or [])


def collection_payload_field_names(
    collection_name: str,
    schema: Optional[Dict[str, Any]] = None,
) -> List[str]:
    s = schema or load_schema()
    article = (_named_collection(s, collection_name).get("article") or {})
    return list(article.get("payload") or [])


def allowed_manifest_statuses(schema: Optional[Dict[str, Any]] = None) -> set[str]:
    return set(pg_status_map(schema).keys())


def allowed_manifest_domains(schema: Optional[Dict[str, Any]] = None) -> set[str]:
    try:
        from tools.retrieval_config import legal_filter_domains
        domains = set(legal_filter_domains())
    except ImportError:
        domains = set()
    domains.update({
        "constitutional", "civil", "personal_status", "criminal", "labor",
        "commercial", "financial", "tax", "administrative", "investment",
        "infrastructure", "intellectual_property", "general", "property",
    })
    return domains


def skip_fields(schema: Optional[Dict[str, Any]] = None) -> Set[str]:
    s = schema or load_schema()
    return set(s.get("skip_fields") or [])


def vector_prefix_fields(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_legal_collection(s).get("article") or {})
    return list(article.get("vector_prefix") or [])


def vector_prefix_limits(schema: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
    s = schema or load_schema()
    article = (_legal_collection(s).get("article") or {})
    return dict(article.get("vector_prefix_list_limit") or {})


def payload_field_names(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    article = (_legal_collection(s).get("article") or {})
    return list(article.get("payload") or [])


def overview_block_spec(schema: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    s = schema or load_schema()
    article = (_legal_collection(s).get("article") or {})
    return list(article.get("overview_block") or [])


def runtime_fields(role: str, schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    return list((s.get("runtime") or {}).get(f"{role}_fields") or [])


def pg_laws_columns(schema: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    s = schema or load_schema()
    return dict(((s.get("pg") or {}).get("laws") or {}).get("columns") or {})


def pg_fts_fields(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    return list(((s.get("pg") or {}).get("laws") or {}).get("fts") or ["title_ar", "title_en"])


def pg_status_map(schema: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    s = schema or load_schema()
    return dict(((s.get("pg") or {}).get("laws") or {}).get("status_map") or {})


def pg_amendment_sources(schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    return list(((s.get("pg") or {}).get("law_amendments") or {}).get("sources") or ["amended_by"])


def schema_version(schema: Optional[Dict[str, Any]] = None) -> str:
    s = schema or load_schema()
    return str(s.get("version", "1.0"))


def ingest_article_metadata_enabled(schema: Optional[Dict[str, Any]] = None) -> bool:
    s = schema or load_schema()
    node = (s.get("collections") or {}).get("sovereign_legal_nodes") or {}
    return bool(node.get("ingest_article_metadata"))


def build_article_metadata_lines(
    doc: Dict[str, Any],
    article_key: str,
    schema: Optional[Dict[str, Any]] = None,
) -> str:
    """Optional nested articles.* fields appended to article embedding text."""
    if not ingest_article_metadata_enabled(schema):
        return ""
    articles = doc.get("articles") or {}
    if not isinstance(articles, dict):
        return ""
    art = articles.get(str(article_key)) or {}
    lines: List[str] = []
    for label, field in (
        ("Keywords EN", "keywords_en"),
        ("Summary EN", "article_summary_en"),
        ("Keywords AR", "keywords_ar"),
        ("Summary AR", "article_summary_ar"),
    ):
        val = art.get(field)
        if not val:
            continue
        text = ", ".join(str(v) for v in val) if isinstance(val, list) else str(val)
        if text.strip():
            lines.append(f"{label}: {text}")
    return "\n".join(lines)


def build_vector_body(
    text_arabic: str = "",
    text_english: str = "",
    *,
    schema: Optional[Dict[str, Any]] = None,
) -> str:
    """Compose embed body from schema vector_body fields."""
    s = schema or load_schema()
    labels = {
        "text_arabic": "Arabic",
        "text_english": "English",
        "text_ar": "Arabic",
        "text_en": "English",
    }
    values = {
        "text_arabic": text_arabic,
        "text_english": text_english,
        "text_ar": text_arabic,
        "text_en": text_english,
    }
    lines: List[str] = []
    for field in vector_body_fields(s):
        label = labels.get(field, field.replace("_", " ").title())
        val = values.get(field, "")
        if val:
            lines.append(f"{label}: {val}")
    if not lines and (text_arabic or text_english):
        if text_arabic:
            lines.append(f"Arabic: {text_arabic}")
        if text_english:
            lines.append(f"English: {text_english}")
    return "\n".join(lines)


def _prefix_from_fields(doc: Dict[str, Any], fields: List[str]) -> str:
    parts: List[str] = []
    for field in fields:
        val = doc.get(field)
        if not val:
            continue
        if isinstance(val, list):
            parts.append(", ".join(str(v) for v in val))
        else:
            parts.append(str(val))
    return " | ".join(parts)


def build_guide_embed_text(
    guide: Dict[str, Any],
    *,
    body_text: str,
    section: Optional[Dict[str, Any]] = None,
    schema: Optional[Dict[str, Any]] = None,
) -> str:
    """Build guide chunk embedding text from schema vector_prefix + body."""
    s = schema or load_schema()
    merged = dict(guide)
    if section:
        merged.update({k: v for k, v in section.items() if v is not None})
    prefix = _prefix_from_fields(merged, guide_vector_prefix_fields(s))
    body_fields = guide_vector_body_fields(s)
    body_labels = {"text_en": "English", "text_ar": "Arabic"}
    body_lines: List[str] = []
    for field in body_fields:
        if field in ("text_en", "text_english"):
            val = body_text
        elif field in ("text_ar", "text_arabic"):
            val = merged.get("text_ar") or merged.get("text_arabic", "")
        else:
            val = merged.get(field, "")
        if val:
            label = body_labels.get(field, field.replace("_", " ").title())
            body_lines.append(f"{label}: {val}")
    body = "\n".join(body_lines) if body_lines else body_text
    if prefix:
        return f"{prefix}\n{body}"
    return body


def build_guide_payload(
    guide: Dict[str, Any],
    *,
    chunk_id: str,
    body_text: str,
    section: Optional[Dict[str, Any]] = None,
    schema: Optional[Dict[str, Any]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble Qdrant payload for a business guide chunk."""
    s = schema or load_schema()
    sec = section or {}
    doc_id = guide.get("doc_id") or guide.get("canonical_id", "")
    summary_en = sec.get("chunk_summary_en") or guide.get("summary_en", "")
    summary_ar = sec.get("chunk_summary_ar") or guide.get("summary_ar", "")
    text_ar = sec.get("text_ar") or guide.get("text_ar", "")
    payload: Dict[str, Any] = {
        "document_type": "sector_guide",
        "doc_id": doc_id,
        "canonical_id": guide.get("canonical_id", doc_id),
        "document_id": guide.get("canonical_id", doc_id),
        "guide_type": guide.get("guide_type", "sector_guide"),
        "title_en": guide.get("title_en", ""),
        "title_ar": guide.get("title_ar", ""),
        "sector": guide.get("sector", ""),
        "domain": guide.get("domain", ""),
        "status": guide.get("status", "in_force"),
        "chunk_id": chunk_id,
        "chunk_title_en": sec.get("chunk_title_en", ""),
        "chunk_title_ar": sec.get("chunk_title_ar", ""),
        "summary_en": summary_en,
        "summary_ar": summary_ar,
        "text_en": body_text,
        "text_ar": text_ar,
        "text_english": body_text,
        "text_arabic": text_ar,
        "keywords_en": sec.get("keywords_en") or guide.get("keywords_en", []),
        "keywords_ar": sec.get("keywords_ar") or guide.get("keywords_ar", []),
        "access_tier": guide.get("access_tier", "public"),
        "query_aliases": guide.get("query_aliases", []),
    }
    for field in guide_payload_field_names(s):
        if field in payload:
            continue
        if field in guide:
            payload[field] = guide[field]
    if extra:
        payload.update(extra)
    return payload


def build_case_law_embed_text(judgment: Dict[str, Any], schema: Optional[Dict[str, Any]] = None) -> str:
    s = schema or load_schema()
    principle = (judgment.get("principle") or "").strip()
    principle_ar = (judgment.get("principle_ar") or "").strip()
    prefix = _prefix_from_fields(judgment, collection_vector_prefix_fields("case_law", s))
    body_fields = collection_vector_body_fields("case_law", s) or ["text_english", "text_arabic"]
    body_lines: List[str] = []
    for field in body_fields:
        if field in ("text_english", "principle_en"):
            val = principle
        elif field in ("text_arabic", "principle_ar"):
            val = principle_ar
        else:
            val = judgment.get(field, "")
        if val:
            label = "English" if "en" in field else "Arabic" if "ar" in field else field
            body_lines.append(f"{label}: {val}")
    body = "\n".join(body_lines) if body_lines else principle
    if prefix:
        return f"{prefix}\n{body}".strip()
    return body


def build_case_law_payload(judgment: Dict[str, Any], schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    s = schema or load_schema()
    cid = judgment["canonical_id"]
    principle = (judgment.get("principle") or "").strip()
    principle_ar = (judgment.get("principle_ar") or "").strip()
    payload: Dict[str, Any] = {
        "document_type": "case_law",
        "document_id": cid,
        "judgment_number": judgment.get("judgment_number", ""),
        "subject_area": judgment.get("subject_area", ""),
        "title_en": judgment.get("title_en", ""),
        "title_ar": judgment.get("title_ar", ""),
        "text_arabic": principle_ar,
        "text_english": principle,
        "principle_en": principle,
        "principle_ar": principle_ar,
        "article_number": "judgment",
        "domain": judgment.get("domain", "general"),
        "status": judgment.get("status", "in_force"),
    }
    for field in collection_payload_field_names("case_law", s):
        if field in payload:
            continue
        if judgment.get(field) is not None:
            payload[field] = judgment[field]
    return payload


def build_official_embed_text(
    doc: Dict[str, Any],
    body: str,
    schema: Optional[Dict[str, Any]] = None,
) -> str:
    s = schema or load_schema()
    prefix = _prefix_from_fields(doc, collection_vector_prefix_fields("official_sources", s))
    body_fields = collection_vector_body_fields("official_sources", s) or ["text_arabic"]
    body_lines: List[str] = []
    for field in body_fields:
        val = body if field == "text_arabic" else doc.get(field, "")
        if val:
            label = "Arabic" if "arabic" in field or field == "text_ar" else field
            body_lines.append(f"{label}: {val}")
    embed_body = "\n".join(body_lines) if body_lines else body
    if prefix:
        return f"{prefix}\n{embed_body}".strip()
    return embed_body


def build_official_payload(
    doc: Dict[str, Any],
    *,
    article_number: str,
    body: str,
    schema: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    s = schema or load_schema()
    cid = doc["canonical_id"]
    payload: Dict[str, Any] = {
        "document_type": doc.get("document_type", "official_instrument"),
        "document_id": cid,
        "title_ar": doc.get("title_ar", ""),
        "title_en": doc.get("title_en", ""),
        "law_number": doc.get("law_number") or "",
        "year": doc.get("year"),
        "article_number": article_number,
        "text_arabic": body,
        "text_english": doc.get("text_english", ""),
        "instrument_type": doc.get("instrument_type", ""),
        "issuer": doc.get("issuer", ""),
        "promulgation_date": doc.get("promulgation_date", ""),
        "status": doc.get("status", "in_force"),
        "domain": doc.get("domain", "administrative"),
    }
    for field in collection_payload_field_names("official_sources", s):
        if field in payload:
            continue
        if doc.get(field) is not None:
            payload[field] = doc[field]
    return payload


def _field_value(doc: Dict[str, Any], field: str) -> Any:
    return doc.get(field)


def _format_field_value(val: Any, *, join: bool = False) -> Optional[str]:
    if val is None:
        return None
    if join and isinstance(val, list):
        return ", ".join(str(v) for v in val if v)
    if isinstance(val, list):
        return ", ".join(str(v) for v in val)
    return str(val)


def build_vector_prefix(doc: Dict[str, Any], schema: Optional[Dict[str, Any]] = None) -> str:
    """Build embedding prefix from config field list."""
    s = schema or load_schema()
    limits = vector_prefix_limits(s)
    parts: List[str] = []
    for field in vector_prefix_fields(s):
        val = _field_value(doc, field)
        if not val:
            continue
        if isinstance(val, list):
            cap = limits.get(field)
            items = val[:cap] if cap else val
            parts.append(", ".join(str(v) for v in items))
        else:
            parts.append(str(val))
    return " | ".join(parts)


def build_overview_lines(doc: Dict[str, Any], schema: Optional[Dict[str, Any]] = None) -> List[str]:
    s = schema or load_schema()
    register = {k: doc.get(k) for k in payload_field_names(s) if doc.get(k) is not None}
    heading = doc.get("title_official_en") or doc.get("title_en", "")
    ref = doc.get("reference") or doc.get("canonical_id", "")
    lines = [f"{heading} ({ref})"]
    if doc.get("title_ar"):
        lines.append(str(doc["title_ar"]))
    for spec in overview_block_spec(s):
        field = spec.get("field", "")
        label = spec.get("label", field)
        alt = spec.get("alt")
        val = register.get(field) or doc.get(field)
        if val is None and alt:
            val = register.get(alt) or doc.get(alt)
        if spec.get("join") and isinstance(val, list):
            val = ", ".join(str(v) for v in val)
        formatted = _format_field_value(val)
        if formatted:
            lines.append(f"{label}: {formatted}")
    return lines


def build_law_payload(
    doc: Dict[str, Any],
    *,
    article_number: str,
    text_arabic: str = "",
    text_english: str = "",
    domain: Optional[str] = None,
    status: Optional[str] = None,
    overrides: Optional[Dict[str, Any]] = None,
    schema: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble Qdrant payload from manifest doc + article chunk."""
    s = schema or load_schema()
    ov = overrides or {}
    canonical_id = doc["canonical_id"]
    payload: Dict[str, Any] = {
        "document_type": doc.get("document_type", "legislation"),
        "document_id": canonical_id,
        "article_number": article_number,
        "text_arabic": text_arabic,
        "text_english": text_english,
        "domain": domain or doc.get("domain") or "general",
        "status": status or doc.get("status", "in_force"),
    }
    for field in payload_field_names(s):
        if field in payload:
            continue
        if field in ov:
            payload[field] = ov[field]
        elif doc.get(field) is not None:
            payload[field] = doc.get(field)
    if ov.get("note"):
        payload["amendment_note"] = ov.get("note")
    for key in ("effective_date", "amended_by", "superseded_by"):
        if ov.get(key) is not None:
            payload[key] = ov[key]
    return payload


def _collect_manifest_keys(doc: Dict[str, Any], prefix: str = "") -> Set[str]:
    """Collect top-level manifest keys only (nested dicts are not flattened)."""
    return {k for k in doc.keys() if not k.startswith("_")}


def validate_manifest_schema(
    manifest: Dict[str, Any],
    schema: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], List[str]]:
    """Return (errors, warnings) for manifest field coverage vs schema."""
    s = schema or load_schema()
    if not s:
        return ["schema config not loaded"], []
    skip = skip_fields(s)
    known: Set[str] = set(skip)
    known.update(vector_prefix_fields(s))
    known.update(payload_field_names(s))
    for spec in overview_block_spec(s):
        field = spec.get("field")
        if field:
            known.add(str(field))
        alt = spec.get("alt")
        if alt:
            known.add(str(alt))
    known.update({
        "canonical_id", "text_raw", "article_overrides", "files",
        "law_number", "year", "description_en", "issuing_authority", "issuer",
    })

    errors: List[str] = []
    warnings: List[str] = []
    docs = manifest.get("documents") or []
    if not docs:
        return ["manifest has no documents"], warnings

    for doc in docs[:50]:
        cid = doc.get("canonical_id", "?")
        for key in _collect_manifest_keys(doc):
            if key in skip or key.startswith("_"):
                continue
            if key not in known:
                errors.append(f"{cid}: unclassified top-level field '{key}'")

    return errors, warnings


def validate_schema_cli(manifest_path: str) -> int:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    errors, warnings = validate_manifest_schema(manifest)
    for w in warnings[:20]:
        print(f"WARN: {w}")
    if len(warnings) > 20:
        print(f"WARN: ... and {len(warnings) - 20} more")
    for e in errors:
        print(f"ERROR: {e}")
    if errors:
        return 1
    print(f"PASS: schema validation ({len(warnings)} warnings)")
    return 0

"""List / summarize catalog queries over thematic law packs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.rag.query_normalize import normalize_query, normalized_tokens

_CATALOG_MARKERS = (
    "list", "summarize", "summarise", "summary", "brief", "overview",
    "enumerate", "inventory", "catalogue", "catalog",
    "what laws", "which laws", "laws related", "law related",
    "marsoom", "decree related", "decrees related",
    "قائمة", "اذكر", "عدد", "لائحة", "ما هي القوانين", "ما القوانين",
    "القوانين المتعلقة", "المراسيم المتعلقة", "لخص", "ملخص",
)

_ELIGIBILITY_MARKERS = (
    "can non-syrian", "can foreign", "can foreigners", "are non-syrian",
    "allowed to own", "able to own", "permitted to", "prohibited",
    "not allowed", "restricted", "which industries", "which sectors",
    "هل يجوز", "هل يستطيع", "هل يمكن", "مسموح", "ممنوع", "محظور",
    "غير مسموح", "يحق للأجنبي", "يحق لغير السوري",
)





# Unmatched SYRIA.LAW profile (Decree 10/1986) — keep in catalog until catalog match exists
_SUPPLEMENT_ENTRIES = [
    {
        "canonical_id": "SYR_DECREE_10_1986_AGRICULTURAL_INVESTMENT",
        "subtopic": "Agricultural Investment Law",
        "reference": "Legislative Decree 10/1986",
        "summary_en": (
            "Provides for agricultural-sector investment projects via joint-stock companies "
            "with state and private partners; tax exemptions up to seven years after first profitable year."
        ),
        "summary_ar": "المرسوم التشريعي 10 لعام 1986 — الاستثمار الزراعي",
        "thematic_tags": ["investment_laws", "agriculture"],
        "query_aliases": ["Legislative Decree 10/1986", "Agricultural Investment Law"],
    },
]


@dataclass
class CatalogScope:
    topic_key: str
    pack_ids: list[str]
    foreign: bool = False
    investment: bool = False
    sectors: list[str] = field(default_factory=list)
    eligibility: bool = False
    include_restrictions: bool = False


@dataclass
class CatalogEntry:
    canonical_id: str
    subtopic: str
    reference: str
    summary_en: str
    summary_ar: str
    issue_area: str
    score: float = 0.0


def is_catalog_query(query: str) -> bool:
    q = normalize_query(query).lower()
    raw = query.lower()
    return any(m in q or m in raw for m in _CATALOG_MARKERS)


def is_eligibility_query(query: str) -> bool:
    q = normalize_query(query).lower()
    raw = query.lower()
    return any(m in q or m in raw for m in _ELIGIBILITY_MARKERS)


def should_use_catalog(query: str) -> bool:
    return is_catalog_query(query) or is_eligibility_query(query)


def _detect_sectors(tokens: set[str], text: str) -> list[str]:
    sectors: list[str] = []
    for sector, kws in _get_sector_keywords().items():
        if any(kw in text or kw in tokens for kw in kws):
            sectors.append(sector)
    return sectors


def resolve_catalog_scope(query: str) -> CatalogScope:
    normalized = normalize_query(query)
    text = normalized.lower()
    tokens = normalized_tokens(query)

    foreign = any(
        k in text or k in tokens
        for k in ("foreign", "non-syrian", "non syrian", "أجنب", "اجنب", "غير سوري")
    )
    investment = any(k in text or k in tokens for k in ("investment", "invest", "استثمار", "مستثمر"))
    sectors = _detect_sectors(tokens, text)
    eligibility = is_eligibility_query(query)

    restrictions_focus = any(
        k in text or k in tokens
        for k in ("industr", "sector", "profession", "not allowed", "prohibited", "restricted", "ممنوع", "محظور", "مسموح")
    ) and foreign and not investment

    property_focus = "property" in sectors or any(
        k in text for k in ("property", "real estate", "ملكية", "عقار", "سكن")
    )
    agriculture_focus = "agriculture" in sectors
    manufacturing_focus = "manufacturing" in sectors

    if restrictions_focus and not property_focus and not agriculture_focus and not manufacturing_focus:
        topic_key = "foreign_restrictions"
    elif foreign and investment and agriculture_focus:
        topic_key = "foreign_investment_agriculture"
    elif foreign and investment and manufacturing_focus:
        topic_key = "foreign_investment_manufacturing"
    elif foreign and investment and property_focus:
        topic_key = "foreign_investment_property"
    elif foreign and investment:
        topic_key = "foreign_investment_general"
    elif foreign and property_focus:
        topic_key = "foreign_ownership"
    elif property_focus or (not sectors and "property" in text):
        topic_key = "property"
    elif investment:
        topic_key = "foreign_investment_general"
    else:
        topic_key = "property"

    pack_ids = list(_get_topic_packs().get(topic_key, ["PROPERTY_LAW", "HLP"]))
    include_restrictions = foreign and (
        eligibility
        or topic_key == "foreign_restrictions"
        or any(k in text for k in ("industr", "sector", "profession", "allowed", "prohibited", "ممنوع"))
    )

    return CatalogScope(
        topic_key=topic_key,
        pack_ids=pack_ids,
        foreign=foreign,
        investment=investment,
        sectors=sectors,
        eligibility=eligibility,
        include_restrictions=include_restrictions,
    )


def _entry_blob(entry: dict) -> str:
    parts = [
        entry.get("subtopic") or "",
        entry.get("summary_en") or "",
        entry.get("summary_ar") or "",
        " ".join(entry.get("query_aliases") or []),
        " ".join(entry.get("thematic_tags") or []),
    ]
    return " ".join(parts).lower()


def _score_entry(entry: dict, scope: CatalogScope) -> float:
    blob = _entry_blob(entry)
    score = 0.0
    cid = entry.get("canonical_id") or ""

    priority = _get_priority_ids().get(scope.topic_key, [])
    if cid in priority or any(cid in expand_document_ids([p]) for p in priority):
        score += 20.0

    if scope.foreign and any(k in blob for k in ("foreign", "non-syrian", "أجنب", "غير سوري", "abroad")):
        score += 8.0
    if scope.investment and any(k in blob for k in ("invest", "investor", "استثمار", "incentive", "exemption")):
        score += 6.0

    for sector in scope.sectors:
        for kw in _get_sector_keywords().get(sector, ()):
            if kw in blob:
                score += 5.0

    if scope.topic_key == "property" and any(k in blob for k in ("property", "land", "real estate", "rent", "housing", "ملكية", "عقار")):
        score += 3.0

    if scope.foreign and scope.investment and scope.topic_key.startswith("foreign_investment"):
        score += 2.0

    if scope.topic_key == "foreign_investment_property" and "agricultur" in blob:
        score -= 4.0

    return score


def collect_catalog_entries(scope: CatalogScope) -> list[CatalogEntry]:
    wanted = set(scope.pack_ids)
    seen: set[str] = set()
    rows: list[CatalogEntry] = []

    def _add(entry: dict, issue_area: str) -> None:
        cid = entry.get("canonical_id")
        if not cid or cid in seen:
            return
        score = _score_entry(entry, scope)
        if score <= 0 and scope.topic_key not in ("property", "foreign_restrictions"):
            return
        if scope.topic_key == "property" and score <= 0:
            score = 1.0
        if scope.topic_key == "foreign_restrictions" and score <= 0:
            return
        seen.add(cid)
        ref = ""
        for alias in entry.get("query_aliases") or []:
            if re.search(r"\d+\s*/\s*\d{4}", str(alias)):
                ref = str(alias)
                break
        if not ref:
            ref = (entry.get("query_aliases") or [""])[0]
        rows.append(
            CatalogEntry(
                canonical_id=cid,
                subtopic=str(entry.get("subtopic") or cid),
                reference=ref,
                summary_en=str(entry.get("summary_en") or "")[:420],
                summary_ar=str(entry.get("summary_ar") or ""),
                issue_area=issue_area,
                score=score,
            )
        )

    for pack in _load_packs():
        if pack.get("issue_area") not in wanted:
            continue
        for entry in pack.get("entries") or []:
            _add(entry, pack.get("issue_area", ""))

    for entry in _SUPPLEMENT_ENTRIES:
        tags = " ".join(entry.get("thematic_tags") or [])
        if scope.topic_key.endswith("agriculture") or "agriculture" in scope.sectors:
            _add(entry, "INVESTMENT_LAWS")
        elif "investment" in tags and scope.investment:
            _add(entry, "INVESTMENT_LAWS")

    rows.sort(key=lambda r: (-r.score, r.subtopic))
    return rows


def format_catalog_context(scope: CatalogScope, entries: list[CatalogEntry], lang: str) -> str:
    if lang == "ar":
        header = "### فهرس تشريعات ذات صلة (ملخص SYRIA.LAW / الفهرس)\n\n"
        lines = [
            f"**نطاق البحث:** {scope.topic_key.replace('_', ' ')}",
            f"**عدد القوانين/المراسيم:** {len(entries)}",
            "",
        ]
        for i, e in enumerate(entries, 1):
            summary = e.summary_ar or e.summary_en
            lines.append(f"{i}. **{e.subtopic}** ({e.reference})")
            if summary:
                lines.append(f"   - {summary[:300]}")
            lines.append("")
        if scope.include_restrictions:
            lines.append("### قيود أو مهن/قطاعات مقيدة على غير السوريين (ملخص)\n")
            for r in _get_restricted_for_foreigners():
                lines.append(f"- **{r['title_en']}** ({r['reference']}): {r['note_ar']}")
        lines.append(
            "\n> هذه قائمة مرجعية من ملخصات SYRIA.LAW — تحقق من النص العربي الرسمي قبل الاعتماد."
        )
        return header + "\n".join(lines)

    header = "### Relevant legislation index (SYRIA.LAW / catalog summaries)\n\n"
    lines = [
        f"**Scope:** {scope.topic_key.replace('_', ' ')}",
        f"**Laws / decrees listed:** {len(entries)}",
        "",
    ]
    for i, e in enumerate(entries, 1):
        lines.append(f"{i}. **{e.subtopic}** ({e.reference})")
        if e.summary_en:
            lines.append(f"   - {e.summary_en[:300]}")
        lines.append("")
    if scope.include_restrictions:
        lines.append("### Restrictions / professions mainly limited for non-Syrians (summary)\n")
        for r in _get_restricted_for_foreigners():
            lines.append(f"- **{r['title_en']}** ({r['reference']}): {r['note_en']}")
    lines.append(
        "\n> Catalog summaries from SYRIA.LAW — verify Arabic official text before relying."
    )
    return header + "\n".join(lines)


def catalog_priority_document_ids(scope: CatalogScope, entries: list[CatalogEntry], limit: int = 4) -> list[str]:
    """Top statute IDs to fetch overview chunks for alongside the catalog."""
    ids: list[str] = []
    for cid in _get_priority_ids().get(scope.topic_key, []):
        for x in expand_document_ids([cid]):
            if x not in ids:
                ids.append(x)
    for e in entries[:limit]:
        for x in expand_document_ids([e.canonical_id]):
            if x not in ids:
                ids.append(x)
    return ids[:limit]
"""Existence / 'is there a law called X' discovery without LLM."""



from app.rag.query_normalize import normalize_query

_EXISTENCE_MARKERS = (
    "هل يوجد", "هل هناك", "هل يوجد شيء", "هل هناك شيء",
    "is there", "is there such", "does such", "does a law",
    "such a thing as", "exist a law", "anything called",
)

_STRIP_PATTERNS = (
    re.compile(r"^(?:هل\s+)?(?:يوجد|هناك)\s+(?:شيء\s+)?(?:اسمه|يسمى|يسمّى)\s*", re.I),
    re.compile(r"^(?:is\s+there\s+)(?:such\s+a\s+thing\s+as\s+)?", re.I),
    re.compile(r"^(?:does\s+)(?:such\s+a\s+thing\s+as\s+)?", re.I),
    re.compile(r"^(?:anything\s+called\s+)", re.I),
    re.compile(r"^(?:something\s+called\s+)", re.I),
)


_LAW_HINTS: dict[str, str] = {
    "SYR_LAW_41_2004": "Law 41/2004",
}


def is_existence_query(query: str) -> bool:
    q = query.lower()
    raw = query
    return any(m in q or m in raw for m in _EXISTENCE_MARKERS)


def _strip_existence_wrapper(query: str) -> str:
    text = query.strip()
    for pat in _STRIP_PATTERNS:
        text = pat.sub("", text).strip()
    return text


def resolve_law_discovery(query: str) -> dict | None:
    """
    Resolve a law from existence-style questions, e.g.
    'هل يوجد شيء اسمه قانون الحدود' → Law 41/2004.
    """
    candidates = [query.strip(), _strip_existence_wrapper(query), normalize_query(query)]
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        hit = resolve_named_law(candidate)
        if hit:
            return hit

    # Colloquial alias scan (when not yet in routing index)
    q = normalize_query(query)
    q_lower = q.lower()
    best_id: str | None = None
    best_len = 0
    for cid, aliases in _get_colloquial_law_aliases().items():
        for alias in aliases:
            a = alias.strip()
            if len(a) < 4:
                continue
            if a in q or a in query or a.lower() in q_lower:
                if len(a) > best_len:
                    best_len = len(a)
                    best_id = cid

    if best_id and best_len >= 4:
        return {
            "document_id": best_id,
            "law_hint": _LAW_HINTS.get(best_id, best_id),
            "canonical_ids": expand_document_ids([best_id]),
        }

    # Regex fallback for exact citations: "المرسوم التشريعي رقم 99 لعام 2011" -> SYR_DECREE_99_2011
    # Or "القانون رقم 18 لعام 2021" -> SYR_LAW_18_2021
    import re
    match = re.search(r"(?:ال)?(قانون|مرسوم\s+(?:ال)?تشريعي|مرسوم)\s*(?:رقم\s*)?(\d+)\s*ل?عام\s*(\d{4})", q_lower)
    if match:
        instrument = match.group(1)
        num = match.group(2)
        year = match.group(3)
        prefix = "SYR_LAW" if "قانون" in instrument else "SYR_DECREE"
        doc_id = f"{prefix}_{num}_{year}"
        return {
            "document_id": doc_id,
            "law_hint": doc_id,
            "canonical_ids": expand_document_ids([doc_id]),
        }

    return None
"""Load incremental thematic packs (HLP, etc.) for scoped retrieval guidance."""


import json
import os
from pathlib import Path

import json
from pathlib import Path

_ROUTING_RULES = None

def _load_routing_rules() -> dict:
    global _ROUTING_RULES
    if _ROUTING_RULES is not None:
        return _ROUTING_RULES
    
    # Try to load from data/thematic/routing_rules.json
    rules_path = _thematic_dir() / "routing_rules.json"
    try:
        with open(rules_path, "r", encoding="utf-8") as f:
            _ROUTING_RULES = json.load(f)
    except Exception as e:
        print(f">>> Failed to load routing_rules.json: {e}")
        _ROUTING_RULES = {
            "sector_keywords": {},
            "topic_packs": {},
            "priority_ids": {},
            "restricted_for_foreigners": [],
            "colloquial_law_aliases": {}
        }
    return _ROUTING_RULES

def _get_sector_keywords():
    return _load_routing_rules().get("sector_keywords", {})

def _get_topic_packs():
    return _load_routing_rules().get("topic_packs", {})

def _get_priority_ids():
    return _load_routing_rules().get("priority_ids", {})

def _get_restricted_for_foreigners():
    return _load_routing_rules().get("restricted_for_foreigners", [])

def _get_colloquial_law_aliases():
    return _load_routing_rules().get("colloquial_law_aliases", {})



_PACKS: list[dict] | None = None
_ROUTING_INDEX: dict | None = None
_NAMED_LAWS: list[dict] | None = None

# Fallback when routing index not yet built
DOCUMENT_ID_EQUIVALENTS: dict[str, list[str]] = {
    "SYR_DECREE_29_2011": ["SYR_LAW_29_2011_COMPANIES"],
    "SYR_LAW_29_2011_COMPANIES": ["SYR_DECREE_29_2011"],
    "SYR_DECREE_114_2025": ["SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0"],
    "SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0": ["SYR_DECREE_114_2025", "SYR_LAW_18_2021"],
    "SYR_LAW_18_2021": ["SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0"],
    "SYR_LAW_11_2011": ["SYR_LAW_11_2011_FOREIGN_OWNERSHIP"],
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP": ["SYR_LAW_11_2011"],
    "SYR_LAW_4_2008": ["SYR_LAW_4_2008_ARBITRATION"],
    "SYR_LAW_4_2008_ARBITRATION": ["SYR_LAW_4_2008"],
}

_HOUSING_MARKERS = (
    "سكن", "سكني", "جمعيات", "تعاون سكن", "housing", "cooperative", "residential",
)
_COMPANY_MARKERS = ("شركات", "شركة", "companies", "company law", "companies law")

_REF_IN_ALIAS = re.compile(r"\d+\s*/\s*\d{4}")


def _thematic_dir() -> Path:
    env = os.getenv("THEMATIC_DATA_DIR")
    if env:
        return Path(env)
    for base in (Path("/app/data/thematic"), Path(__file__).resolve().parents[3] / "data" / "thematic"):
        if base.is_dir():
            return base
    return Path(__file__).resolve().parents[3] / "data" / "thematic"


def _load_routing_index() -> dict:
    global _ROUTING_INDEX
    if _ROUTING_INDEX is not None:
        return _ROUTING_INDEX

    path = _thematic_dir() / "_routing_index.json"
    if path.is_file():
        try:
            _ROUTING_INDEX = json.loads(path.read_text(encoding="utf-8"))
            return _ROUTING_INDEX
        except Exception:
            pass

    _ROUTING_INDEX = {"document_equivalents": dict(DOCUMENT_ID_EQUIVALENTS), "named_laws": []}
    return _ROUTING_INDEX


def _load_named_laws() -> list[dict]:
    global _NAMED_LAWS
    if _NAMED_LAWS is not None:
        return _NAMED_LAWS

    index = _load_routing_index()
    named = list(index.get("named_laws") or [])
    if named:
        _NAMED_LAWS = named
        return _NAMED_LAWS

    # Build from thematic packs when routing index missing
    built: list[dict] = []
    for pack in _load_packs():
        for entry in pack.get("entries") or []:
            cid = entry.get("canonical_id")
            if not cid:
                continue
            aliases = list(entry.get("query_aliases") or [])
            if entry.get("summary_ar"):
                aliases.append(str(entry["summary_ar"]))
            if entry.get("subtopic"):
                aliases.append(str(entry["subtopic"]))
            built.append({
                "canonical_id": cid,
                "law_hint": entry.get("subtopic") or cid,
                "aliases": aliases,
                "topic": pack.get("label_en"),
            })
    _NAMED_LAWS = built
    return _NAMED_LAWS


def _document_equivalents() -> dict[str, list[str]]:
    index = _load_routing_index()
    merged = dict(DOCUMENT_ID_EQUIVALENTS)
    for doc_id, rels in (index.get("document_equivalents") or {}).items():
        merged.setdefault(doc_id, [])
        for rel in rels:
            if rel not in merged[doc_id]:
                merged[doc_id].append(rel)
    return merged


def expand_document_ids(ids: list[str] | set[str]) -> list[str]:
    """Return ids plus known equivalent document_id aliases."""
    equiv = _document_equivalents()
    out: list[str] = []
    seen: set[str] = set()
    for doc_id in ids:
        for candidate in (doc_id, *(equiv.get(doc_id) or [])):
            if candidate and candidate not in seen:
                seen.add(candidate)
                out.append(candidate)
    return out


def _alias_match_score(query: str, alias: str) -> int:
    a = alias.strip()
    if len(a) < 5:
        return 0
    q = query.strip()
    q_lower = q.lower()
    a_lower = a.lower()

    if a == q or a_lower == q_lower:
        score = len(a) + 30
    elif a in q or a_lower in q_lower:
        score = len(a)
    elif len(q) >= 8 and (q in a or q_lower in a_lower):
        # Query is embedded in a longer official title — prefer shorter exact names
        score = len(q)
        if a.startswith(q) or a_lower.startswith(q_lower):
            tail = a[len(q):].strip()
            if tail.startswith(("في", "ل", "عن", "ال")):
                score -= 6
    else:
        return 0

    if _REF_IN_ALIAS.search(a):
        score += 25
    if a.startswith("قانون") and "قانون" in q:
        score += 15
    if re.match(r"(?i)(law|legislative decree|decree)\s+\d", a):
        score += 12
    return score


def resolve_named_law(query: str) -> dict | None:
    """Deterministic named-law routing from Arabic/English phrases (no LLM)."""
    q = normalize_query(query)
    if not q.strip():
        return None

    best: dict | None = None
    best_score = 0
    for law in _load_named_laws():
        for alias in law.get("aliases") or []:
            score = _alias_match_score(q, str(alias))
            if score > best_score:
                best_score = score
                best = law

    if not best or best_score < 6:
        return None

    doc_id = best["canonical_id"]
    return {
        "document_id": doc_id,
        "law_hint": best.get("law_hint") or doc_id,
        "canonical_ids": expand_document_ids([doc_id]),
    }


def _alias_hits(query: str, aliases: list[str]) -> tuple[int, int]:
    """Return (weighted hits, best phrase length) for alias matching."""
    q = normalize_query(query).lower().strip()
    hits = 0
    best_len = 0
    for alias in aliases:
        a = str(alias).lower().strip()
        if not a or len(a) <= 3:
            continue
        if a in q:
            weight = 3 if len(a) >= 8 else 2
            hits += weight
            best_len = max(best_len, len(a))
    return hits, best_len


def _load_packs() -> list[dict]:
    global _PACKS
    if _PACKS is not None:
        return _PACKS

    packs: list[dict] = []
    thematic_dir = _thematic_dir()
    packs_file = thematic_dir / "packs.json"
    if not packs_file.is_file():
        _PACKS = packs
        return packs

    try:
        all_data = json.loads(packs_file.read_text(encoding="utf-8"))
    except Exception:
        _PACKS = packs
        return packs

    for pack_data in all_data.get("packs", []):
        meta = pack_data.get("_meta") or {}
        entries = pack_data.get("entries") or []
        canonical_ids: set[str] = set()
        entry_aliases: list[str] = []
        for entry in entries:
            cid = entry.get("canonical_id")
            if cid:
                canonical_ids.add(cid)
            for rel in entry.get("related_canonical_ids") or []:
                canonical_ids.add(rel)
            entry_aliases.extend(entry.get("query_aliases") or [])
            if entry.get("summary_ar"):
                entry_aliases.append(str(entry["summary_ar"]))
            for tag in entry.get("thematic_tags") or []:
                entry_aliases.append(str(tag))
            if entry.get("subtopic"):
                entry_aliases.append(str(entry["subtopic"]))

        expanded = expand_document_ids(sorted(canonical_ids))
        packs.append(
            {
                "issue_area": meta.get("issue_area", "UNKNOWN"),
                "label_en": meta.get("label_en", ""),
                "label_ar": meta.get("label_ar", ""),
                "query_aliases": list(meta.get("query_aliases") or []) + entry_aliases,
                "canonical_ids": expanded,
                "entries": entries,
            }
        )

    _PACKS = packs
    return packs


def resolve_thematic_pack(query: str) -> dict | None:
    """Return thematic pack if query matches issue aliases; None otherwise."""
    q = normalize_query(query).strip()
    if not q:
        return None

    q_lower = q.lower()
    company_query = any(m in q or m in q_lower for m in _COMPANY_MARKERS)
    housing_query = any(m in q or m in q_lower for m in _HOUSING_MARKERS)

    best: dict | None = None
    best_score = 0
    for pack in _load_packs():
        if pack.get("issue_area") == "HLP" and company_query and not housing_query:
            continue
        hits, best_len = _alias_hits(q, pack.get("query_aliases") or [])
        score = hits + (best_len // 10)
        if score > best_score and pack.get("canonical_ids"):
            best_score = score
            best = pack

    if best_score >= 2:
        return best
    return None


def resolve_thematic_hint(query: str) -> dict | None:
    """
    Soft guidance for retrieval: named laws (hard) or thematic pack (boost only).
    """
    q = normalize_query(query)
    named = resolve_named_law(q)
    if named:
        return {
            "mode": "named",
            "strength": "high",
            "document_id": named["document_id"],
            "law_hint": named["law_hint"],
            "canonical_ids": named["canonical_ids"],
            "issue_area": None,
        }

    pack = resolve_thematic_pack(q)
    if pack:
        return {
            "mode": "thematic",
            "strength": "medium",
            "document_id": None,
            "law_hint": None,
            "canonical_ids": pack["canonical_ids"],
            "issue_area": pack.get("issue_area"),
        }
    return None


def invalidate_cache() -> None:
    """Clear cached packs (for tests)."""
    global _PACKS, _ROUTING_INDEX, _NAMED_LAWS
    _PACKS = None
    _ROUTING_INDEX = None
    _NAMED_LAWS = None

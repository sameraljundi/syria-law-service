"""
Runtime alias index built from Qdrant payloads at startup.
Replaces all hardcoded _TOPIC_DOC_ALIASES dicts.

Usage:
    from app.rag.law_index import resolve_law_from_query, warm_index
    warm_index()                         # call once in FastAPI lifespan
    doc_id = resolve_law_from_query(q)   # O(n) substring scan, cached
"""
from __future__ import annotations
import re, logging
logger = logging.getLogger(__name__)

_COLLECTION  = "sovereign_legal_nodes"
_SCROLL_LIMIT = 500

_STOP_AR = {"قانون","مرسوم","قرار","تشريعي","المرسوم","التشريعي",
            "السوري","السورية","رقم","لعام","في","من","على","إلى"}
_STOP_EN = {"law","decree","code","act","the","of","and","for","on","to","in","a","an"}
_LAW_REF_RE = re.compile(
    r"(?:law|legislative\s+decree|decree|قانون|مرسوم)\s*(\d+)\s*/\s*(\d{4})",
    re.IGNORECASE)

class _LawIndex:
    __slots__ = ("exact","token","numyear","ready")
    def __init__(self):
        self.exact:   dict[str,str]      = {}
        self.token:   dict[str,set[str]] = {}
        self.numyear: dict[str,str]      = {}
        self.ready = False

    def add(self, phrase: str, doc_id: str):
        if not phrase or len(phrase) < 3: return
        p = phrase.strip().lower()
        self.exact[p] = doc_id
        for tok in re.findall(r"[\w\u0600-\u06FF]{3,}", p):
            if tok not in _STOP_AR and tok not in _STOP_EN:
                self.token.setdefault(tok, set()).add(doc_id)

    def add_numyear(self, num: str, year: str, doc_id: str):
        if num and year:
            self.numyear[f"{num}/{year}"]        = doc_id
            self.numyear[f"{int(num)}/{year}"]   = doc_id

_INDEX = _LawIndex()

def _build_index_from_qdrant() -> _LawIndex:
    try:
        from app.rag.db_client import get_qdrant_client
        q = get_qdrant_client()
    except Exception as e:
        logger.error("law_index: cannot connect to Qdrant — %s", e); return _INDEX

    idx    = _LawIndex()
    offset = None
    total_laws = total_points = 0
    FIELDS = ["document_id","title_ar","title_en","keywords",
              "query_aliases","law_number","year","article_number"]

    while True:
        points, offset = q.scroll(
            collection_name=_COLLECTION, limit=_SCROLL_LIMIT,
            offset=offset, with_payload=FIELDS, with_vectors=False)

        for p in points:
            pl = p.payload or {}
            doc_id = pl.get("document_id")
            if not doc_id: continue
            if pl.get("article_number") not in ("overview", None, ""):
                total_points += 1; continue
            total_laws += 1

            title_ar = pl.get("title_ar") or ""
            if title_ar:
                idx.add(title_ar, doc_id)
                stripped = re.sub(
                    r"^(القانون|المرسوم التشريعي|المرسوم|قانون|مرسوم|قرار)"
                    r"\s*\d*\s*(لعام\s*\d{4})?\s*","", title_ar).strip()
                if len(stripped) >= 4: idx.add(stripped, doc_id)
                no_min = re.sub(r"^[^:：]+[:：]\s*","", title_ar).strip()
                if len(no_min) >= 5 and no_min != title_ar:
                    idx.add(no_min, doc_id)
                    inner = re.sub(
                        r"^(القانون|المرسوم|قانون|مرسوم|قرار)\s*رقم\s*[/\\]?\s*\d+[/\\]?\s*",
                        "", no_min).strip()
                    if len(inner) >= 5: idx.add(inner, doc_id)

            for alias in (pl.get("query_aliases") or []):
                if isinstance(alias, str) and len(alias) >= 3:
                    idx.add(alias, doc_id)
            for kw in (pl.get("keywords") or []):
                if isinstance(kw, str) and len(kw) >= 4:
                    idx.add(kw, doc_id)
            title_en = pl.get("title_en") or ""
            if title_en: idx.add(title_en, doc_id)

            num  = str(pl.get("law_number") or "").strip()
            year = str(pl.get("year") or "").strip()
            if num and year: idx.add_numyear(num, year, doc_id)

        if offset is None: break

    idx.ready = True
    logger.info("law_index: %d laws indexed (exact=%d token=%d numyear=%d)",
                total_laws, len(idx.exact), len(idx.token), len(idx.numyear))
    return idx

def warm_index() -> None:
    global _INDEX
    if not _INDEX.ready:
        _INDEX = _build_index_from_qdrant()

def resolve_law_from_query(query: str) -> str | None:
    global _INDEX
    if not _INDEX.ready: _INDEX = _build_index_from_qdrant()
    q = query.strip(); ql = q.lower()

    # 1. law_number/year pattern
    for m in _LAW_REF_RE.finditer(q):
        key = f"{m.group(1)}/{m.group(2)}"
        if key in _INDEX.numyear: return _INDEX.numyear[key]

    # 2. Exact phrase match
    if ql in _INDEX.exact: return _INDEX.exact[ql]

    # 3. Substring match — longest alias wins
    best_len, best_id = 0, None
    for phrase, doc_id in _INDEX.exact.items():
        if len(phrase) >= 5 and phrase in ql and len(phrase) > best_len:
            best_len, best_id = len(phrase), doc_id
    if best_id: return best_id

    # 4. Token intersection score
    q_tokens = {tok for tok in re.findall(r"[\w\u0600-\u06FF]{3,}", ql)
                if tok not in _STOP_AR and tok not in _STOP_EN}
    if not q_tokens: return None
    scores: dict[str,int] = {}
    for tok in q_tokens:
        for did in _INDEX.token.get(tok, ()):
            scores[did] = scores.get(did, 0) + 1
    if not scores: return None
    top_id = max(scores, key=scores.__getitem__)
    top_sc = scores[top_id]
    if top_sc >= 2 and top_sc / len(q_tokens) >= 0.40:
        return top_id
    return None

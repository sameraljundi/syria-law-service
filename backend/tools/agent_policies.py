"""Load and evaluate agent_tool_policies.yaml for retrieval control."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _REPO_ROOT / "config" / "agent_tool_policies.yaml"

_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


@lru_cache(maxsize=1)
def load_agent_policies(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_PATH
    try:
        import yaml
    except ImportError:
        return _builtin()
    if not p.is_file():
        return _builtin()
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else _builtin()


def _builtin() -> Dict[str, Any]:
    return {
        "skip_retrieval_if": {
            "plan_profiles": ["light"],
            "intents": ["LAW_LOOKUP"],
            "require_any": ["pg_hit", "status_tools_satisfied"],
            "status_tools": ["check_law_status", "get_amendment_chain", "get_article_by_id"],
        },
        "reformulate_if": {"dense_sparse_top_disagree": True, "min_rounds_remaining": 1},
        "extra_round_if": {
            "confidence_below": "medium",
            "critique_needs_retrieval": True,
            "max_extra_rounds": 1,
        },
        "targeted_retrieval": {
            "enabled": True,
            "use_reformulated_query": True,
            "use_weak_spans": True,
        },
    }


def _top_doc_id(hits: List[Dict]) -> Optional[str]:
    for h in hits or []:
        if not isinstance(h, dict):
            continue
        pl = h.get("payload") or {}
        did = pl.get("document_id") or pl.get("doc_id")
        if did:
            return str(did)
    return None


def status_tools_satisfied(intermediate: List[Dict], status_tools: List[str]) -> bool:
    tools_seen = set()
    for step in intermediate or []:
        tr = (step or {}).get("tool_result") or {}
        tool = tr.get("tool")
        if tool in status_tools and not tr.get("error"):
            tools_seen.add(tool)
    return bool(tools_seen)


def has_pg_hit(intermediate: List[Dict]) -> bool:
    for step in intermediate or []:
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool") == "pg_law_lookup" and (tr.get("hits") or tr.get("laws")):
            return True
        for hit in tr.get("hits") or []:
            if not isinstance(hit, dict):
                continue
            if hit.get("collection") == "postgres_catalog":
                return True
            src = (hit.get("payload") or {}).get("source")
            if src in ("postgres", "postgres_fts", "alias_resolver"):
                return True
    return False


def should_skip_retrieval(
    *,
    plan_profile: str,
    intent: str,
    intermediate: List[Dict],
    policies: Optional[Dict[str, Any]] = None,
) -> bool:
    cfg = (policies or load_agent_policies()).get("skip_retrieval_if") or {}
    profiles = [str(p).lower() for p in (cfg.get("plan_profiles") or [])]
    intents = [str(i).upper() for i in (cfg.get("intents") or [])]
    if profiles and plan_profile.lower() not in profiles:
        return False
    if intents and intent.upper() not in intents:
        return False
    require_any = cfg.get("require_any") or []
    status_tools = list(cfg.get("status_tools") or [])
    checks = {
        "pg_hit": has_pg_hit(intermediate),
        "status_tools_satisfied": status_tools_satisfied(intermediate, status_tools),
    }
    if not require_any:
        return any(checks.values())
    return any(checks.get(k, False) for k in require_any)


def dense_sparse_disagree(intermediate: List[Dict]) -> bool:
    for step in reversed(intermediate or []):
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool") != "rag_search":
            continue
        dense_top = tr.get("dense_top_doc_id") or _top_doc_id(tr.get("dense_hits") or [])
        sparse_top = tr.get("sparse_top_doc_id") or _top_doc_id(tr.get("sparse_hits") or [])
        if dense_top and sparse_top and dense_top != sparse_top:
            return True
    return False


def should_reformulate(
    *,
    intermediate: List[Dict],
    rounds_remaining: int,
    policies: Optional[Dict[str, Any]] = None,
) -> bool:
    cfg = (policies or load_agent_policies()).get("reformulate_if") or {}
    if rounds_remaining < int(cfg.get("min_rounds_remaining") or 1):
        return False
    if cfg.get("dense_sparse_top_disagree") and dense_sparse_disagree(intermediate):
        return True
    return False


def critique_from_output(final_output: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(final_output, dict):
        return {}
    critique = final_output.get("critique")
    return critique if isinstance(critique, dict) else {}


def should_extra_round(
    *,
    confidence: str,
    final_output: Dict[str, Any],
    extra_rounds_used: int,
    policies: Optional[Dict[str, Any]] = None,
) -> bool:
    cfg = (policies or load_agent_policies()).get("extra_round_if") or {}
    max_extra = int(cfg.get("max_extra_rounds") or 1)
    if extra_rounds_used >= max_extra:
        return False
    threshold = str(cfg.get("confidence_below") or "medium").lower()
    if _CONFIDENCE_RANK.get(confidence, 0) < _CONFIDENCE_RANK.get(threshold, 1):
        return True
    if cfg.get("critique_needs_retrieval"):
        critique = critique_from_output(final_output)
        if critique.get("needs_retrieval"):
            return True
    return False


def targeted_query(
    original: str,
    final_output: Dict[str, Any],
    policies: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Build a narrow retrieval query from critique fields (not full plan restart)."""
    cfg = (policies or load_agent_policies()).get("targeted_retrieval") or {}
    if not cfg.get("enabled", True):
        return None
    critique = critique_from_output(final_output)
    if cfg.get("use_reformulated_query") and critique.get("reformulated_query"):
        return str(critique["reformulated_query"]).strip()
    if cfg.get("use_weak_spans"):
        spans = critique.get("weak_spans") or []
        if spans:
            joined = " ".join(str(s) for s in spans[:3] if s)
            if joined.strip():
                return f"{original} — {joined.strip()}"
    return None

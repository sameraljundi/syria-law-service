"""Load graph_triggers.yaml for planner graph steps."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _REPO_ROOT / "config" / "graph_triggers.yaml"


_DEFAULT_STATUS_PATTERNS = [
    r"(?i)amended|repealed|in\s+force|superseded|still\s+valid|current\s+status|status\s+of",
    r"(?i)معدل|تعديل|تم\s+تعديل|ملغى|نافذ|ساري|الوضع\s+الحالي|ما\s+هو\s+الوضع",
]
_DEFAULT_ARTICLE_PATTERNS = [r"(?i)(?:article|art\.?|مادة|المادة)\s*[#№]?\s*(\d+)"]
_DEFAULT_RELATIONSHIP_PATTERNS = [
    r"(?i)exempt\s+under|liable\s+under|licensed\s+under|under\s+which\s+laws?",
    r"(?i)how\s+courts?\s+treat|case\s+law|judicial\s+treatment",
    r"(?i)معفى\s+بموجب|خاضع\s+بموجب|مرخص\s+بموجب|تحت\s+أي\s+قوانين",
    r"(?i)كيف\s+تعامل\s+المحاكم|اجتهاد|سوابق",
]


def _builtin_graph_triggers() -> Dict[str, Any]:
    return {
        "article_patterns": _DEFAULT_ARTICLE_PATTERNS,
        "status_patterns": _DEFAULT_STATUS_PATTERNS,
        "relationship_patterns": _DEFAULT_RELATIONSHIP_PATTERNS,
        "require_graph_facts": True,
        "force_graph_tools": [
            {"match": "status_patterns", "tools": ["check_law_status", "get_amendment_chain"]},
            {"match": "article_patterns", "tools": ["get_article_by_id"]},
            {
                "match": "relationship_patterns",
                "tools": ["check_law_status", "get_amendment_chain", "search_case_law"],
            },
        ],
    }


@lru_cache(maxsize=1)
def load_graph_triggers(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_PATH
    try:
        import yaml
    except ImportError:
        return _builtin_graph_triggers()
    if not p.is_file():
        return _builtin_graph_triggers()
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else _builtin_graph_triggers()


def _compile_patterns(patterns: List[str]) -> re.Pattern:
    cleaned = [p.replace("(?i)", "") for p in patterns]
    combined = "|".join(f"(?:{p})" for p in cleaned)
    return re.compile(combined, re.I)


def article_regex(cfg: Optional[Dict[str, Any]] = None) -> re.Pattern:
    c = cfg or load_graph_triggers()
    patterns = c.get("article_patterns") or _DEFAULT_ARTICLE_PATTERNS
    return _compile_patterns(patterns)


def status_regex(cfg: Optional[Dict[str, Any]] = None) -> re.Pattern:
    c = cfg or load_graph_triggers()
    patterns = c.get("status_patterns") or _DEFAULT_STATUS_PATTERNS
    return _compile_patterns(patterns)


def relationship_regex(cfg: Optional[Dict[str, Any]] = None) -> re.Pattern:
    c = cfg or load_graph_triggers()
    patterns = c.get("relationship_patterns") or _DEFAULT_RELATIONSHIP_PATTERNS
    return _compile_patterns(patterns)


def force_graph_on_status(cfg: Optional[Dict[str, Any]] = None) -> bool:
    c = cfg or load_graph_triggers()
    return bool(c.get("require_graph_facts", True))


def graph_tool_specs_for_query(
    query: str,
    doc_id: str,
    cfg: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Return tool specs from force_graph_tools when query patterns match."""
    c = cfg or load_graph_triggers()
    if not doc_id:
        return []
    triggers = c.get("force_graph_tools") or []
    art_re = article_regex(c)
    stat_re = status_regex(c)
    rel_re = relationship_regex(c)
    art_m = art_re.search(query or "")
    stat_m = stat_re.search(query or "")
    rel_m = rel_re.search(query or "")
    specs: List[Dict[str, Any]] = []
    seen_tools: set[str] = set()
    for trigger in triggers:
        if not isinstance(trigger, dict):
            continue
        match_key = trigger.get("match", "")
        tools = trigger.get("tools") or []
        if match_key == "article_patterns" and art_m:
            for tool in tools:
                if tool in seen_tools:
                    continue
                seen_tools.add(tool)
                specs.append({"tool": tool, "article_number": art_m.group(1)})
        elif match_key == "status_patterns" and stat_m:
            for tool in tools:
                if tool in seen_tools:
                    continue
                seen_tools.add(tool)
                specs.append({"tool": tool})
        elif match_key == "relationship_patterns" and rel_m:
            for tool in tools:
                if tool in seen_tools:
                    continue
                seen_tools.add(tool)
                specs.append({"tool": tool})
    return specs

"""Load refinement_policies.yaml."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _REPO_ROOT / "config" / "refinement_policies.yaml"


_DEFAULT_AMENDED = ["amended", "repealed", "in force", "معدل", "نافذ"]


def _builtin_policies() -> Dict[str, Any]:
    return {
        "amended_query_patterns": _DEFAULT_AMENDED,
        "intents": {
            "LEGAL_ANALYSIS": {"max_rounds": 3, "latency_budget_ms": 60000},
            "COMPLIANCE_CHECK": {"max_rounds": 3, "latency_budget_ms": 60000},
            "LAW_LOOKUP": {"max_rounds": 2, "latency_budget_ms": 45000},
        },
        "light_profile": {"max_rounds": 1, "latency_budget_ms": 15000},
        "default": {"max_rounds": 1, "latency_budget_ms": 45000},
    }


@lru_cache(maxsize=1)
def load_refinement_policies(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_PATH
    try:
        import yaml
    except ImportError:
        return _builtin_policies()
    if not p.is_file():
        return _builtin_policies()
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else _builtin_policies()


def amended_query_patterns(policies: Optional[Dict[str, Any]] = None) -> List[str]:
    p = policies or load_refinement_policies()
    return list(p.get("amended_query_patterns") or [])


def amended_query_regex(policies: Optional[Dict[str, Any]] = None) -> re.Pattern:
    patterns = amended_query_patterns(policies) or _DEFAULT_AMENDED
    return re.compile("|".join(re.escape(x) for x in patterns), re.I)


def refinement_limits_from_config(
    intent_name: str,
    plan_profile: str,
    query: str,
    policies: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int]:
    p = policies or load_refinement_policies()
    amended_re = amended_query_regex(p)

    def _env_int(key: str, default: int) -> int:
        return int(os.getenv(key, str(default)))

    intents = p.get("intents") or {}
    intent_cfg = intents.get(intent_name.upper()) or intents.get(intent_name) or {}

    if intent_name.upper() in ("LEGAL_ANALYSIS", "COMPLIANCE_CHECK"):
        return (
            _env_int("MAX_REFINE_ROUNDS_LEGAL_ANALYSIS", int(intent_cfg.get("max_rounds", 3))),
            _env_int("REFINE_BUDGET_LEGAL_MS", int(intent_cfg.get("latency_budget_ms", 60000))),
        )
    if intent_name.upper() == "LAW_LOOKUP" or amended_re.search(query):
        law_cfg = intents.get("LAW_LOOKUP") or {}
        return (
            _env_int("MAX_REFINE_ROUNDS_LAW_LOOKUP", int(law_cfg.get("max_rounds", 2))),
            _env_int("REFINE_LATENCY_BUDGET_MS", int(law_cfg.get("latency_budget_ms", 45000))),
        )
    if plan_profile == "light":
        light = p.get("light_profile") or {}
        return (
            _env_int("MAX_REFINE_ROUNDS_LIGHT", int(light.get("max_rounds", 1))),
            _env_int("REFINE_BUDGET_GUIDE_MS", int(light.get("latency_budget_ms", 15000))),
        )
    default = p.get("default") or {}
    return (
        _env_int("MAX_REFINE_ROUNDS", int(default.get("max_rounds", 1))),
        _env_int("REFINE_LATENCY_BUDGET_MS", int(default.get("latency_budget_ms", 45000))),
    )


def min_confidence_exit(intent_name: str, policies: Optional[Dict[str, Any]] = None) -> str:
    """Minimum confidence level to exit refinement loop early."""
    p = policies or load_refinement_policies()
    intents = p.get("intents") or {}
    intent_cfg = intents.get(intent_name.upper()) or intents.get(intent_name) or {}
    default = p.get("default") or {}
    return str(intent_cfg.get("min_confidence_exit") or default.get("min_confidence_exit") or "medium")

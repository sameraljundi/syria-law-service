"""Load domain_detection.yaml for query domain classification."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _ancestor in Path(__file__).resolve().parents:
    if (_ancestor / "config" / "domain_detection.yaml").is_file():
        _REPO_ROOT = _ancestor
        break
_DEFAULT_PATH = _REPO_ROOT / "config" / "domain_detection.yaml"


def _builtin_domains() -> Dict[str, List[str]]:
    return {
        "labor": ["عمل", "عامل", "labour", "labor", "worker", "dismissal", "wage"],
        "tax": ["ضريبة", "ضرائب", "tax", "vat", "fiscal"],
        "investment": ["استثمار", "investment", "commercial", "company"],
        "criminal": ["جزاء", "عقوبة", "criminal", "penal", "جنائي"],
        "property": ["عقار", "property", "ملكية", "real estate", "rent"],
    }


@lru_cache(maxsize=1)
def load_domain_config(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_PATH
    try:
        import yaml
    except ImportError:
        return {"domains": {k: {"keywords": v} for k, v in _builtin_domains().items()}}
    if not p.is_file():
        return {"domains": {k: {"keywords": v} for k, v in _builtin_domains().items()}}
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def domain_keywords(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    c = cfg or load_domain_config()
    raw = c.get("domains") or {}
    out: Dict[str, List[str]] = {}
    for name, spec in raw.items():
        if isinstance(spec, dict):
            out[str(name)] = list(spec.get("keywords") or [])
        elif isinstance(spec, list):
            out[str(name)] = list(spec)
    if not out:
        return _builtin_domains()
    return out


def detect_domain(query: str, cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
    q = query or ""
    q_lower = q.lower()
    for domain, keywords in domain_keywords(cfg).items():
        if any(kw in q or kw.lower() in q_lower for kw in keywords):
            return domain
    return None

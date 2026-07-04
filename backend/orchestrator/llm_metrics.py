"""LLM call metrics from the most recent completion (for tracing)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class LLMCallMetrics:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    model: str = ""
    endpoint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "latency_ms": round(self.latency_ms, 2),
            "model": self.model,
            "endpoint": self.endpoint,
        }


_last_metrics: Optional[LLMCallMetrics] = None


def record_llm_metrics(metrics: LLMCallMetrics) -> None:
    global _last_metrics
    _last_metrics = metrics


def consume_last_llm_metrics() -> Dict[str, Any]:
    """Return and clear metrics from the last LLM call."""
    global _last_metrics
    if _last_metrics is None:
        return {}
    out = _last_metrics.to_dict()
    _last_metrics = None
    return out


def peek_last_llm_metrics() -> Dict[str, Any]:
    if _last_metrics is None:
        return {}
    return _last_metrics.to_dict()

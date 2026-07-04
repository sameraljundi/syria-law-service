"""Prometheus metrics for orchestrator (optional dependency)."""
from __future__ import annotations

import os

_ENABLED = os.getenv("PROMETHEUS_METRICS", "1").lower() not in ("0", "false", "no")

_TENANT_METRICS = os.getenv("METRICS_TENANT_LABEL", "0").lower() in ("1", "true", "yes")

try:
    from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

    _duration_labels = ["intent", "plan_profile"]
    if _TENANT_METRICS:
        _duration_labels.append("tenant_id")
    QUERY_DURATION = Histogram(
        "orchestrator_query_duration_seconds",
        "End-to-end query duration",
        _duration_labels,
    )
    LLM_TOKENS = Counter(
        "orchestrator_llm_tokens_total",
        "LLM tokens consumed",
        ["agent", "token_type"],
    )
    RETRIEVAL_DENSE_COUNT = Histogram(
        "retrieval_dense_count",
        "Dense hits per hybrid search",
        ["intent", "profile"],
        buckets=(0, 1, 3, 5, 10, 20, 50),
    )
    RETRIEVAL_SPARSE_COUNT = Histogram(
        "retrieval_sparse_count",
        "Sparse hits per hybrid search",
        ["intent", "profile"],
        buckets=(0, 1, 3, 5, 10, 20),
    )
    RETRIEVAL_PROFILE_TOTAL = Counter(
        "retrieval_profile_total",
        "Retrieval profile resolutions",
        ["intent", "profile"],
    )
    HYBRID_FUSION_TOTAL = Counter(
        "hybrid_fusion_total",
        "Hybrid fusion mode usage",
        ["fusion_mode"],
    )
    REFINEMENT_STOP_TOTAL = Counter(
        "refinement_stop_total",
        "Refinement loop stop reasons",
        ["intent", "stop_reason"],
    )
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False
    CONTENT_TYPE_LATEST = "text/plain"


def metrics_enabled() -> bool:
    return _ENABLED and _AVAILABLE


def observe_query(
    intent: str,
    plan_profile: str,
    duration_sec: float,
    *,
    tenant_id: str | None = None,
) -> None:
    if metrics_enabled():
        labels: dict[str, str] = {
            "intent": intent or "unknown",
            "plan_profile": plan_profile or "unknown",
        }
        if _TENANT_METRICS:
            labels["tenant_id"] = tenant_id or "none"
        QUERY_DURATION.labels(**labels).observe(duration_sec)


def observe_retrieval(
    *,
    intent: str | None,
    profile: str,
    dense_count: int,
    sparse_count: int,
    fusion_mode: str,
) -> None:
    if not metrics_enabled():
        return
    intent_label = intent or "unknown"
    RETRIEVAL_PROFILE_TOTAL.labels(intent=intent_label, profile=profile or "default").inc()
    RETRIEVAL_DENSE_COUNT.labels(intent=intent_label, profile=profile or "default").observe(dense_count)
    RETRIEVAL_SPARSE_COUNT.labels(intent=intent_label, profile=profile or "default").observe(sparse_count)
    HYBRID_FUSION_TOTAL.labels(fusion_mode=fusion_mode or "unknown").inc()


def observe_refinement_stop(intent: str, stop_reason: str) -> None:
    if metrics_enabled():
        REFINEMENT_STOP_TOTAL.labels(
            intent=intent or "unknown",
            stop_reason=stop_reason or "unknown",
        ).inc()


def inc_tokens(agent: str, prompt_tokens: int, completion_tokens: int) -> None:
    if not metrics_enabled():
        return
    if prompt_tokens:
        LLM_TOKENS.labels(agent=agent or "unknown", token_type="prompt").inc(prompt_tokens)
    if completion_tokens:
        LLM_TOKENS.labels(agent=agent or "unknown", token_type="completion").inc(completion_tokens)


def render_metrics() -> tuple[bytes, str]:
    if not metrics_enabled():
        return b"# prometheus_client not installed\n", "text/plain"
    return generate_latest(), CONTENT_TYPE_LATEST

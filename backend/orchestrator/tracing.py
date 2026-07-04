"""Per-query tracing: correlation_id and step-level wall-clock timing."""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def new_correlation_id() -> str:
    return str(uuid.uuid4())


@dataclass
class QueryTrace:
    correlation_id: str
    _started: float = field(default_factory=time.perf_counter)
    steps: List[Dict[str, Any]] = field(default_factory=list)

    def record_step(
        self,
        *,
        step_id: int,
        agent_name: Optional[str] = None,
        tool_name: Optional[str] = None,
        tool_ms: float = 0.0,
        agent_ms: float = 0.0,
        llm_ms: Optional[float] = None,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        hit_count: Optional[int] = None,
        top_score: Optional[float] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        duration_ms = round(tool_ms + agent_ms, 2)
        entry: Dict[str, Any] = {
            "step_id": step_id,
            "agent_name": agent_name,
            "tool_name": tool_name,
            "duration_ms": duration_ms,
            "tool_ms": round(tool_ms, 2),
            "agent_ms": round(agent_ms, 2),
        }
        if hit_count is not None:
            entry["hit_count"] = hit_count
        if top_score is not None:
            entry["top_score"] = round(top_score, 4)
        if llm_ms is not None:
            entry["llm_ms"] = round(llm_ms, 2)
        if prompt_tokens is not None:
            entry["prompt_tokens"] = prompt_tokens
        if completion_tokens is not None:
            entry["completion_tokens"] = completion_tokens
        if extra:
            entry.update(extra)
        self.steps.append(entry)
        logger.info(
            "trace correlation_id=%s step=%d tool=%s agent=%s duration_ms=%.1f hits=%s top=%s",
            self.correlation_id,
            step_id,
            tool_name,
            agent_name,
            duration_ms,
            hit_count,
            top_score,
        )

    def summary(self) -> Dict[str, Any]:
        total_ms = round((time.perf_counter() - self._started) * 1000, 2)
        return {
            "correlation_id": self.correlation_id,
            "total_ms": total_ms,
            "step_count": len(self.steps),
            "steps": self.steps,
        }

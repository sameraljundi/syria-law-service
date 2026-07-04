"""
llm_client.py
Primary:  LM Studio  (http://localhost:1234/v1  — OpenAI-compatible)
Fallback: Ollama     (http://localhost:11434/v1 — OpenAI-compatible)
Both run on the Mac host; backend reaches them via host.docker.internal.

ALLaM routing: Arabic-dominant prompts (>40% Arabic chars) are routed to
ALLaM-7B via Ollama for better Arabic synthesis quality.
Structured/JSON calls always use qwen2.5 via LM Studio for reliability.
"""
from __future__ import annotations
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Union

import httpx

from orchestrator.llm_metrics import LLMCallMetrics, record_llm_metrics


logger = logging.getLogger(__name__)

# ── Endpoints ─────────────────────────────────────────────────────────────────
LM_STUDIO_BASE = os.getenv("LLM_BASE_URL",    "http://host.docker.internal:1234/v1")
OLLAMA_BASE    = os.getenv("OLLAMA_BASE_URL",  "http://host.docker.internal:11434/v1")
DEFAULT_MODEL  = os.getenv("LLM_MODEL",        "qwen2.5:7b")
FAST_MODEL     = os.getenv("LLM_MODEL_FAST",   os.getenv("LLM_MODEL", "qwen2.5:7b"))

ALLAM_BASE     = os.getenv("LLM_BASE_URL_AR",  "http://host.docker.internal:11434/v1")
ALLAM_MODEL    = os.getenv("LLM_MODEL_AR",
    "hf.co/Omartificial-Intelligence-Space/ALLaM-7B-Instruct-preview-Q4_K_M-GGUF:Q4_K_M")

TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "120"))

_TIMEOUT_FAST   = httpx.Timeout(connect=10.0, read=min(30.0, float(TIMEOUT)), write=10.0, pool=5.0)
_TIMEOUT_NORMAL = httpx.Timeout(connect=10.0, read=float(TIMEOUT), write=10.0, pool=5.0)
_TIMEOUT_SLOW   = httpx.Timeout(connect=10.0, read=max(180.0, float(TIMEOUT) * 1.5), write=10.0, pool=5.0)
_TIMEOUT_ALLAM  = httpx.Timeout(connect=10.0, read=float(TIMEOUT), write=10.0, pool=5.0)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _safe_json_loads(raw: str) -> dict:
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', raw)
    return json.loads(cleaned)


def _arabic_ratio(text: str) -> float:
    return sum(1 for c in text if '\u0600' <= c <= '\u06ff') / max(len(text.strip()), 1)


def _select_endpoint(prompt: str, force_json: bool = False) -> tuple[str, str]:
    if force_json:
        return LM_STUDIO_BASE, DEFAULT_MODEL
    if _arabic_ratio(prompt) > 0.4:
        return ALLAM_BASE, ALLAM_MODEL
    return LM_STUDIO_BASE, DEFAULT_MODEL


def _coerce_timeout(
    timeout: Union[int, float, httpx.Timeout, None],
    default: httpx.Timeout,
) -> httpx.Timeout:
    """
    FIX #1 — Accept plain int/float seconds from legacy callers that pass
    timeout=30 as a keyword arg, and convert to an httpx.Timeout object.
    Returns `default` if timeout is None.
    """
    if timeout is None:
        return default
    if isinstance(timeout, httpx.Timeout):
        return timeout
    # Plain numeric — treat as read timeout, keep other defaults from `default`
    secs = float(timeout)
    return httpx.Timeout(
        connect=default.connect,
        read=secs,
        write=default.write,
        pool=default.pool,
    )


# ── Fast-path query classifiers ───────────────────────────────────────────────

_SKIP_RAG_KEYWORDS = {
    "summarize", "summary", "recap", "everything you told",
    "what we discussed", "this session",
}

def is_summary_query(query: str) -> bool:
    q = query.lower()
    return any(kw in q for kw in _SKIP_RAG_KEYWORDS)

def is_short_query(query: str) -> bool:
    return len(query.strip().split()) <= 2

def is_out_of_scope(query: str) -> bool:
    q = query.lower()
    oos = [
        "cryptocurrency", "crypto", "bitcoin",
        "lebanese law", "القانون اللبناني",
    ]
    return any(s in q for s in oos)


# ── Core HTTP helper ──────────────────────────────────────────────────────────

def _chat(
    base_url: str,
    messages: List[Dict],
    model: str,
    temperature: float,
    response_format: Optional[Dict] = None,
    timeout: httpx.Timeout = _TIMEOUT_NORMAL,
) -> str:
    payload: Dict[str, Any] = {
        "model":       model,
        "messages":    messages,
        "temperature": temperature,
    }
    if response_format:
        payload["response_format"] = response_format

    base = base_url.rstrip('/')
    if "/v1" not in base:
        base = f"{base}/v1"
    url = f"{base}/chat/completions"

    t0 = time.perf_counter()
    with httpx.Client(timeout=timeout) as c:
        r = c.post(url, json=payload)
        r.raise_for_status()
        data = r.json()
    latency_ms = (time.perf_counter() - t0) * 1000
    usage = data.get("usage") or {}
    record_llm_metrics(LLMCallMetrics(
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        total_tokens=int(usage.get("total_tokens") or 0),
        latency_ms=latency_ms,
        model=model,
        endpoint=base,
    ))
    return data["choices"][0]["message"]["content"]


# ── Public API ────────────────────────────────────────────────────────────────

def complete_text(
    prompt: str,
    system: str = "You are a helpful Syrian legal and investment assistant.",
    model: str = DEFAULT_MODEL,
    temperature: float = 0.1,
    use_ollama: bool = False,
    fast: bool = False,
    slow: bool = False,
    force_json: bool = False,
    # FIX #1 — accept plain numeric timeout from legacy callers (e.g. timeout=30)
    # without this, OutputFormatterAgent ALLaM step raised:
    #   TypeError: complete_text() got an unexpected keyword argument 'timeout'
    timeout: Union[int, float, httpx.Timeout, None] = None,
) -> str:

    _base_timeout = _TIMEOUT_FAST if fast else (_TIMEOUT_SLOW if slow else _TIMEOUT_NORMAL)
    _resolved_timeout = _coerce_timeout(timeout, _base_timeout)

    msgs = [
        {"role": "system", "content": system},
        {"role": "user",   "content": prompt},
    ]

    if use_ollama:
        base, mdl = OLLAMA_BASE, model
    else:
        base, mdl = _select_endpoint(prompt, force_json=force_json)
    # Light advisory / short tax: prefer smaller fast tier when requested
    if fast and model == DEFAULT_MODEL and FAST_MODEL:
        mdl = FAST_MODEL

    # ALLaM gets tighter timeout — but respect explicit caller timeout if given
    effective_timeout = (
        _coerce_timeout(timeout, _TIMEOUT_ALLAM)
        if (base == ALLAM_BASE and not force_json and timeout is None)
        else _resolved_timeout
    )

    logger.debug(
        "complete_text → %s  model=%s  fast=%s  slow=%s  force_json=%s  timeout=%s",
        base, mdl, fast, slow, force_json, effective_timeout,
    )

    try:
        return _chat(base, msgs, mdl, temperature, timeout=effective_timeout)

    except httpx.TimeoutException as e:
        logger.warning("TIMEOUT on %s model=%s: %s", base, mdl, e)
        # FIX #2 — fallback always uses OLLAMA_BASE which already has /v1
        # old code mutated the URL string and lost /v1 → 404
        if base != OLLAMA_BASE or mdl != DEFAULT_MODEL:
            logger.warning("Falling back to Ollama/%s after timeout", DEFAULT_MODEL)
            return _chat(OLLAMA_BASE, msgs, DEFAULT_MODEL, temperature,
                         timeout=_TIMEOUT_SLOW)
        raise

    except Exception as e:
        logger.warning("complete_text failed on %s (%s) — falling back to Ollama/%s",
                       base, e, DEFAULT_MODEL)
        if base != OLLAMA_BASE or mdl != DEFAULT_MODEL:
            return _chat(OLLAMA_BASE, msgs, DEFAULT_MODEL, temperature,
                         timeout=_resolved_timeout)
        raise


def structured_output(
    prompt: str,
    system: str = "You are a helpful Syrian legal and investment assistant.",
    model: str = DEFAULT_MODEL,
    temperature: float = 0.0,
    fast: bool = False,
    slow: bool = False,
) -> Dict:
    raw   = complete_text(prompt=prompt, system=system, model=model,
                          temperature=temperature, fast=fast, slow=slow,
                          force_json=True)
    clean = raw.strip()

    if clean.startswith("```"):
        lines = clean.split("\n")
        clean = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])
        clean = clean.strip()

    try:
        return _safe_json_loads(clean)
    except json.JSONDecodeError:
        logger.error("structured_output: JSON parse failed. Raw: %.200s", raw)
        raise


def tool_call(
    messages: List[Dict],
    tools: List[Dict],
    model: str = DEFAULT_MODEL,
    temperature: float = 0.0,
) -> Dict:
    payload: Dict[str, Any] = {
        "model":       model,
        "messages":    messages,
        "tools":       tools,
        "tool_choice": "auto",
        "temperature": temperature,
    }
    try:
        with httpx.Client(timeout=_TIMEOUT_NORMAL) as c:
            r = c.post(f"{LM_STUDIO_BASE}/chat/completions", json=payload)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]
    except Exception as e:
        logger.error("tool_call failed: %s", e)
        raise

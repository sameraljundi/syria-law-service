# backend/app/agents/llm.py
import os
from langchain_openai import ChatOpenAI


def get_llm(temperature: float = 0.1) -> ChatOpenAI:
    """
    Returns a ChatOpenAI client pointed at a local OpenAI-compatible server.
    Works with Ollama (default) or llama.cpp server — set LLM_BASE_URL to switch.
    request_timeout prevents Ollama from hanging indefinitely on slow hardware.
    """
    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "qwen2.5:7b"),
        base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
        api_key="ollama",
        temperature=temperature,
        streaming=True,
        request_timeout=120,   # 2-minute hard timeout per LLM call
    )

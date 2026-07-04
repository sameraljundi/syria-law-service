from typing import TypedDict, Annotated, Sequence
from langchain_core.messages import BaseMessage
import operator

class AgentState(TypedDict):
    # The conversation history
    messages: Annotated[Sequence[BaseMessage], operator.add]
    
    # UI and Localization Tracking
    user_lang: str           # e.g., 'en' or 'ar'
    active_node: str         # For Svelte UI Stepper (e.g., "Analyzing Regulatory Perimeter")
    active_agent: str        # e.g., "Law 18 Specialist"
    user_persona: str       #  user's persona (e.g., "investor", "business owner", "government official", "lawyer", "accountant", "etc.")    
    # Internal Routing Variables
    next_node: str

    # Long-term memory (Mem0-style)
    user_id: str             # persistent identity across sessions
    memory_context: str      # retrieved memories injected into node prompts

    # RAG provenance (optional — set by retrieval nodes)
    translation_quality: dict
    active_document_id: str   # last retrieved law — for follow-up questions in thread
    
    # Extracted Project Variables for Deterministic Tools
    capital_size_usd: float  # To determine if > $1M for SIA route
    target_sector: str       # e.g., "Telecom", "Real Estate", "Agriculture"
    target_zone: str         # e.g., "Damascus", "Free Zone"
    is_incorporated: bool    # True if LLC, False if Service Contract/Branch
    company_type: str        # e.g., "llc", "joint stock", "branch"
    investor_nationality: str # e.g., "syrian", "arab", "foreign"
    
    # Payload for Frontend UI Rendering
    structured_data: dict    # Contains JSON payloads for interactive widgets
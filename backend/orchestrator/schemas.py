from __future__ import annotations
from datetime import date
from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class Persona(str, Enum):
    LAWYER                 = "lawyer"
    INVESTOR               = "investor"
    NGO                    = "ngo"
    ADMIN                  = "admin"
    GENERAL                = "general"
    TAX_ADVISOR            = "tax_advisor"
    INSURANCE_SPECIALIST   = "insurance_specialist"
    INFRASTRUCTURE_PLANNER = "infrastructure_planner"
    SOVEREIGN_FUND         = "sovereign_fund"
    SME_OWNER              = "sme_owner"
    LARGE_CORPORATE        = "large_corporate"


class Intent(str, Enum):
    LAW_LOOKUP             = "law_lookup"
    LEGAL_ANALYSIS         = "legal_analysis"
    COMPLIANCE_CHECK       = "compliance_check"
    INVESTMENT_QUERY       = "investment_query"
    OPPORTUNITY_ASSESSMENT = "opportunity_assessment"
    TAX_QUERY              = "tax_query"
    INSURANCE_QUERY        = "insurance_query"
    INFRASTRUCTURE_PROJECT = "infrastructure_project"
    FAQ                    = "faq"
    SYSTEM                 = "system"


class LanguageMode(str, Enum):
    AR = "ar"                        # Arabic only
    EN = "en"                        # English only
    BILINGUAL = "bilingual"          # Full translation in both languages
    INVESTOR_AR_EN = "investor_ar_en"  # Arabic primary laws + English business guides


# ── Law graph node ────────────────────────────────────────────────────────────

# FIX — aligned with DB law_status_enum; removed EXTENDED (not in DB), added UNKNOWN
class LawStatus(str, Enum):
    ACTIVE    = "active"
    AMENDED   = "amended"
    REPEALED  = "repealed"
    SUSPENDED = "suspended"
    DRAFT     = "draft"
    UNKNOWN   = "unknown"


# FIX — aligned with DB issuer_type_enum
class IssuerType(str, Enum):
    LEGISLATIVE       = "legislative"
    DECREE            = "decree"
    REGULATION        = "regulation"
    CIRCULAR          = "circular"
    MINISTERIAL_ORDER = "ministerial_order"
    MUNICIPAL         = "municipal"
    UNKNOWN           = "unknown"


class LawScope(str, Enum):
    COMMERCIAL     = "commercial"
    CIVIL          = "civil"
    CRIMINAL       = "criminal"
    LABOR          = "labor"
    ADMINISTRATIVE = "administrative"
    FAMILY         = "family"
    INVESTMENT     = "investment"
    TAX            = "tax"
    PROPERTY       = "property"
    HLP            = "hlp"
    BANKING        = "banking"
    FINANCIAL      = "financial"
    AGRICULTURAL   = "agricultural"
    MUNICIPAL      = "municipal"
    INFRASTRUCTURE = "infrastructure"
    OTHER          = "other"


class LawNode(BaseModel):
    id:            str
    title_ar:      str
    title_en:      Optional[str] = None
    number:        Optional[str] = None       # maps to law_number column via alias
    year:          int
    issued_date:   Optional[date] = None
    status:        LawStatus  = LawStatus.ACTIVE
    issuer_type:   IssuerType
    issuer_body:   Optional[str] = None
    scope:         List[LawScope] = Field(default_factory=list)
    shared_corpus: bool = False
    superseded_by: List[str] = Field(default_factory=list)
    amends:        List[str] = Field(default_factory=list)
    full_text_url: Optional[str] = None
    summary_en:    Optional[str] = None
    last_updated:  Optional[date] = None      # maps to updated_at::date via alias


# ── Legal answer ──────────────────────────────────────────────────────────────

class LawRef(BaseModel):
    law_id:      str
    law_number:  Optional[str] = None
    article:     Optional[str] = None
    status:      Optional[str] = None
    issuer_type: Optional[str] = None


class LegalAnswerSection(BaseModel):
    title:    str
    body:     str
    law_refs: List[LawRef] = Field(default_factory=list)


class LegalAnswer(BaseModel):
    intent:          Intent
    persona:         Persona
    query:           str
    sections:        List[LegalAnswerSection]
    global_law_refs: List[LawRef] = Field(default_factory=list)
    warnings:        List[str]    = Field(default_factory=list)
    disclaimer:      str          = "This information is for general reference only and does not constitute legal advice."
    is_legal_advice: bool         = False


# ── Investment answer ─────────────────────────────────────────────────────────

# FIX — aligned with DB opportunity_size_enum; kept border_zone/heavy_infrastructure
# (migration 003 adds them to the DB enum)
class OpportunitySize(str, Enum):
    MICRO                = "micro"
    SMALL                = "small"
    MEDIUM               = "medium"
    LARGE                = "large"
    MEGA                 = "mega"
    SOVEREIGN            = "sovereign"
    BORDER_ZONE          = "border_zone"
    HEAVY_INFRASTRUCTURE = "heavy_infrastructure"


# FIX — aligned with DB opportunity_sector_enum; added technology/energy/healthcare/education
class OpportunitySector(str, Enum):
    AGRICULTURE    = "agriculture"
    INDUSTRY       = "industry"
    SERVICES       = "services"
    REAL_ESTATE    = "real_estate"
    TOURISM        = "tourism"
    INFRASTRUCTURE = "infrastructure"
    FINANCIAL      = "financial"
    TECHNOLOGY     = "technology"
    ENERGY         = "energy"
    HEALTHCARE     = "healthcare"
    EDUCATION      = "education"
    OTHER          = "other"


class InvestmentRiskLevel(str, Enum):
    LOW       = "low"
    MEDIUM    = "medium"
    HIGH      = "high"
    VERY_HIGH = "very_high"
    UNKNOWN   = "unknown"


class InvestmentOpportunityCard(BaseModel):
    id:              str
    title:           str
    sector:          OpportunitySector
    size:            OpportunitySize
    summary:         str
    location:        Optional[str] = None
    last_updated:    Optional[str] = None
    regulatory_note: Optional[str] = None
    linked_law_refs: List[LawRef]  = Field(default_factory=list)


class InvestmentAnswerSection(BaseModel):
    title:         str
    body:          str
    opportunities: List[InvestmentOpportunityCard] = Field(default_factory=list)
    law_refs:      List[LawRef]                    = Field(default_factory=list)
    risk_level:    InvestmentRiskLevel             = InvestmentRiskLevel.UNKNOWN


class InvestmentAnswer(BaseModel):
    intent:            Intent
    persona:           Persona
    query:             str
    sections:          List[InvestmentAnswerSection]
    global_law_refs:   List[LawRef]        = Field(default_factory=list)
    global_risk_level: InvestmentRiskLevel = InvestmentRiskLevel.UNKNOWN
    disclaimers:       List[str]           = Field(default_factory=list)


# ── Planner / orchestrator ────────────────────────────────────────────────────

class PlannerStep(BaseModel):
    step_id:       int
    description:   str
    agent_name:    str
    tool_name:     Optional[str]  = None
    input_payload: Dict[str, Any] = Field(default_factory=dict)


class OrchestratorRequest(BaseModel):
    query:       str
    persona:     Persona           = Persona.GENERAL
    intent_hint: Optional[Intent] = None
    session_id:  Optional[str]    = None
    user_id:     Optional[str]    = None
    lang:        Optional[str]    = "en"
    metadata:    Dict[str, Any]   = Field(default_factory=dict)


class OrchestratorResponse(BaseModel):
    intent:      Intent
    persona:     Persona
    raw_output:  Dict[str, Any]
    safe_output: Dict[str, Any]
    steps:       List[PlannerStep] = Field(default_factory=list)
    warnings:    List[str]         = Field(default_factory=list)
    intermediate: Optional[List[Dict[str, Any]]] = None
    correlation_id: Optional[str] = None
    timing_summary: Optional[Dict[str, Any]] = None
    plan_profile: Optional[str] = None
    confidence: Optional[str] = None
    retrieval_profile: Optional[str] = None
    hybrid_stats: Optional[Dict[str, Any]] = None

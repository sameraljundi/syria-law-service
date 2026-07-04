# backend/app/agents/investment_agent/agent.py
# Add this function at the bottom of the file generated from the spec.
# It wraps InvestmentAgent.run() so main_orchestrator.py stays clean —
# no DB clients leak into the FastAPI layer.

from orchestrator.agent_orchestrator import get_clients   # returns (qdrant, router, llm)
from app.agents.investment_agent.agent_core import InvestmentAgent
from orchestrator.schemas import OrchestratorRequest, OrchestratorResponse

_investment_agent: InvestmentAgent | None = None

def _get_agent() -> InvestmentAgent:
    """Lazy singleton — clients are ready by the time the first request arrives."""
    global _investment_agent
    if _investment_agent is None:
        qdrant, router, llm = get_clients()
        _investment_agent = InvestmentAgent(qdrant, router, llm)
    return _investment_agent


async def run_investment_agent(req: OrchestratorRequest) -> OrchestratorResponse:
    """
    Thin async wrapper called by main_orchestrator.py.
    Extracts session history from req, delegates to InvestmentAgent.run(),
    and returns an OrchestratorResponse-compatible dict.
    """
    from orchestrator.memory import get_conversation_history, save_turn

    history = await get_conversation_history(req.session_id, last_n=4)
    agent   = _get_agent()
    result  = await agent.run(req.query, history)

    await save_turn(req.session_id, req.query, result["answer"])

    return OrchestratorResponse(
        answer=result["answer"],
        sources=result.get("sources", []),
        agent=result.get("agent", "investment_agent"),
        metadata={
            "intent":               result.get("intent"),
            "statute":              result.get("statute"),
            "article_number":       result.get("article_number"),
            "has_recent_amendments": result.get("has_recent_amendments", False),
            "amendment_timeline":   result.get("amendment_timeline", []),
        },
    )

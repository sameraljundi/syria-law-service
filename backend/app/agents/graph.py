# backend/app/agents/graph.py
import os
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from .state import AgentState
from .nodes.supervisor import supervisor_node
from .nodes.investment_agent import investment_agent_node   
from .nodes.heavy_infrastructure import heavy_infrastructure_node
from .nodes.financial_specialist import financial_specialist_node
from .nodes.compliance_agent import compliance_agent_node
from .nodes.legal_research import legal_research_node
from .nodes.sector_advisory import sector_advisory_node
from .nodes.formation_advisor import formation_advisor_node

def _init_checkpointer():
    print(">>> [GRAPH] Using in-memory checkpointer.")
    return MemorySaver()

workflow = StateGraph(AgentState)

workflow.add_node("supervisor",           supervisor_node)
workflow.add_node("investment_agent",     investment_agent_node)
workflow.add_node("heavy_infrastructure", heavy_infrastructure_node)
workflow.add_node("financial_specialist", financial_specialist_node)
workflow.add_node("compliance_agent",     compliance_agent_node)
workflow.add_node("legal_research",       legal_research_node)
workflow.add_node("sector_advisory",      sector_advisory_node)
workflow.add_node("formation_advisor",    formation_advisor_node)

workflow.set_entry_point("supervisor")

workflow.add_conditional_edges(
    "supervisor",
    lambda state: state.get("next_node", END),
    {
        "investment_agent":     "investment_agent",
        "heavy_infrastructure": "heavy_infrastructure",
        "financial_specialist": "financial_specialist",
        "compliance_agent":     "compliance_agent",
        "legal_research":       "legal_research",
        "sector_advisory":      "sector_advisory",
        "formation_advisor":    "formation_advisor",
        END: END,
    },
)

workflow.add_edge("investment_agent",     END)
workflow.add_edge("heavy_infrastructure", END)
workflow.add_edge("financial_specialist", END)
workflow.add_edge("compliance_agent",     END)
workflow.add_edge("legal_research",       END)
workflow.add_edge("sector_advisory",      END)
workflow.add_edge("formation_advisor",    END)

_compiled_workflow = None

def get_workflow(checkpointer=None):
    global _compiled_workflow
    if _compiled_workflow is None:
        if checkpointer is None:
            print(">>> [GRAPH] Using in-memory checkpointer fallback.")
            checkpointer = MemorySaver()
        _compiled_workflow = workflow.compile(checkpointer=checkpointer)
    return _compiled_workflow

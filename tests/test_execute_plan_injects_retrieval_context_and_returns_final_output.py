import os
import sys
import unittest
from unittest.mock import patch

_repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_backend = os.path.join(_repo, "backend")
if _backend not in sys.path:
    sys.path.insert(0, _backend)

from orchestrator.schemas import Intent
from orchestrator.executor import (
    _build_tagged_retrieval_context as build_tagged_retrieval_context,
    _dispatch_output_formatter,
    _format_tagged_hit as format_tagged_hit,
    execute_plan,
)
from orchestrator.planner import Plan


class DummyStep:
    def __init__(self, step_id, agent_name, tool_name, input_payload):
        self.step_id = step_id
        self.agent_name = agent_name
        self.tool_name = tool_name
        self.input_payload = input_payload


class DualSourceSynthesisTests(unittest.TestCase):
    def test_format_tagged_hit_legal(self):
        hit = {
            "collection": "sovereign_legal_nodes",
            "payload": {
                "title_en": "Foreign Establishments Law",
                "article_number": "34",
                "text_arabic": "مادة 34 ...",
            },
        }
        tagged = format_tagged_hit(hit)
        self.assertIn("[LEGAL]", tagged)
        self.assertIn("Foreign Establishments Law", tagged)
        self.assertIn("Art. 34", tagged)

    def test_format_tagged_hit_guide(self):
        hit = {
            "collection": "business_guides",
            "payload": {
                "title_en": "Banking Sector Guide",
                "doc_id": "guide-1",
                "text_english": "Step 1: Register the company.",
            },
        }
        tagged = format_tagged_hit(hit)
        self.assertIn("[GUIDE]", tagged)
        self.assertIn("Banking Sector Guide", tagged)
        self.assertIn("Step 1", tagged)

    def test_build_tagged_retrieval_context_mixed(self):
        hits = [
            {
                "collection": "sovereign_legal_nodes",
                "payload": {
                    "title_en": "Foreign Establishments Law",
                    "article_number": "34",
                    "text_arabic": "مادة 34 ...",
                },
            },
            {
                "collection": "business_guides",
                "payload": {
                    "title_en": "Banking Sector Guide",
                    "doc_id": "guide-1",
                    "text_english": "Step 1: Register the company.",
                },
            },
        ]
        ctx = build_tagged_retrieval_context(hits)
        self.assertIn("[LEGAL]", ctx)
        self.assertIn("[GUIDE]", ctx)
        self.assertIn("Foreign Establishments Law", ctx)
        self.assertIn("Banking Sector Guide", ctx)

    def test_arabic_legal_formatter_branch(self):
        with patch("orchestrator.executor.llm_client.complete_text", return_value="نص عربي مختصر"):
            with patch(
                "orchestrator.executor.llm_client.structured_output",
                return_value={
                    "answer_ar": "نص عربي مختصر",
                    "answer_en": "",
                    "primary_language": "ar",
                    "summary_ar": "ملخص",
                    "summary_en": "",
                    "persona_note": "",
                    "law_refs_display": [],
                },
            ):
                result = _dispatch_output_formatter(
                    {"persona": "lawyer"},
                    [
                        {
                            "step_id": 0,
                            "agent": "init",
                            "query": "ما هي شروط فتح فرع؟",
                            "persona": "lawyer",
                            "language_mode": "ar",
                        },
                        {
                            "step_id": 1,
                            "agent": "LegalResearchAgent",
                            "tool": "rag_search",
                            "tool_result": {
                                "tool": "rag_search",
                                "hits": [
                                    {
                                        "collection": "sovereign_legal_nodes",
                                        "payload": {
                                            "title_en": "Foreign Establishments Law",
                                            "article_number": "34",
                                            "text_arabic": "مادة 34 ...",
                                            "law_number": "15",
                                            "document_id": "law-15",
                                        },
                                    }
                                ],
                            },
                            "agent_result": {
                                "sections": [
                                    {
                                        "title": "Legal Basis",
                                        "body": "شرح قانوني",
                                        "law_refs": [
                                            {"law_id": "law-15", "law_number": "15", "article": "34"}
                                        ],
                                    }
                                ],
                                "global_law_refs": [{"law_id": "law-15", "law_number": "15"}],
                            },
                        },
                    ],
                )
        self.assertEqual(result.get("_agent"), "OutputFormatterAgent")
        self.assertEqual(result.get("primary_language"), "ar")
        self.assertTrue(result.get("answer_ar"))
        self.assertIn("law_refs_display", result)

    def test_english_investment_formatter_branch(self):
        with patch("orchestrator.executor.llm_client.complete_text", return_value="Short English answer"):
            with patch(
                "orchestrator.executor.llm_client.structured_output",
                return_value={
                    "answer_ar": "",
                    "answer_en": "Short English answer",
                    "summary_en": "Summary",
                    "sources": [],
                    "disclaimer": "General informational output only.",
                },
            ):
                result = _dispatch_output_formatter(
                    {"persona": "investor"},
                    [
                        {
                            "step_id": 0,
                            "agent": "init",
                            "query": "Foreign investment in Syria",
                            "persona": "investor",
                            "language_mode": "en",
                        },
                        {
                            "step_id": 1,
                            "agent": "InvestmentAdvisorAgent",
                            "tool": "rag_search",
                            "tool_result": {
                                "tool": "rag_search",
                                "hits": [
                                    {
                                        "collection": "business_guides",
                                        "payload": {
                                            "title_en": "Banking Sector Guide",
                                            "doc_id": "guide-1",
                                            "text_english": "Step 1: Register the company.",
                                        },
                                    }
                                ],
                            },
                            "agent_result": {
                                "sections": [
                                    {
                                        "title": "Practical Steps",
                                        "body": "Step 1...",
                                        "opportunities": [],
                                        "law_refs": [{"law_id": "law-15"}],
                                        "risk_level": "medium",
                                    }
                                ],
                                "global_law_refs": [{"law_id": "law-15"}],
                                "global_risk_level": "medium",
                                "disclaimers": ["This is general information only, not investment advice."],
                            },
                        },
                    ],
                )
        self.assertEqual(result.get("_agent"), "OutputFormatterAgent")
        self.assertTrue(result.get("answer_en") or result.get("sources"))
        self.assertIn("disclaimer", result)

    def test_execute_plan_injects_retrieval_context_and_returns_final_output(self):
        plan = Plan(
            intent=Intent.LEGAL_ANALYSIS,
            query="ما هي متطلبات فتح فرع؟",
            persona="lawyer",
            language_mode="ar",
            steps=[
                DummyStep(
                    step_id=1,
                    agent_name="LegalResearchAgent",
                    tool_name="rag_search",
                    input_payload={"query": "ما هي متطلبات فتح فرع؟", "domain": "legal"},
                )
            ],
        )

        tool_hit = {
            "collection": "sovereign_legal_nodes",
            "payload": {
                "title_en": "Foreign Establishments Law",
                "article_number": "34",
                "text_arabic": "مادة 34 ...",
                "document_id": "law-15",
                "law_number": "15",
            },
        }

        captured = {}

        with patch(
            "orchestrator.executor.TOOL_REGISTRY",
            {"rag_search": lambda payload: {"tool": "rag_search", "hits": [tool_hit]}},
        ):
            with patch("orchestrator.executor._agent_dispatch") as mock_dispatch:
                def fake_dispatch(agent_name, enriched, context):
                    captured["agent_name"] = agent_name
                    captured["enriched"] = enriched
                    captured["context"] = context
                    return {
                        "_agent": agent_name,
                        "answer_ar": "نص عربي مختصر",
                        "answer_en": "",
                        "primary_language": "ar",
                        "summary_ar": "ملخص",
                        "summary_en": "",
                        "persona_note": "",
                        "law_refs_display": [{"law_id": "law-15", "law_number": "15"}],
                    }

                mock_dispatch.side_effect = fake_dispatch
                intermediate, final_output = execute_plan(plan)

        self.assertEqual(len(intermediate), 2)
        self.assertEqual(final_output.get("_agent"), "LegalResearchAgent")
        self.assertIn("retrieval_context", captured["enriched"])
        self.assertIn("[LEGAL]", captured["enriched"]["retrieval_context"])
        self.assertEqual(captured["agent_name"], "LegalResearchAgent")
        self.assertGreaterEqual(len(captured["context"]), 1)
        self.assertIn("answer_ar", final_output)
        self.assertIn("law_refs_display", final_output)


if __name__ == "__main__":
    unittest.main()

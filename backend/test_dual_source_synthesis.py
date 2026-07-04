import os
import sys
import unittest

_repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_backend = os.path.join(_repo, "backend")
if _backend not in sys.path:
    sys.path.insert(0, _backend)

from orchestrator.executor import (
    _build_tagged_retrieval_context as build_tagged_retrieval_context,
    _format_tagged_hit as format_tagged_hit,
)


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


if __name__ == "__main__":
    unittest.main()

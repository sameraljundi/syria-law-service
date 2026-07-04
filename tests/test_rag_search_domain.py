from tools.collection_router import COLLECTION_GUIDES, COLLECTION_LEGAL
from tools.rag_search import _legal_filter_domain


def test_investment_domain_skipped_on_legal_collection():
    assert _legal_filter_domain("investment", COLLECTION_LEGAL) is None


def test_tax_domain_applied_on_legal_collection():
    assert _legal_filter_domain("tax", COLLECTION_LEGAL) == "tax"


def test_domain_ignored_on_business_guides():
    assert _legal_filter_domain("tax", COLLECTION_GUIDES) is None
    assert _legal_filter_domain("investment", COLLECTION_GUIDES) is None

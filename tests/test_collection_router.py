from tools.collection_router import (
    COLLECTION_GUIDES,
    COLLECTION_LEGAL,
    route_query,
)


def test_route_legal_only():
    assert route_query("ما هي عقوبة التهرب الضريبي وفق المادة 45") == [COLLECTION_LEGAL]


def test_route_business_only():
    assert route_query("how to register a company in the banking sector") == [COLLECTION_GUIDES]


def test_route_ambiguous_searches_both():
    cols = route_query("investment law requirements")
    assert COLLECTION_LEGAL in cols
    assert COLLECTION_GUIDES in cols
    assert len(cols) == 2


def test_collection_names_match_ingest():
    assert COLLECTION_LEGAL == "sovereign_legal_nodes"
    assert COLLECTION_GUIDES == "business_guides"

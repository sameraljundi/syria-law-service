"""Hierarchy-weighted Reciprocal Rank Fusion (RRF) for temporal legal search."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from law_service.domain import AuthorityRank, article_natural_sort_key

DEFAULT_RRF_K: int = 60
DEFAULT_HIERARCHY_GAMMA: float = 0.20

DEFAULT_LEG_WEIGHTS: dict[str, float] = {
    "exact": 1.20,
    "sparse": 0.55,
    "dense": 0.45,
}


@dataclass(frozen=True)
class RankedLegItem:
    """Single ranked candidate produced by one retrieval leg ('exact', 'sparse', or 'dense')."""

    law_id: str
    article_number: str
    article_version: int
    authority_rank: int
    raw_score: float


@dataclass(frozen=True)
class FusedCandidate:
    """Post-fusion ranked article candidate incorporating legal norm-hierarchy weighting."""

    law_id: str
    article_number: str
    article_version: int
    authority_rank: int
    fused_score: float
    match_sources: tuple[str, ...]


def hierarchy_multiplier(
    authority_rank: int | AuthorityRank,
    *,
    gamma: float = DEFAULT_HIERARCHY_GAMMA,
) -> float:
    """Compute legal norm-hierarchy score multiplier in [1.0, 1.0 + gamma].

    Ranks Constitution (100) > Parliamentary Law / Legislative Decree (90) >
    Presidential Decree (80) > Cabinet Resolution (70) > National Regulation (60).
    """
    clamped = max(60, min(100, int(authority_rank)))
    return 1.0 + gamma * ((clamped - 60.0) / 40.0)


def fuse_candidates_with_hierarchy(
    legs: Mapping[str, Sequence[RankedLegItem]],
    *,
    rrf_k: int = DEFAULT_RRF_K,
    leg_weights: Mapping[str, float] = DEFAULT_LEG_WEIGHTS,
    gamma: float = DEFAULT_HIERARCHY_GAMMA,
) -> list[FusedCandidate]:
    """Fuse multi-leg ranklists via weighted RRF scaled by legal norm hierarchy.

    Formula:
        S(d) = ( sum_{l} w_l / (k + rank_l(d)) ) * alpha_hierarchy(d)
    """
    Key = tuple[str, str, int]
    rrf_scores: dict[Key, float] = {}
    ranks_by_key: dict[Key, int] = {}
    sources_by_key: dict[Key, list[str]] = {}

    for leg_name in ("exact", "sparse", "dense"):
        items = legs.get(leg_name, ())
        if not items:
            continue
        weight = float(leg_weights.get(leg_name, 0.5))
        seen_in_leg: set[Key] = set()
        rank_pos = 0
        for item in items:
            key: Key = (item.law_id, item.article_number, item.article_version)
            if key in seen_in_leg:
                continue
            seen_in_leg.add(key)
            rank_pos += 1
            rrf_scores[key] = rrf_scores.get(key, 0.0) + (weight / float(rrf_k + rank_pos))
            ranks_by_key[key] = item.authority_rank
            srcs = sources_by_key.setdefault(key, [])
            if leg_name not in srcs:
                srcs.append(leg_name)

    fused: list[FusedCandidate] = []
    for key, base_rrf in rrf_scores.items():
        law_id, art_num, art_ver = key
        auth_rank = ranks_by_key[key]
        final_score = base_rrf * hierarchy_multiplier(auth_rank, gamma=gamma)
        fused.append(
            FusedCandidate(
                law_id=law_id,
                article_number=art_num,
                article_version=art_ver,
                authority_rank=auth_rank,
                fused_score=round(final_score, 8),
                match_sources=tuple(sources_by_key[key]),
            )
        )

    fused.sort(
        key=lambda c: (
            -c.fused_score,
            -c.authority_rank,
            c.law_id,
            article_natural_sort_key(c.article_number),
            -c.article_version,
        )
    )
    return fused

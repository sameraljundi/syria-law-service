"""Cycle-safe Directed Acyclic Graph (DAG) for legislative amendments, repeals, and references."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Optional

from law_service.domain.errors import (
    GraphCycleError,
    InvalidValueObjectError,
    NormHierarchyViolationError,
)
from law_service.domain.state_machine import validate_authority_hierarchy
from law_service.domain.value_objects import (
    CanonicalLawId,
    InstrumentType,
    RelationType,
    normalize_article_number,
)


@dataclass(frozen=True)
class LawRelation:
    """Directed relationship from `source_law_id` (acting/newer norm) to `target_law_id` (affected/cited norm)."""

    source_law_id: str
    target_law_id: str
    relation_type: RelationType
    effective_date: date
    target_articles: tuple[str, ...] = ()
    note: str = ""

    def __post_init__(self) -> None:
        src = CanonicalLawId(self.source_law_id).value
        tgt = CanonicalLawId(self.target_law_id).value
        if src == tgt:
            raise GraphCycleError(f"Self-referential LawRelation is forbidden: {src} -> {tgt}")
        if isinstance(self.effective_date, datetime) or not isinstance(self.effective_date, date):
            raise InvalidValueObjectError("LawRelation.effective_date must be a datetime.date")
        norm_articles = tuple(normalize_article_number(a) for a in self.target_articles)
        object.__setattr__(self, "source_law_id", src)
        object.__setattr__(self, "target_law_id", tgt)
        object.__setattr__(self, "target_articles", norm_articles)


class LegislationGraph:
    """Legislative relationship DAG supporting cycle prevention, BFS lineage, and topological sort."""

    def __init__(self, relations: Iterable[LawRelation] = ()) -> None:
        self._outgoing: dict[str, list[LawRelation]] = {}
        self._incoming: dict[str, list[LawRelation]] = {}
        self._nodes: set[str] = set()
        for rel in relations:
            self.add_relation(rel)

    @property
    def nodes(self) -> frozenset[str]:
        return frozenset(self._nodes)

    def all_relations(self) -> list[LawRelation]:
        out: list[LawRelation] = []
        for edges in self._outgoing.values():
            out.extend(edges)
        return out

    def _can_reach(self, start_id: str, goal_id: str) -> bool:
        """Iterative DFS reachability check in O(V + E)."""
        if start_id == goal_id:
            return True
        visited: set[str] = set()
        stack: list[str] = [start_id]
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            for edge in self._outgoing.get(node, ()):
                if edge.target_law_id == goal_id:
                    return True
                if edge.target_law_id not in visited:
                    stack.append(edge.target_law_id)
        return False

    def add_relation(
        self,
        relation: LawRelation,
        *,
        source_instrument: Optional[InstrumentType] = None,
        target_instrument: Optional[InstrumentType] = None,
    ) -> None:
        """Validate norm hierarchy and DAG acyclicity before inserting `relation`."""
        if source_instrument is not None and target_instrument is not None:
            if relation.relation_type.is_modifying:
                validate_authority_hierarchy(
                    source_instrument,
                    target_instrument,
                    relation.relation_type.value,
                )
            elif relation.relation_type == RelationType.IMPLEMENTS:
                if int(source_instrument.authority_rank) > int(target_instrument.authority_rank):
                    raise NormHierarchyViolationError(
                        f"Higher-ranking {source_instrument.value} cannot 'implement' "
                        f"lower-ranking {target_instrument.value}"
                    )

        # Adding edge (source -> target) creates a cycle iff `target` can already reach `source`
        if self._can_reach(relation.target_law_id, relation.source_law_id):
            raise GraphCycleError(
                f"Adding relation {relation.source_law_id} -[{relation.relation_type.value}]-> "
                f"{relation.target_law_id} creates a cycle in the legislative graph"
            )

        existing = self._outgoing.setdefault(relation.source_law_id, [])
        if relation not in existing:
            existing.append(relation)
            self._incoming.setdefault(relation.target_law_id, []).append(relation)
        self._nodes.add(relation.source_law_id)
        self._nodes.add(relation.target_law_id)

    def outgoing_from(
        self,
        law_id: str,
        *,
        as_of: Optional[date] = None,
    ) -> list[LawRelation]:
        cid = CanonicalLawId(law_id).value
        edges = self._outgoing.get(cid, [])
        if as_of is None:
            return list(edges)
        return [e for e in edges if e.effective_date <= as_of]

    def incoming_to(
        self,
        law_id: str,
        *,
        as_of: Optional[date] = None,
    ) -> list[LawRelation]:
        cid = CanonicalLawId(law_id).value
        edges = self._incoming.get(cid, [])
        if as_of is None:
            return list(edges)
        return [e for e in edges if e.effective_date <= as_of]

    def lineage_bfs(
        self,
        law_id: str,
        *,
        direction: str = "both",
        max_depth: int = 5,
        as_of: Optional[date] = None,
    ) -> list[tuple[LawRelation, int]]:
        """Cycle-safe depth-bounded BFS traversal of legislative lineage in O(V + E).

        `direction`:
          - 'incoming': instruments that amended/repealed/superseded/implemented `law_id`
          - 'outgoing': older instruments that `law_id` amended/repealed/superseded/implemented
          - 'both': full connected lineage within `max_depth`
        """
        if direction not in ("incoming", "outgoing", "both"):
            raise InvalidValueObjectError(f"Unsupported BFS direction: {direction!r}")
        if max_depth < 1:
            return []

        start = CanonicalLawId(law_id).value
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        visited_nodes: set[str] = {start}
        seen_edges: set[LawRelation] = set()
        results: list[tuple[LawRelation, int]] = []

        while queue:
            current, depth = queue.popleft()
            if depth >= max_depth:
                continue

            next_depth = depth + 1
            candidate_edges: list[tuple[LawRelation, str]] = []
            if direction in ("outgoing", "both"):
                for edge in self.outgoing_from(current, as_of=as_of):
                    candidate_edges.append((edge, edge.target_law_id))
            if direction in ("incoming", "both"):
                for edge in self.incoming_to(current, as_of=as_of):
                    candidate_edges.append((edge, edge.source_law_id))

            for edge, neighbor in candidate_edges:
                if edge not in seen_edges:
                    seen_edges.add(edge)
                    results.append((edge, next_depth))
                if neighbor not in visited_nodes:
                    visited_nodes.add(neighbor)
                    queue.append((neighbor, next_depth))

        return results

    def topological_order(self) -> list[str]:
        """Return deterministic Kahn's topological ordering (source/newer before target/older)."""
        in_degree: dict[str, int] = {node: 0 for node in self._nodes}
        for edges in self._outgoing.values():
            for edge in edges:
                in_degree[edge.target_law_id] = in_degree.get(edge.target_law_id, 0) + 1

        ready = deque(sorted(node for node, deg in in_degree.items() if deg == 0))
        order: list[str] = []

        while ready:
            node = ready.popleft()
            order.append(node)
            neighbors = sorted(
                (e.target_law_id for e in self._outgoing.get(node, ())),
            )
            for tgt in neighbors:
                in_degree[tgt] -= 1
                if in_degree[tgt] == 0:
                    ready.append(tgt)

        if len(order) != len(self._nodes):
            raise GraphCycleError("Cycle detected during topological sort of LegislationGraph")
        return order

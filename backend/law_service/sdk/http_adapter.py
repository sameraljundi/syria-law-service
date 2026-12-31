"""Connected HTTP client adapter implementing `NationalLawPort` over REST."""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Optional, Sequence

import httpx

from law_service.domain import (
    AmbiguousLawNameError,
    ArticleStatus,
    ArticleVersion,
    ChangeFeedPage,
    CitationRef,
    ConsolidatedLawView,
    ConsumerPrincipal,
    ContentHash,
    EffectiveRange,
    ImpactCheckResult,
    ImpactStatus,
    InstrumentType,
    LawHistoryView,
    LawRelation,
    LawSearchFilter,
    LawSearchHit,
    LawStatus,
    LifecycleEvent,
    LifecycleEventType,
    NationalLawPort,
    RelationType,
    RepealNotice,
    TextStatus,
    UnauthorizedActionError,
)
from law_service.infrastructure.persistence.mappers import parse_iso_date, parse_iso_datetime


def _deserialize_article(data: Mapping[str, Any]) -> ArticleVersion:
    eff_from = parse_iso_date(data["effective_from"])
    assert eff_from is not None
    return ArticleVersion(
        law_id=str(data["law_id"]),
        article_number=str(data["article_number"]),
        version=int(data["version"]),
        text_ar=str(data["text_ar"]),
        text_en=data.get("text_en"),
        title_ar=data.get("title_ar"),
        title_en=data.get("title_en"),
        status=ArticleStatus(str(data["status"])),
        effective_range=EffectiveRange(
            effective_from=eff_from,
            effective_to=parse_iso_date(data.get("effective_to")),
        ),
        enacted_by_law_id=str(data["enacted_by_law_id"]),
        superseded_by_law_id=data.get("superseded_by_law_id"),
        amendment_note=data.get("amendment_note"),
        content_hash=ContentHash(str(data["content_hash"])) if data.get("content_hash") else None,
    )


def _deserialize_event(data: Mapping[str, Any]) -> LifecycleEvent:
    eff_date = parse_iso_date(data["effective_date"])
    assert eff_date is not None
    return LifecycleEvent(
        seq=int(data["seq"]),
        event_id=str(data["event_id"]),
        law_id=str(data["law_id"]),
        event_type=LifecycleEventType(str(data["event_type"])),
        occurred_at=parse_iso_datetime(data["occurred_at"]),
        effective_date=eff_date,
        actor_id=str(data["actor_id"]),
        from_status=data.get("from_status"),
        to_status=str(data["to_status"]),
        acting_law_id=data.get("acting_law_id"),
        article_number=data.get("article_number"),
        article_version=data.get("article_version"),
        implementing_entities=tuple(data.get("implementing_entities") or ()),
        reason=str(data.get("reason") or ""),
        metadata=dict(data.get("metadata") or {}),
        prev_hash=str(data["prev_hash"]),
        event_hash=str(data["event_hash"]),
    )


def _deserialize_notice(data: Optional[Mapping[str, Any]]) -> Optional[RepealNotice]:
    if not data:
        return None
    return RepealNotice(
        possible_repealing_law_ids=tuple(data.get("possible_repealing_law_ids") or ()),
        source_says_not_in_force=bool(data.get("source_says_not_in_force")),
    )


def _deserialize_impact(data: Mapping[str, Any]) -> ImpactCheckResult:
    cit_data = data["citation"]
    as_of = parse_iso_date(data["as_of_date"])
    assert as_of is not None
    return ImpactCheckResult(
        citation=CitationRef(
            law_id=str(cit_data["law_id"]),
            article_number=cit_data.get("article_number"),
            pinned_version=cit_data.get("pinned_version"),
            relation=str(cit_data.get("relation") or "IMPLEMENTS"),
        ),
        status=ImpactStatus(str(data["status"])),
        needs_legal_review=bool(data["needs_legal_review"]),
        as_of_date=as_of,
        current_law_status=LawStatus(data["current_law_status"])
        if data.get("current_law_status")
        else None,
        current_article_status=ArticleStatus(data["current_article_status"])
        if data.get("current_article_status")
        else None,
        current_article_version=data.get("current_article_version"),
        affecting_law_id=data.get("affecting_law_id"),
        effective_change_date=parse_iso_date(data.get("effective_change_date")),
        detail=str(data.get("detail") or ""),
        repeal_notice=_deserialize_notice(data.get("repeal_notice")),
    )


class HttpNationalLawAdapter(NationalLawPort):
    """REST HTTP client implementing `NationalLawPort` with ETag caching and header propagation."""

    def __init__(
        self,
        base_url: str = "http://localhost:8015",
        *,
        api_key: Optional[str] = None,
        timeout_seconds: float = 15.0,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._owns_client = client is None
        self._client = client or httpx.Client(base_url=self._base_url, timeout=timeout_seconds)
        self._etag_cache: dict[str, tuple[str, dict[str, Any]]] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(
        self,
        principal: Optional[ConsumerPrincipal] = None,
        extra: Optional[dict[str, str]] = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        if principal is not None and principal.entity_id:
            headers["X-Entity-ID"] = principal.entity_id
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _raise_for_auth(resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            detail = resp.text
            try:
                detail = str(resp.json().get("detail") or detail)
            except Exception:
                pass
            raise UnauthorizedActionError(detail)

    def _get_json_cached(
        self,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[dict[str, Any]]:
        query_key = f"{path}?{sorted((params or {}).items())}"
        cached = self._etag_cache.get(query_key)
        extra_headers: dict[str, str] = {}
        if cached is not None:
            extra_headers["If-None-Match"] = cached[0]

        resp = self._client.get(
            path,
            params={k: v for k, v in (params or {}).items() if v is not None},
            headers=self._headers(principal, extra_headers),
        )
        self._raise_for_auth(resp)
        if resp.status_code == 404:
            return None
        if resp.status_code == 409:
            raise AmbiguousLawNameError(str(resp.json().get("detail") or resp.text))
        if resp.status_code == 304 and cached is not None:
            return cached[1]
        resp.raise_for_status()
        payload = resp.json()
        etag = resp.headers.get("etag")
        if etag:
            self._etag_cache[query_key] = (etag, payload)
        return payload

    def search_laws(
        self,
        search_filter: LawSearchFilter,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[LawSearchHit]:
        body = {
            "query": search_filter.query,
            "as_of": search_filter.as_of_date.isoformat() if search_filter.as_of_date else None,
            "domains": list(search_filter.domains),
            "entity_id": search_filter.entity_id,
            "instrument_types": [t.value for t in search_filter.instrument_types],
            "include_inactive": search_filter.include_inactive,
            "include_drafts": search_filter.include_drafts,
            "limit": search_filter.limit,
        }
        resp = self._client.post(
            "/v1/laws/search",
            json=body,
            headers=self._headers(principal),
        )
        self._raise_for_auth(resp)
        resp.raise_for_status()
        hits: list[LawSearchHit] = []
        for row in resp.json().get("hits") or []:
            eff_from = parse_iso_date(row["effective_from"])
            assert eff_from is not None
            hits.append(
                LawSearchHit(
                    law_id=str(row["law_id"]),
                    law_number=str(row["law_number"]),
                    title_ar=str(row["title_ar"]),
                    title_en=row.get("title_en"),
                    instrument_type=InstrumentType(str(row["instrument_type"])),
                    authority_rank=int(row["authority_rank"]),
                    status_as_of=LawStatus(str(row["status_as_of"])),
                    article_number=row.get("article_number"),
                    article_version=row.get("article_version"),
                    snippet_ar=str(row["snippet_ar"]),
                    snippet_en=row.get("snippet_en"),
                    effective_from=eff_from,
                    effective_to=parse_iso_date(row.get("effective_to")),
                    score=float(row["score"]),
                    match_sources=tuple(row.get("match_sources") or ()),
                    implementing_entities=tuple(row.get("implementing_entities") or ()),
                    repeal_notice=_deserialize_notice(row.get("repeal_notice")),
                    text_status=TextStatus(str(row.get("text_status") or "full_split")),
                )
            )
        return hits

    def get_law_as_of(
        self,
        law_id: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ConsolidatedLawView]:
        data = self._get_json_cached(
            f"/v1/laws/{law_id}",
            params={"as_of": as_of_date.isoformat() if as_of_date else None},
            principal=principal,
        )
        if data is None:
            return None
        as_of = parse_iso_date(data["as_of_date"])
        eff_from = parse_iso_date(data["effective_from"])
        assert as_of is not None and eff_from is not None
        return ConsolidatedLawView(
            law_id=str(data["law_id"]),
            law_number=str(data["law_number"]),
            title_ar=str(data["title_ar"]),
            title_en=data.get("title_en"),
            year=int(data["year"]),
            instrument_type=InstrumentType(str(data["instrument_type"])),
            authority_rank=int(data["authority_rank"]),
            issuing_authority=str(data["issuing_authority"]),
            as_of_date=as_of,
            status_as_of=LawStatus(str(data["status_as_of"])),
            current_status=LawStatus(str(data["current_status"])),
            effective_from=eff_from,
            effective_to=parse_iso_date(data.get("effective_to")),
            superseded_by_law_id=data.get("superseded_by_law_id"),
            domains=tuple(data.get("domains") or ()),
            implementing_entities=tuple(data.get("implementing_entities") or ()),
            summary_ar=data.get("summary_ar"),
            summary_en=data.get("summary_en"),
            articles=tuple(_deserialize_article(a) for a in (data.get("articles") or ())),
            version=int(data["version"]),
            repeal_notice=_deserialize_notice(data.get("repeal_notice")),
            text_status=TextStatus(str(data.get("text_status") or "full_split")),
        )

    def get_article_as_of(
        self,
        law_id: str,
        article_number: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ArticleVersion]:
        data = self._get_json_cached(
            f"/v1/laws/{law_id}/articles/{article_number}",
            params={"as_of": as_of_date.isoformat() if as_of_date else None},
            principal=principal,
        )
        if data is None:
            return None
        return _deserialize_article(data)

    def get_law_history(
        self,
        law_id: str,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[LawHistoryView]:
        data = self._get_json_cached(
            f"/v1/laws/{law_id}/history",
            principal=principal,
        )
        if data is None:
            return None
        relations = []
        for rel in data.get("relations") or ():
            eff_date = parse_iso_date(rel["effective_date"])
            assert eff_date is not None
            relations.append(
                LawRelation(
                    source_law_id=str(rel["source_law_id"]),
                    target_law_id=str(rel["target_law_id"]),
                    relation_type=RelationType(str(rel["relation_type"])),
                    effective_date=eff_date,
                    target_articles=tuple(rel.get("target_articles") or ()),
                    note=str(rel.get("note") or ""),
                )
            )
        return LawHistoryView(
            law_id=str(data["law_id"]),
            law_number=str(data["law_number"]),
            current_status=LawStatus(str(data["current_status"])),
            events=tuple(_deserialize_event(e) for e in (data.get("events") or ())),
            relations=tuple(relations),
            chain_verified=bool(data["chain_verified"]),
        )

    def verify_citation(
        self,
        ref: CitationRef,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ImpactCheckResult:
        body = {
            "citation": {
                "law_id": ref.law_id,
                "article_number": ref.article_number,
                "pinned_version": ref.pinned_version,
                "relation": ref.relation,
            },
            "as_of": as_of_date.isoformat() if as_of_date else None,
        }
        resp = self._client.post(
            "/v1/laws/verify-citation",
            json=body,
            headers=self._headers(principal),
        )
        self._raise_for_auth(resp)
        resp.raise_for_status()
        return _deserialize_impact(resp.json())

    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[ImpactCheckResult]:
        if not refs:
            return []
        body = {
            "citations": [
                {
                    "law_id": r.law_id,
                    "article_number": r.article_number,
                    "pinned_version": r.pinned_version,
                    "relation": r.relation,
                }
                for r in refs
            ],
            "as_of": as_of_date.isoformat() if as_of_date else None,
        }
        resp = self._client.post(
            "/v1/laws/check-impacts",
            json=body,
            headers=self._headers(principal),
        )
        self._raise_for_auth(resp)
        resp.raise_for_status()
        return [_deserialize_impact(row) for row in (resp.json().get("results") or ())]

    def list_changes_since(
        self,
        since_seq: int = 0,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ChangeFeedPage:
        params: dict[str, Any] = {
            "since_seq": max(0, int(since_seq)),
            "limit": int(limit),
        }
        if entity_id:
            params["entity_id"] = entity_id
        resp = self._client.get(
            "/v1/releases/changes",
            params=params,
            headers=self._headers(principal),
        )
        self._raise_for_auth(resp)
        resp.raise_for_status()
        data = resp.json()
        return ChangeFeedPage(
            events=tuple(_deserialize_event(e) for e in (data.get("events") or ())),
            next_seq=int(data["next_seq"]),
            ledger_tip_seq=int(data["ledger_tip_seq"]),
            ledger_tip_hash=str(data["ledger_tip_hash"]),
        )

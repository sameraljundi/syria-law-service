"""Six strictly read-only MCP AI tools backed by `NationalLawPort`."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Mapping, Optional

from pydantic import ValidationError

from law_service.domain import (
    CitationRef,
    ConsumerPrincipal,
    InstrumentType,
    LawSearchFilter,
    NationalLawPort,
)
from law_service.interfaces.http.schemas import (
    ArticleVersionModel,
    CheckImpactsRequest,
    CheckImpactsResponse,
    ConsolidatedLawResponse,
    ImpactCheckResultModel,
    LawHistoryResponse,
    LawSearchHitModel,
    SearchLawsRequest,
    SearchLawsResponse,
    VerifyCitationRequest,
)


@dataclass(frozen=True)
class McpToolSpec:
    """MCP Tool registration descriptor with JSON Schema and read-only annotations."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[Mapping[str, Any], Optional[ConsumerPrincipal]], dict[str, Any]]

    def to_mcp_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        }


def _parse_optional_date(raw: Any, field_name: str = "as_of") -> Optional[date]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date for '{field_name}': {raw!r}") from exc


class LawMcpToolkit:
    """Binds the 6 read-only National Law MCP tools to any `NationalLawPort` implementation."""

    def __init__(
        self,
        law_port: NationalLawPort,
        *,
        default_principal: Optional[ConsumerPrincipal] = None,
    ) -> None:
        self._port = law_port
        self._default_principal = default_principal
        self._specs: dict[str, McpToolSpec] = {
            spec.name: spec for spec in self._build_specs()
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.to_mcp_dict() for spec in self._specs.values()]

    def tool_names(self) -> tuple[str, ...]:
        return tuple(self._specs.keys())

    def call_tool(
        self,
        name: str,
        arguments: Optional[Mapping[str, Any]] = None,
        *,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> dict[str, Any]:
        if name not in self._specs:
            raise KeyError(f"Unknown MCP tool: {name!r}")
        caller = principal or self._default_principal
        return self._specs[name].handler(arguments or {}, caller)

    def _build_specs(self) -> list[McpToolSpec]:
        return [
            McpToolSpec(
                name="search_laws",
                description=(
                    "Search active national laws, legislative decrees, and presidential decrees "
                    "with point-in-time (as_of) filtering and legal norm-hierarchy ranking."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["query"],
                    "properties": {
                        "query": {"type": "string", "minLength": 1},
                        "as_of": {"type": "string", "format": "date"},
                        "domains": {"type": "array", "items": {"type": "string"}},
                        "sector": {"type": "string"},
                        "entity_id": {"type": "string"},
                        "instrument_types": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": [e.value for e in InstrumentType],
                            },
                        },
                        "include_inactive": {"type": "boolean", "default": False},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                    },
                },
                handler=self._handle_search_laws,
            ),
            McpToolSpec(
                name="get_law_as_of",
                description=(
                    "Retrieve a consolidated national law or decree with all active articles "
                    "reconstructed exactly as they were in force on `as_of` (defaults to today)."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["law_id"],
                    "properties": {
                        "law_id": {"type": "string", "minLength": 1},
                        "as_of": {"type": "string", "format": "date"},
                    },
                },
                handler=self._handle_get_law_as_of,
            ),
            McpToolSpec(
                name="get_article_as_of",
                description=(
                    "Retrieve the exact version of a single legal article in force on `as_of` "
                    "(including amendment origin and SHA-256 content hash)."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["law_id", "article_number"],
                    "properties": {
                        "law_id": {"type": "string", "minLength": 1},
                        "article_number": {"type": "string", "minLength": 1},
                        "as_of": {"type": "string", "format": "date"},
                    },
                },
                handler=self._handle_get_article_as_of,
            ),
            McpToolSpec(
                name="get_law_history",
                description=(
                    "Retrieve the full immutable WORM lifecycle audit log and legislative "
                    "amendment/repeal DAG relations for a law."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["law_id"],
                    "properties": {
                        "law_id": {"type": "string", "minLength": 1},
                    },
                },
                handler=self._handle_get_law_history,
            ),
            McpToolSpec(
                name="verify_citation",
                description=(
                    "Verify whether a national law or article citation is currently ALIGNED, "
                    "AMENDED_SUPERIOR, SUSPENDED_SUPERIOR, REPEALED_SUPERIOR, or NOT_FOUND on `as_of`."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["law_id"],
                    "properties": {
                        "law_id": {"type": "string", "minLength": 1},
                        "article_number": {"type": "string"},
                        "pinned_version": {"type": "integer", "minimum": 1},
                        "relation": {"type": "string", "enum": ["IMPLEMENTS", "REFERS_TO"]},
                        "as_of": {"type": "string", "format": "date"},
                    },
                },
                handler=self._handle_verify_citation,
            ),
            McpToolSpec(
                name="check_citation_impacts",
                description=(
                    "Batch-verify Module B Entity Administrative Decree `legal_basis` anchors "
                    "against Module A national laws/decrees to detect superior-norm amendments or repeals."
                ),
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["citations"],
                    "properties": {
                        "citations": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 200,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["law_id"],
                                "properties": {
                                    "law_id": {"type": "string", "minLength": 1},
                                    "article_number": {"type": "string"},
                                    "pinned_version": {"type": "integer", "minimum": 1},
                                    "relation": {
                                        "type": "string",
                                        "enum": ["IMPLEMENTS", "REFERS_TO"],
                                    },
                                },
                            },
                        },
                        "as_of": {"type": "string", "format": "date"},
                    },
                },
                handler=self._handle_check_citation_impacts,
            ),
        ]

    # ── Handlers ─────────────────────────────────────────────────────────────

    def _handle_search_laws(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        req = SearchLawsRequest.model_validate(dict(args))
        as_of = req.as_of or date.today()
        hits = self._port.search_laws(
            LawSearchFilter(
                query=req.query,
                as_of_date=as_of,
                domains=req.normalized_domains(),
                entity_id=req.entity_id,
                instrument_types=tuple(req.instrument_types),
                include_inactive=req.include_inactive,
                include_drafts=False,
                limit=req.limit,
            ),
            principal=principal,
        )
        resp = SearchLawsResponse(
            query=req.query,
            as_of_date=as_of,
            count=len(hits),
            hits=[LawSearchHitModel.from_domain(h) for h in hits],
        )
        return resp.model_dump(mode="json")

    def _handle_get_law_as_of(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        law_id = str(args.get("law_id") or "").strip()
        if not law_id:
            raise ValueError("law_id is required")
        as_of = _parse_optional_date(args.get("as_of")) or date.today()
        view = self._port.get_law_as_of(law_id, as_of_date=as_of, principal=principal)
        if view is None:
            return {"found": False, "law_id": law_id, "as_of_date": as_of.isoformat()}
        data = ConsolidatedLawResponse.from_domain(view).model_dump(mode="json")
        data["found"] = True
        return data

    def _handle_get_article_as_of(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        law_id = str(args.get("law_id") or "").strip()
        article_number = str(args.get("article_number") or "").strip()
        if not law_id or not article_number:
            raise ValueError("law_id and article_number are required")
        as_of = _parse_optional_date(args.get("as_of")) or date.today()
        art = self._port.get_article_as_of(
            law_id,
            article_number,
            as_of_date=as_of,
            principal=principal,
        )
        if art is None:
            return {
                "found": False,
                "law_id": law_id,
                "article_number": article_number,
                "as_of_date": as_of.isoformat(),
            }
        data = ArticleVersionModel.from_domain(art).model_dump(mode="json")
        data["found"] = True
        return data

    def _handle_get_law_history(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        law_id = str(args.get("law_id") or "").strip()
        if not law_id:
            raise ValueError("law_id is required")
        hist = self._port.get_law_history(law_id, principal=principal)
        if hist is None:
            return {"found": False, "law_id": law_id}
        data = LawHistoryResponse.from_domain(hist).model_dump(mode="json")
        data["found"] = True
        return data

    def _handle_verify_citation(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        as_of = _parse_optional_date(args.get("as_of")) or date.today()
        citation_payload = {
            k: v
            for k, v in args.items()
            if k in ("law_id", "article_number", "pinned_version", "relation")
        }
        req = VerifyCitationRequest.model_validate(
            {"citation": citation_payload, "as_of": as_of}
        )
        res = self._port.verify_citation(
            req.citation.to_domain(),
            as_of_date=as_of,
            principal=principal,
        )
        return ImpactCheckResultModel.from_domain(res).model_dump(mode="json")

    def _handle_check_citation_impacts(
        self, args: Mapping[str, Any], principal: Optional[ConsumerPrincipal]
    ) -> dict[str, Any]:
        req = CheckImpactsRequest.model_validate(dict(args))
        as_of = req.as_of or date.today()
        results = self._port.check_citation_impacts(
            [c.to_domain() for c in req.citations],
            as_of_date=as_of,
            principal=principal,
        )
        models = [ImpactCheckResultModel.from_domain(r) for r in results]
        return CheckImpactsResponse(
            as_of_date=as_of,
            needs_review_count=sum(1 for m in models if m.needs_legal_review),
            results=models,
        ).model_dump(mode="json")


def format_mcp_call_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    """Format tool execution output according to MCP 2024-11-05 `tools/call` schema."""
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    out: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if not is_error and isinstance(payload, dict):
        out["structuredContent"] = payload
    return out

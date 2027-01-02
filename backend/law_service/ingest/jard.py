"""Reviewed Jard update feed for new presidential and legislative decrees.

Jard is a secondary archive. This module collects candidates into a review queue
and enacts only after an explicit approval. It is never used on the answer path.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urljoin

from law_service.application import DraftArticleInput, EnactLawCommand, LawCommandService
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawStatus,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork
from law_service.ingest.articles import split_articles
from law_service.ingest.clean import clean_extracted_text
from law_service.ingest.identity import parse_signing_date_from_arabic
from law_service.ingest.pipeline import write_amendment_links, IngestReport, PreparedLaw

JARD_MCP_URL = "https://jard.chat/mcp/v1"
JARD_SITEMAP_URL = "https://jard.chat/sitemap.xml"
JARD_BASE = "https://jard.chat"

_DECREE_SLUG_RE = re.compile(
    r"/decisions/(presidential-decree|legislative-decree)-(\d+)-((?:19|20)\d{2})$"
)
_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_CENTRAL = ConsumerPrincipal(
    consumer_id="jard-reviewer",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)


@dataclass
class JardCandidate:
    law_id: str
    slug: str
    jard_url: str
    instrument_guess: str
    number: str
    year: int
    publication_date: Optional[str] = None
    signing_date: Optional[str] = None
    title_ar: str = ""
    archived_text: str = ""
    original_source_url: str = ""
    review_status: str = "pending_review"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _HrefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if data and data.strip():
            self._chunks.append(data.strip())

    @property
    def text(self) -> str:
        return "\n".join(self._chunks)


def _http_get(url: str, *, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "national-law-service-ingest/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _mcp_rpc(api_key: str, method: str, params: dict[str, Any], *, req_id: int = 1) -> Any:
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
    ).encode("utf-8")
    req = urllib.request.Request(
        JARD_MCP_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "national-law-service-ingest/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    if raw.lstrip().startswith("{"):
        body = json.loads(raw)
    else:
        # Streamable HTTP may wrap JSON in SSE `data:` lines.
        data_lines = [
            line[5:].strip()
            for line in raw.splitlines()
            if line.startswith("data:")
        ]
        body = json.loads(data_lines[-1]) if data_lines else {}
    if "error" in body:
        raise RuntimeError(f"Jard MCP error: {body['error']}")
    return body.get("result")


def list_decree_slugs_from_sitemap() -> list[str]:
    xml = _http_get(JARD_SITEMAP_URL)
    slugs = []
    for match in re.finditer(r"https://jard\.chat(/decisions/[a-z0-9\-]+)", xml):
        path = match.group(1)
        if _DECREE_SLUG_RE.search(path):
            slugs.append(path)
    return sorted(set(slugs))


def parse_decision_page(url: str, html: str) -> JardCandidate:
    parser = _HrefParser()
    parser.feed(html)
    full_text = parser.text.translate(_DIGIT_MAP)
    archived = full_text
    marker = "النص المؤرشف الكامل"
    if marker in full_text:
        archived = full_text.split(marker, 1)[1]
        for stop in (
            "قرارات أخرى صادرة",
            "أرشيف بحثي مستقل",
            "© 2026",
            "جَرد — جميع الحقوق",
        ):
            if stop in archived:
                archived = archived.split(stop, 1)[0]
    text = archived.strip() or full_text
    path = url.replace(JARD_BASE, "")
    match = _DECREE_SLUG_RE.search(path)
    if not match:
        raise ValueError(f"Not a presidential/legislative decree URL: {url}")
    kind, number, year = match.group(1), match.group(2), int(match.group(3))
    prefix = "PRES-DEC" if kind == "presidential-decree" else "LEG-DECREE"
    pub = None
    pub_match = re.search(r"تاريخ النشر:\s*((?:19|20)\d{2}-\d{2}-\d{2})", full_text)
    if not pub_match:
        pub_match = re.search(r"((?:19|20)\d{2}-\d{2}-\d{2})", full_text)
    if pub_match:
        pub = pub_match.group(1)
    signing = parse_signing_date_from_arabic(text)
    original = ""
    for href in parser.hrefs:
        if any(host in href for host in ("sana.sy", "t.me", "telegram")):
            original = href
            break
    title = ""
    for line in text.splitlines():
        if "مرسوم" in line or "المرسوم" in line:
            title = line[:500]
            break
    notes = [
        "Jard archived text is a snapshot; verify the original SANA or Telegram post before citation.",
        "Do not enact until central review.",
    ]
    if "المادة" not in text and "مادة" not in text:
        notes.append("Archived page has no المادة text; keep in review.")
    if re.search(rf"عام\s*{year}", text) is None and str(year) not in text:
        notes.append("Archived text does not clearly repeat the slug year; review before enacting.")
    return JardCandidate(
        law_id=f"{prefix}-{int(number)}-{year}",
        slug=path.rsplit("/", 1)[-1],
        jard_url=url,
        instrument_guess=kind,
        number=str(int(number)),
        year=year,
        publication_date=pub,
        signing_date=signing.isoformat() if signing else None,
        title_ar=title or f"{kind} {number}/{year}",
        archived_text=text,
        original_source_url=original or url,
        notes=notes,
    )


def classify_from_archived_text(candidate: JardCandidate) -> JardCandidate:
    """Resolve instrument type from archived legal text, not the Jard slug alone."""
    text = candidate.archived_text
    num = re.escape(candidate.number)
    legislative = bool(
        re.search(rf"مرسوم(?:اً|ًا)?\s+تشريعي(?:اً|ًا)?\s*(?:رقم)?\s*\(?{num}\)?", text)
        or re.search(rf"المرسوم\s+التشريعي\s*(?:رقم)?\s*\(?{num}\)?", text)
    )
    presidential = bool(re.search(rf"(?:المرسوم|مرسوم)\s*رقم\s*\(?{num}\)?", text)) and not legislative
    if legislative and candidate.instrument_guess != "legislative-decree":
        candidate.notes.append("Archived text looks legislative; slug said presidential.")
        candidate.law_id = f"LEG-DECREE-{candidate.number}-{candidate.year}"
        candidate.instrument_guess = "legislative-decree"
        candidate.review_status = "pending_review"
    elif presidential and candidate.instrument_guess != "presidential-decree":
        candidate.notes.append("Archived text looks presidential; slug said legislative.")
        candidate.law_id = f"PRES-DEC-{candidate.number}-{candidate.year}"
        candidate.instrument_guess = "presidential-decree"
    return candidate


def fetch_mcp_decisions(api_key: str) -> list[dict[str, Any]]:
    result = _mcp_rpc(api_key, "tools/call", {"name": "list_decisions", "arguments": {}})
    if isinstance(result, dict) and "content" in result:
        # MCP tool results are often a list of text blocks.
        texts = []
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("text"):
                texts.append(block["text"])
        joined = "\n".join(texts)
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                for key in ("decisions", "items", "results", "data"):
                    if isinstance(parsed.get(key), list):
                        return parsed[key]
        except json.JSONDecodeError:
            return [{"raw": joined}]
    if isinstance(result, list):
        return result
    return []


def collect_jard_candidates(
    *,
    existing_ids: Iterable[str],
    queue_dir: Path,
    api_key: str = "",
    newer_than: Optional[date] = None,
) -> list[JardCandidate]:
    """Collect new presidential/legislative decrees into a review queue. Does not enact."""
    existing = set(existing_ids)
    existing_numbers = set()
    for law_id in existing:
        m = re.search(r"(?:PRES-DEC|LEG-DECREE)-(\d+)-((?:19|20)\d{2})$", law_id)
        if m:
            existing_numbers.add((str(int(m.group(1))), int(m.group(2))))
    queue_dir.mkdir(parents=True, exist_ok=True)
    slugs: list[str] = []
    if api_key:
        try:
            records = fetch_mcp_decisions(api_key)
            for rec in records:
                url = str(rec.get("url") or rec.get("jard_url") or "")
                if "/decisions/" in url:
                    slugs.append(url.replace(JARD_BASE, ""))
        except Exception:
            slugs = []
    if not slugs:
        slugs = list_decree_slugs_from_sitemap()

    by_number_year: dict[tuple[str, int], list[JardCandidate]] = {}
    collected: list[JardCandidate] = []
    for slug in slugs:
        url = urljoin(JARD_BASE, slug if slug.startswith("/") else f"/decisions/{slug}")
        if not _DECREE_SLUG_RE.search(url.replace(JARD_BASE, "")):
            continue
        try:
            html = _http_get(url)
            candidate = classify_from_archived_text(parse_decision_page(url, html))
        except (urllib.error.URLError, ValueError, TimeoutError):
            continue
        if candidate.law_id in existing or (candidate.number, candidate.year) in existing_numbers:
            continue
        archived = candidate.archived_text
        decree_header = re.search(
            rf"(?:المرسوم|مرسوم)\s*(?:التشريعي\s*)?(?:رقم)?\s*\(?{re.escape(candidate.number)}\)?",
            archived,
        )
        looks_like_local_decision = (
            ("محافظ" in archived or "قرار رقم" in archived)
            and "رئيس الجمهورية" not in archived
            and "يرسم ما يلي" not in archived
        )
        if looks_like_local_decision or not decree_header:
            continue
        if candidate.year < 2024:
            candidate.notes.append("Slug year is before Jard coverage; queued only if still unmatched.")
        if newer_than:
            stamp = candidate.signing_date or candidate.publication_date
            if stamp and date.fromisoformat(stamp) < newer_than:
                continue
            if candidate.year < newer_than.year:
                continue
        by_number_year.setdefault((candidate.number, candidate.year), []).append(candidate)

    for (_num, _year), group in by_number_year.items():
        kinds = {c.instrument_guess for c in group}
        if len(kinds) > 1:
            for cand in group:
                cand.review_status = "pending_review"
                cand.notes.append(
                    "Jard filed the same number/year as both presidential and legislative; resolve from archived text."
                )
        for cand in group:
            out = queue_dir / f"{cand.slug}.json"
            if out.exists():
                try:
                    existing_item = json.loads(out.read_text(encoding="utf-8"))
                    if existing_item.get("review_status") in {"approved", "rejected", "enacted"}:
                        continue
                except (ValueError, OSError):
                    pass
            collected.append(cand)
            out.write_text(json.dumps(cand.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return collected


def approve_and_enact(
    *,
    queue_file: Path,
    sqlite_db: Path,
    reviewer: str = "",
) -> dict[str, Any]:
    """Enact one explicitly reviewed & approved Jard decree through the existing write path."""
    payload = json.loads(queue_file.read_text(encoding="utf-8"))
    status = payload.get("review_status")
    if status != "approved":
        raise RuntimeError(
            f"Refusing to enact queue item with review_status={status!r}; "
            "a human reviewer must set review_status to 'approved' after verifying against the Official Gazette."
        )
    reviewer_id = reviewer.strip() or str(payload.get("reviewed_by") or "").strip()
    if not reviewer_id:
        raise RuntimeError("Refusing to enact without reviewer identification (pass --reviewer or set reviewed_by).")
    text = payload.get("archived_text") or ""
    if "المادة" not in text and "مادة" not in text:
        raise RuntimeError("Refusing to enact Jard text without المادة article headings")
    if "رئيس الجمهورية" not in text and "مرسوم تشريعي" not in text and "المرسوم رقم" not in text:
        raise RuntimeError("Refusing to enact a Jard item that is not a presidential or legislative decree")
    cleaned = clean_extracted_text(text, source_kind="marsoum")
    body = cleaned.body or text
    split = split_articles(body)
    law_id = payload["law_id"]
    year = int(payload["year"])
    number = str(payload["number"])
    if law_id.startswith("LEG-DECREE-"):
        inst = InstrumentType.LEGISLATIVE_DECREE
        law_number = f"Legislative Decree {number}/{year}"
        authority = "President of the Republic (Legislative)"
    else:
        inst = InstrumentType.PRESIDENTIAL_DECREE
        law_number = f"Presidential Decree {number}/{year}"
        authority = "President of the Republic"
    signing = payload.get("signing_date") or payload.get("publication_date")
    effective = date.fromisoformat(signing) if signing else date(year, 1, 1)
    # Build and validate PreparedLaw BEFORE writing to the database so approval cannot crash half-way.
    prepared = PreparedLaw(
        law_id=law_id,
        law_number=law_number,
        title_ar=payload.get("title_ar") or law_number,
        year=year,
        instrument_type=inst,
        issuing_authority=authority,
        effective_from=effective,
        effective_to=None,
        date_precision="day" if signing else "year",
        articles=split.articles,
        unsplit=split.unsplit,
        aliases=(),
        keywords=(),
        body=body,
        source_path=str(queue_file),
        source_tag="jard",
        page_active=True,
    )
    now_utc = datetime.now(timezone.utc)
    cmd = LawCommandService(lambda: SqliteUnitOfWork(sqlite_db))
    cmd.enact_law(
        EnactLawCommand(
            law_id=law_id,
            law_number=law_number,
            title_ar=(payload.get("title_ar") or law_number)[:500],
            year=year,
            instrument_type=inst,
            issuing_authority=authority,
            effective_from=effective,
            initial_status=LawStatus.ACTIVE,
            articles=tuple(
                DraftArticleInput(article_number=num, text_ar=txt if txt.strip() else law_number)
                for num, txt in split.articles
            ),
            keywords=(
                "source:jard",
                f"source_file:{queue_file.as_posix()}",
                f"source_sha256:{hashlib.sha256(queue_file.read_bytes()).hexdigest()}",
                f"jard_url:{payload.get('jard_url', '')}",
                f"original_source:{payload.get('original_source_url', '')}",
                f"reviewed_by:{reviewer_id}",
                *(("unsplit",) if split.unsplit else ()),
            ),
            aliases=(payload.get("title_ar") or law_number,),
            reason=f"Reviewed Jard ingest ({reviewer_id}) from {payload.get('jard_url')}",
            occurred_at=now_utc,
        ),
        _CENTRAL,
    )
    report = IngestReport(started_at=now_utc.isoformat())
    write_amendment_links(
        [prepared],
        uow_factory=lambda: SqliteUnitOfWork(sqlite_db),
        report=report,
    )
    payload["review_status"] = "enacted"
    payload["reviewed_by"] = reviewer_id
    payload["reviewed_at"] = now_utc.isoformat()
    queue_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"law_id": law_id, "relations_written": report.relations_written}


def default_api_key() -> str:
    return os.getenv("JARD_API_KEY", "").strip()

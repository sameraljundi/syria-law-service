"""Rebuild the canonical national-law SQLite corpus from local PDF/TXT sources."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from law_service.application import (
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
)
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    GraphCycleError,
    LawRelation,
    LawStatus,
    RelationType,
)
from law_service.infrastructure.persistence import (
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    init_sqlite_database,
)
from law_service.ingest.application_period import (
    parse_end_of_application,
    parse_in_force_date,
)
from law_service.ingest.articles import split_articles
from law_service.ingest.broken_letters import mark_broken_letters
from law_service.ingest.clean import clean_extracted_text
from law_service.ingest.corpus_check import review_corpus, severe_losses
from law_service.ingest.corpus_spelling import repair_corpus_spelling
from law_service.ingest.extensions import apply_extensions
from law_service.ingest.extract import (
    extract_pdf_scan_url,
    extract_pdftotext_pages,
    extract_source_text,
    require_pdftotext,
    require_pypdf,
)
from law_service.ingest.history import HistoryUpdate, continue_history
from law_service.ingest.html_source import (
    HTML_TEXT_MARKER,
    HtmlPages,
    html_scan_url,
    html_to_text,
    read_html,
)
from law_service.ingest.identity import (
    clean_source_title,
    filename_aliases,
    is_standalone_implementing_instructions,
    page_source_not_in_force,
    parse_filename_identity,
    parse_gregorian_date,
    parse_issue_date,
    parse_publication_date,
    resolve_identity,
)
from law_service.ingest.law_names import LawNames
from law_service.ingest.marsoum_archive import (
    ID_CORRECTED_PREFIX,
    SCAN_TEXT_DOUBTFUL_MARKER,
    TEXT_FROM_SCAN_MARKER,
    ArchiveRecord,
    ScanCheck,
    check_scan_text,
    correct_title,
    read_archive_record,
)
from law_service.ingest.quoted_articles import quoted_article_keywords
from law_service.ingest.relations import extract_relation_candidates
from law_service.ingest.shared_text import mark_shared_texts
from law_service.ingest.supplements import fill_missing_articles

UNCONFIRMED_LINK_NOTE = (
    "unconfirmed ingested amendment/repeal/reference link; target article text and status unchanged"
)

DEMO_LAW_IDS = frozenset(
    {
        "CONST-2012",
        "LAW-10-2007",
        "LAW-18-2021",
        "LEG-DECREE-9-2024",
        "LAW-24-2010",
        "LEG-DECREE-2-2025",
        "LEG-DECREE-8-2025",
        "PRES-DEC-50-2020",
        "PRES-DEC-40-2025",
        "CAB-RES-12-2023",
        "CAB-RES-20-2025",
        "REG-4-2024",
        "LAW-5-2026",
        "LAW-88-2027",
    }
)

IMPORT_ACTOR_ID = "batch-ingestor"
_CENTRAL = ConsumerPrincipal(
    consumer_id=IMPORT_ACTOR_ID,
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)

# The PDF of Law 31/2006 is too damaged to split. Its HTML page gives articles 1 to 565.
_LAW_31_2006_ARTICLES = [str(number) for number in range(1, 566)]

_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
_SKIP_MARSOUM_TYPES = ("قرار",)
_WORD_RE = re.compile(r"[\w\u0600-\u06FF]+", re.U)
_LINK_ONLY_RE = re.compile(r"اذهب\s+الى\s+الرابط|الرابط\s+المرفق|يرجى\s+تحميل\s+الملف|الضغط\s+على\s+الرابط")
_MIN_BODY_WORDS = 15
# Two saved pages of one law differ by a few characters in the signing date.
_SAME_TEXT_TOLERANCE = 0.02


@dataclass
class PreparedLaw:
    law_id: str
    law_number: str
    title_ar: str
    year: int
    instrument_type: Any
    issuing_authority: str
    effective_from: Any
    effective_to: Any
    date_precision: str
    articles: tuple[tuple[str, str], ...]
    unsplit: bool
    aliases: tuple[str, ...]
    keywords: tuple[str, ...]
    body: str
    source_path: str
    source_tag: str
    page_active: bool
    article_notes: tuple[tuple[str, str], ...] = ()


@dataclass
class IngestReport:
    started_at: str
    finished_at: str = ""
    sqlite_db: str = ""
    discovered: int = 0
    ingested: int = 0
    skipped_no_id: list[dict[str, str]] = field(default_factory=list)
    skipped_image_only: list[dict[str, str]] = field(default_factory=list)
    skipped_empty: list[dict[str, str]] = field(default_factory=list)
    prepare_errors: list[dict[str, str]] = field(default_factory=list)
    collisions: list[dict[str, str]] = field(default_factory=list)
    date_precision: dict[str, int] = field(default_factory=lambda: {"day": 0, "month": 0, "year": 0})
    unsplit_ids: list[str] = field(default_factory=list)
    enact_errors: list[dict[str, str]] = field(default_factory=list)
    relations_written: int = 0
    relations_queued: list[dict[str, str]] = field(default_factory=list)
    status_changes: list[dict[str, str]] = field(default_factory=list)
    verification: dict[str, Any] = field(default_factory=dict)
    content_review: dict[str, Any] = field(default_factory=dict)
    history: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_marsoum_ministerial(path: Path, headers: dict[str, str], title: str) -> bool:
    blob = f"{path.name} {headers.get('type', '')} {headers.get('title', '')} {title}"
    if "مرسوم" in blob:
        return False
    return any(token in blob for token in _SKIP_MARSOUM_TYPES)


def discover_parliament_pdfs(laws_dir: Path) -> list[Path]:
    if not laws_dir.is_dir():
        return []
    return sorted(p for p in laws_dir.rglob("*.pdf") if p.is_file() and not p.name.startswith("."))


def discover_marsoum_sources(marsoum_dir: Path) -> tuple[list[Path], list[dict[str, str]]]:
    """Prefer .txt, then named PDFs. Image-only scans are reported and skipped."""
    sources: list[Path] = []
    image_only: list[dict[str, str]] = []
    if not marsoum_dir.is_dir():
        return sources, image_only

    grouped: dict[tuple[str, str], dict[str, Path]] = {}
    for path in marsoum_dir.rglob("*"):
        if not path.is_file() or path.name.startswith("."):
            continue
        if "images" in path.parts:
            continue
        rel = path.relative_to(marsoum_dir)
        if len(rel.parts) < 3 or not rel.parts[0].isdigit():
            continue
        suffix = path.suffix.lower()
        if suffix not in {".txt", ".pdf", *_IMAGE_SUFFIXES}:
            continue
        stem = re.sub(r"_\d+$", "", path.stem)
        key = (str(path.parent.relative_to(marsoum_dir)), stem)
        grouped.setdefault(key, {})
        # Keep the first image path; txt/pdf still win below.
        if suffix not in grouped[key] or suffix in {".txt", ".pdf"}:
            grouped[key][suffix] = path

    for (_parent, stem), files in sorted(grouped.items()):
        if ".txt" in files:
            sources.append(files[".txt"])
        elif ".pdf" in files:
            sources.append(files[".pdf"])
        elif any(suf in files for suf in _IMAGE_SUFFIXES):
            image_path = next(files[suf] for suf in _IMAGE_SUFFIXES if suf in files)
            image_only.append(
                {
                    "path": str(image_path),
                    "title": stem,
                    "reason": "image-only marsoum scan; OCR is out of scope",
                }
            )

    ingested_keys = set()
    for src in sources:
        ident = parse_filename_identity(src)
        if ident:
            ingested_keys.add(ident.law_id)

    for index_name in ("results.json", "results-2026.json"):
        index_path = marsoum_dir / index_name
        if not index_path.is_file():
            continue
        try:
            records = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(records, list):
            continue
        for rec in records:
            title = str(rec.get("title") or "")
            text = str(rec.get("text") or "").strip()
            if "مرسوم" not in title:
                continue
            ident = parse_filename_identity(Path(title.replace(":", " ") + ".txt"))
            if ident and ident.law_id in ingested_keys:
                continue
            if text and ("المادة" in text or "مادة" in text):
                continue
            image_only.append(
                {
                    "path": str(rec.get("url") or index_path),
                    "title": title,
                    "reason": "image-only marsoum scan; OCR is out of scope",
                }
            )

    images_dir = marsoum_dir / "images"
    if images_dir.is_dir():
        seen_hashes: set[str] = set()
        for path in sorted(images_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {*_IMAGE_SUFFIXES, ".pdf"}:
                continue
            doc_hash = path.name.split("_", 1)[0]
            if doc_hash in seen_hashes:
                continue
            seen_hashes.add(doc_hash)
            image_only.append(
                {
                    "path": str(path),
                    "title": path.name,
                    "reason": "image-only marsoum scan; OCR is out of scope",
                }
            )
    return sources, image_only


def _word_count(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def _is_missing_body(body: str) -> bool:
    stripped = (body or "").strip()
    if not stripped:
        return True
    if _LINK_ONLY_RE.search(stripped) and _word_count(stripped) < 40:
        return True
    if _word_count(stripped) <= _MIN_BODY_WORDS:
        return True
    if "pdf._" in stripped and _word_count(stripped) < 40:
        return True
    return False


def source_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _decree_number(law_id: str) -> Optional[str]:
    """Return "102" for PRES-DEC-102-2026, and None for an instrument that is no decree."""
    return law_id.split("-")[-2] if "DEC" in law_id else None


def _html_text(page: Optional[Path]) -> str:
    """Return the text of the saved page, or nothing when there is no page or it holds no law."""
    if page is None:
        return ""
    text = html_to_text(read_html(page))
    return "" if _is_missing_body(clean_extracted_text(text).body) else text


def _scan_url(path: Path, page: Optional[Path]) -> str:
    return extract_pdf_scan_url(path) or (html_scan_url(read_html(page)) if page else "")


def prepare_source(
    path: Path, *, source_tag: str, html_pages: HtmlPages = HtmlPages({})
) -> tuple[Optional[PreparedLaw], Optional[dict[str, str]]]:
    kind = "marsoum" if source_tag == "syrian_memory_marsoum" else "parliament"
    page = html_pages.find(path) if kind == "parliament" else None
    html_text = _html_text(page)
    raw = html_text or extract_source_text(path)
    cleaned = clean_extracted_text(raw, source_kind=kind)
    identity_text = cleaned.metadata_text
    if path.suffix.lower() == ".pdf" and not html_text:
        # Keep parliament identity/status on pdftotext order when alignment drops a header token.
        order_cleaned = clean_extracted_text(
            "\n".join(extract_pdftotext_pages(path)),
            source_kind=kind,
        )
        identity_text = order_cleaned.metadata_text
    title_hint = cleaned.marsoum_headers.get("title") or clean_source_title(path)
    if kind == "marsoum" and _is_marsoum_ministerial(path, cleaned.marsoum_headers, title_hint):
        return None, {
            "path": str(path),
            "reason": "ministerial decision left out of Module A",
        }
    archive = ArchiveRecord()
    identity_path = path
    if kind == "marsoum":
        archive = read_archive_record(path, cleaned.marsoum_headers.get("id", ""))
        archive_title = correct_title(title_hint, archive)
        if archive_title != title_hint:
            title_hint = archive_title
            identity_path = path.with_name(re.sub(r"[/:]", " ", archive_title) + path.suffix)
    year_hint = None
    header_date = (cleaned.marsoum_headers.get("date") or "").strip()
    if len(header_date) >= 4 and header_date[:4].isdigit():
        year_hint = int(header_date[:4])
    identity = resolve_identity(
        identity_path,
        identity_text,
        title_hint=title_hint,
        year_hint=year_hint,
        source_kind=kind,
    )
    if identity is None and identity_text != cleaned.metadata_text:
        identity = resolve_identity(
            identity_path,
            cleaned.metadata_text,
            title_hint=title_hint,
            year_hint=year_hint,
            source_kind=kind,
        )
    if identity is None:
        reason = (
            "implementing instructions without own instrument id"
            if is_standalone_implementing_instructions(path)
            else "no reliable instrument id"
        )
        return None, {"path": str(path), "reason": reason}
    body = cleaned.body.strip()
    missing_body = _is_missing_body(body)
    if not body:
        body = title_hint or identity.law_number
        missing_body = True

    issue_date = parse_issue_date(identity_text) or parse_issue_date(cleaned.metadata_text)
    publication_date = parse_publication_date(identity_text) or parse_publication_date(
        cleaned.metadata_text
    )
    date_parse = parse_gregorian_date(
        metadata_text=identity_text or cleaned.metadata_text,
        marsoum_headers=cleaned.marsoum_headers,
        path=path,
        year_hint=identity.year,
        body=body,
    )
    scan = ScanCheck()
    if archive.is_scan:
        scan = check_scan_text(
            body, number=_decree_number(identity.law_id), year=identity.year, archive_year=year_hint
        )
    # A misread year makes every date in the text unreliable. The archive's own date stays.
    in_force = None if scan.wrong_year else parse_in_force_date(
        body,
        issue_date=issue_date or date_parse.value,
        publication_date=publication_date,
        year_hint=identity.year,
    )
    effective_from = in_force or date_parse.value
    effective_to = None if scan.wrong_year else parse_end_of_application(
        body,
        start=effective_from,
        issue_date=issue_date or date_parse.value,
        publication_date=publication_date,
    )
    date_precision = "day" if in_force else date_parse.precision
    split = split_articles(body)
    filled_articles, supplement_keywords, article_notes = fill_missing_articles(
        identity.law_id, split.articles
    )
    articles = tuple(
        (num, text if text.strip() else identity.law_number) for num, text in filled_articles
    )
    title_ar = clean_source_title(path, identity.title_hint or title_hint or identity.law_number)[:500]
    if cleaned.marsoum_headers.get("title"):
        title_ar = title_hint[:500]
    aliases = filename_aliases(identity_path, title_ar)
    keywords = [
        f"date_precision:{date_precision}",
        f"source:{source_tag}",
        f"source_file:{path.as_posix()}",
        f"source_sha256:{source_file_sha256(path)}",
    ]
    if html_text and page is not None:
        keywords.extend(
            (
                HTML_TEXT_MARKER,
                f"text_source_file:{page.as_posix()}",
                f"text_source_sha256:{source_file_sha256(page)}",
            )
        )
    if issue_date:
        keywords.append(f"issue_date:{issue_date.isoformat()}")
    if publication_date:
        keywords.append(f"publication_date:{publication_date.isoformat()}")
    if in_force:
        keywords.append("start_date:in_force")
    if effective_to:
        keywords.append(f"end_date:{effective_to.isoformat()}")
    keywords.extend(supplement_keywords)
    keywords.extend(quoted_article_keywords(body))
    if archive.is_scan:
        keywords.append(TEXT_FROM_SCAN_MARKER)
    if scan.doubtful:
        keywords.append(SCAN_TEXT_DOUBTFUL_MARKER)
    if identity_path != path:
        misread = parse_filename_identity(path, year_hint=year_hint)
        if misread:
            keywords.append(f"{ID_CORRECTED_PREFIX}{misread.law_id}")
    if split.unsplit:
        keywords.append("unsplit")
    if missing_body:
        keywords.append("missing_body")
        if path.suffix.lower() == ".pdf":
            scan_url = _scan_url(path, page)
            if scan_url:
                keywords.append(f"scan_url:{scan_url}")
    source_not_in_force = page_source_not_in_force(identity_text) or page_source_not_in_force(
        cleaned.metadata_text
    )
    if source_not_in_force:
        keywords.append("source_status:not_in_force")
    prepared = PreparedLaw(
        law_id=identity.law_id,
        law_number=identity.law_number,
        title_ar=title_ar,
        year=identity.year,
        instrument_type=identity.instrument_type,
        issuing_authority=identity.issuing_authority,
        effective_from=effective_from,
        effective_to=effective_to,
        date_precision=date_precision,
        articles=articles,
        unsplit=split.unsplit,
        aliases=aliases,
        keywords=tuple(keywords),
        body=body,
        source_path=str(path),
        source_tag=source_tag,
        page_active=not source_not_in_force,
        article_notes=tuple(sorted(article_notes.items())),
    )
    return prepared, None


def _collision_rank(prepared: PreparedLaw) -> tuple[int, int]:
    path = Path(prepared.source_path)
    filename_id = parse_filename_identity(path, year_hint=prepared.year)
    own_filename = 1 if filename_id and filename_id.law_id == prepared.law_id else 0
    instructions = 0 if is_standalone_implementing_instructions(path) else 1
    return (instructions, own_filename)


def _page_date_is_signed(prepared: PreparedLaw) -> bool:
    """True when the page's own date also stands in the text, as in "الموافق لـ 1 / 9 / 2016"."""
    prefix = "issue_date:"
    issued = next((word[len(prefix) :] for word in prepared.keywords if word.startswith(prefix)), "")
    if not issued:
        return False
    year, month, day = (int(part) for part in issued.split("-"))
    gap = r"\s*[-/]\s*"
    return re.search(rf"(?<!\d)0?{day}{gap}0?{month}{gap}{year}(?!\d)", prepared.body) is not None


def _prefer_collision(current: PreparedLaw, incoming: PreparedLaw) -> PreparedLaw:
    """Choose between two sources of one law: the fuller text, or the right date for the same text."""
    ranks = _collision_rank(current), _collision_rank(incoming)
    if ranks[0] != ranks[1]:
        return incoming if ranks[1] > ranks[0] else current
    sizes = len(current.body), len(incoming.body)
    if abs(sizes[0] - sizes[1]) > _SAME_TEXT_TOLERANCE * max(sizes):
        return incoming if sizes[1] > sizes[0] else current
    if incoming.source_path.endswith(".txt"):
        return incoming
    return incoming if _page_date_is_signed(incoming) and not _page_date_is_signed(current) else current


def finalize_corpus(laws: list[PreparedLaw]) -> list[PreparedLaw]:
    """Apply what needs every law: texts stored twice, spelling seen in other laws, and later extensions."""
    repaired = repair_corpus_spelling(mark_shared_texts(laws))
    return apply_extensions(mark_broken_letters(repaired))


def prepare_corpus(
    *,
    laws_dir: Path,
    marsoum_dir: Path,
    html_dir: Optional[Path] = None,
    limit: int = 0,
    report: Optional[IngestReport] = None,
) -> list[PreparedLaw]:
    require_pdftotext()
    require_pypdf()
    report = report or IngestReport(started_at=_utc_now().isoformat())
    marsoum_sources, image_only = discover_marsoum_sources(marsoum_dir)
    report.skipped_image_only.extend(image_only)

    html_pages = HtmlPages.read(html_dir)
    by_id: dict[str, PreparedLaw] = {}
    sources: list[tuple[Path, str]] = [
        (path, "syrian_law_1920_2024") for path in discover_parliament_pdfs(laws_dir)
    ]
    sources.extend((path, "syrian_memory_marsoum") for path in marsoum_sources)

    for path, tag in sources:
        try:
            prepared, skip = prepare_source(path, source_tag=tag, html_pages=html_pages)
        except Exception as exc:
            report.prepare_errors.append({"path": str(path), "reason": repr(exc)})
            continue
        if skip:
            if skip.get("reason") in {
                "no reliable instrument id",
                "implementing instructions without own instrument id",
            }:
                report.skipped_no_id.append(skip)
            else:
                report.skipped_empty.append(skip)
            continue
        assert prepared is not None
        existing = by_id.get(prepared.law_id)
        if existing is None:
            by_id[prepared.law_id] = prepared
            continue
        kept = _prefer_collision(existing, prepared)
        dropped = prepared if kept is existing else existing
        report.collisions.append(
            {
                "law_id": prepared.law_id,
                "kept": kept.source_path,
                "dropped": dropped.source_path,
            }
        )
        by_id[prepared.law_id] = kept

    ordered = finalize_corpus(list(by_id.values()))
    if limit > 0:
        ordered = ordered[:limit]
    report.discovered = len(ordered)
    return ordered


def _uow_factory_for(sqlite_db: Optional[Path], postgres_url: str) -> Callable[[], Any]:
    if postgres_url:
        return lambda: PostgresUnitOfWork(postgres_url)
    assert sqlite_db is not None
    return lambda: SqliteUnitOfWork(sqlite_db)


def enact_prepared_laws(
    laws: list[PreparedLaw],
    *,
    uow_factory: Callable[[], Any],
    report: IngestReport,
) -> None:
    cmd = LawCommandService(uow_factory)
    now = _utc_now()
    total = len(laws)
    for idx, prepared in enumerate(laws, start=1):
        notes = dict(prepared.article_notes)
        try:
            cmd.enact_law(
                EnactLawCommand(
                    law_id=prepared.law_id,
                    law_number=prepared.law_number,
                    title_ar=prepared.title_ar,
                    year=prepared.year,
                    instrument_type=prepared.instrument_type,
                    issuing_authority=prepared.issuing_authority,
                    effective_from=prepared.effective_from,
                    effective_to=prepared.effective_to,
                    initial_status=LawStatus.ACTIVE,
                    articles=tuple(
                        DraftArticleInput(
                            article_number=num,
                            text_ar=text,
                            amendment_note=notes.get(num),
                        )
                        for num, text in prepared.articles
                    ),
                    domains=("general",),
                    keywords=prepared.keywords,
                    aliases=prepared.aliases,
                    reason=f"Corpus rebuild from {prepared.source_tag}",
                    occurred_at=now,
                ),
                _CENTRAL,
            )
            report.ingested += 1
            report.date_precision[prepared.date_precision] = (
                report.date_precision.get(prepared.date_precision, 0) + 1
            )
            if prepared.unsplit:
                report.unsplit_ids.append(prepared.law_id)
        except Exception as exc:
            report.enact_errors.append({"law_id": prepared.law_id, "reason": str(exc)})
        if idx == 1 or idx % 100 == 0 or idx == total:
            print(f"enacted {report.ingested}/{total} (errors {len(report.enact_errors)})", flush=True)


def write_amendment_links(
    laws: list[PreparedLaw],
    *,
    uow_factory: Callable[[], Any],
    report: IngestReport,
) -> None:
    known = {law.law_id for law in laws}
    with uow_factory() as uow:
        existing_ids = {
            law.id.value for law in uow.laws.list_laws(include_drafts=True, limit=100_000)
        }
        known |= existing_ids
        names = LawNames({law.law_id: law.title_ar for law in laws})
        scans: list[tuple[PreparedLaw, Any]] = []
        for prepared in laws:
            scan = extract_relation_candidates(
                source_law_id=prepared.law_id,
                title_ar=prepared.title_ar,
                body=prepared.body,
                known_ids=known,
                names=names,
            )
            scans.append((prepared, scan))
            for unresolved in scan.unresolved:
                report.relations_queued.append(
                    {
                        "source_law_id": prepared.law_id,
                        "evidence": unresolved.evidence,
                        "reason": unresolved.reason,
                    }
                )

        def _write_pass(*, references: bool) -> None:
            for prepared, scan in scans:
                merged: dict[tuple[str, str], set[str]] = {}
                for cand in scan.candidates:
                    is_ref = cand.relation_type == RelationType.REFERS_TO
                    if is_ref != references:
                        continue
                    assert cand.target_law_id
                    key = (cand.relation_type.value, cand.target_law_id)
                    merged.setdefault(key, set()).update(cand.target_articles)
                for (rel_value, target_id), articles in merged.items():
                    relation = LawRelation(
                        source_law_id=prepared.law_id,
                        target_law_id=target_id,
                        relation_type=RelationType(rel_value),
                        effective_date=prepared.effective_from,
                        target_articles=tuple(sorted(articles, key=lambda a: (len(a), a))),
                        note=UNCONFIRMED_LINK_NOTE,
                    )
                    try:
                        uow.relations.add_relation(relation)
                        report.relations_written += 1
                    except (GraphCycleError, Exception) as exc:
                        report.relations_queued.append(
                            {
                                "source_law_id": prepared.law_id,
                                "target_law_id": target_id,
                                "reason": str(exc),
                            }
                        )

        _write_pass(references=False)
        _write_pass(references=True)
        uow.commit()


def verify_canonical_db(db_path: Path) -> dict[str, Any]:
    """Post-rebuild checks from the re-import plan."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT id, keywords_json FROM laws").fetchall()
        ids = {row["id"] for row in rows}
        demo_overlap = sorted(
            row["id"]
            for row in rows
            if row["id"] in DEMO_LAW_IDS and "source:" not in (row["keywords_json"] or "")
        )
        truncated = conn.execute(
            "SELECT COUNT(*) AS n FROM law_article_versions WHERE length(text_ar) = 20000"
        ).fetchone()["n"]
        decree = conn.execute(
            "SELECT id, title_ar, entry_into_force_date FROM laws WHERE id = ?",
            ("LEG-DECREE-107-2011",),
        ).fetchone()
        decree_articles = conn.execute(
            "SELECT COUNT(*) AS n FROM law_articles WHERE law_id = ?",
            ("LEG-DECREE-107-2011",),
        ).fetchone()["n"]
        decree_art1 = conn.execute(
            "SELECT text_ar FROM law_article_versions WHERE law_id = ? AND article_number = ?",
            ("LEG-DECREE-107-2011", "1"),
        ).fetchone()
        decree_text_len = conn.execute(
            "SELECT COALESCE(SUM(length(text_ar)), 0) AS n FROM law_article_versions WHERE law_id = ?",
            ("LEG-DECREE-107-2011",),
        ).fetchone()["n"]
        alias = conn.execute(
            "SELECT law_id FROM law_aliases WHERE normalized_alias = ?",
            ("قانون الإدارة المحلية",),
        ).fetchone()
        law11 = conn.execute(
            """
            SELECT source_law_id, target_law_id, relation_type, target_articles, note
            FROM law_relations
            WHERE source_law_id = ? AND target_law_id = ?
            """,
            ("LAW-11-2015", "LEG-DECREE-107-2011"),
        ).fetchone()
        decree_article_ids = {
            row["article_number"]
            for row in conn.execute(
                "SELECT article_number FROM law_articles WHERE law_id = ?",
                ("LEG-DECREE-107-2011",),
            )
        }
        missing_decree_articles = [
            number for number in ("62", "89", "90", "133") if number not in decree_article_ids
        ]
        non_active = conn.execute(
            "SELECT COUNT(*) AS n FROM laws WHERE status <> 'active'"
        ).fetchone()["n"]
        confirmed_or_unmarked = conn.execute(
            """
            SELECT COUNT(*) AS n FROM law_relations
            WHERE note IS NULL OR instr(note, 'unconfirmed') = 0
            """
        ).fetchone()["n"]
        unsplit_as_article_1 = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM laws
            WHERE instr(keywords_json, '"unsplit"') > 0
              AND EXISTS (
                  SELECT 1 FROM law_articles
                  WHERE law_articles.law_id = laws.id AND article_number = '1'
              )
            """
        ).fetchone()["n"]
        unsplit_marked = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM laws
            WHERE instr(keywords_json, '"unsplit"') > 0
              AND EXISTS (
                  SELECT 1 FROM law_articles
                  WHERE law_articles.law_id = laws.id AND article_number = 'unsplit'
              )
            """
        ).fetchone()["n"]
        missing_sha = conn.execute(
            """
            SELECT COUNT(*) AS n FROM laws
            WHERE instr(keywords_json, 'source_sha256:') = 0
            """
        ).fetchone()["n"]
        leftover_patterns = {
            "خالل": re.compile(r"خالل"),
            "إال": re.compile(r"(?<![ء-ي])إال(?![ء-ي])"),
            "املادة": re.compile(r"املادة"),
            "ثالثة_as_three": re.compile(r"(?<![ء-ي])ثالثة(?![ء-ي])"),
        }
        leftover_swaps = {pattern: 0 for pattern in leftover_patterns}
        for (text,) in conn.execute("SELECT text_ar FROM law_article_versions"):
            blob = text or ""
            for pattern, compiled in leftover_patterns.items():
                leftover_swaps[pattern] += len(compiled.findall(blob))
        decree_keywords = ""
        if decree is not None:
            kw_row = conn.execute(
                "SELECT keywords_json FROM laws WHERE id = ?",
                ("LEG-DECREE-107-2011",),
            ).fetchone()
            decree_keywords = kw_row["keywords_json"] if kw_row else ""
        decree_art61 = conn.execute(
            "SELECT text_ar FROM law_article_versions WHERE law_id = ? AND article_number = ?",
            ("LEG-DECREE-107-2011", "61"),
        ).fetchone()
        decree_art89 = conn.execute(
            """
            SELECT text_ar, amendment_note FROM law_article_versions
            WHERE law_id = ? AND article_number = ?
            """,
            ("LEG-DECREE-107-2011", "89"),
        ).fetchone()
        decree_art90 = conn.execute(
            """
            SELECT amendment_note FROM law_article_versions
            WHERE law_id = ? AND article_number = ?
            """,
            ("LEG-DECREE-107-2011", "90"),
        ).fetchone()
        missing_body_count = conn.execute(
            "SELECT COUNT(*) AS n FROM laws WHERE instr(keywords_json, 'missing_body') > 0"
        ).fetchone()["n"]
        scan_url_count = conn.execute(
            "SELECT COUNT(*) AS n FROM laws WHERE instr(keywords_json, 'scan_url:') > 0"
        ).fetchone()["n"]
        not_in_force_count = conn.execute(
            """
            SELECT COUNT(*) AS n FROM laws
            WHERE instr(keywords_json, 'source_status:not_in_force') > 0
            """
        ).fetchone()["n"]
        start_date_count = conn.execute(
            "SELECT COUNT(*) AS n FROM laws WHERE instr(keywords_json, 'start_date:in_force') > 0"
        ).fetchone()["n"]
        law31 = conn.execute(
            """
            SELECT article_number FROM law_articles WHERE law_id = ?
            ORDER BY CAST(article_number AS INTEGER)
            """,
            ("LAW-31-2006",),
        ).fetchall()
        civil_proc = conn.execute(
            """
            SELECT source_law_id, target_law_id, relation_type, note
            FROM law_relations
            WHERE source_law_id = ? AND target_law_id = ?
            """,
            ("LAW-1-2016", "LEG-DECREE-84-1953"),
        ).fetchone()
        decree_50_articles = conn.execute(
            "SELECT COUNT(*) AS n FROM law_articles WHERE law_id = ?",
            ("LEG-DECREE-50-1964",),
        ).fetchone()["n"]
        law_25 = conn.execute(
            "SELECT entry_into_force_date, keywords_json FROM laws WHERE id = ?",
            ("LAW-25-2003",),
        ).fetchone()
        law_1_2016 = conn.execute(
            "SELECT entry_into_force_date, keywords_json FROM laws WHERE id = ?",
            ("LAW-1-2016",),
        ).fetchone()
        pres_127 = conn.execute(
            """
            SELECT relation_type FROM law_relations
            WHERE source_law_id = ? AND target_law_id = ?
            """,
            ("PRES-DEC-127-2020", "LEG-DECREE-107-2011"),
        ).fetchone()
        law_12_tax = conn.execute(
            """
            SELECT relation_type FROM law_relations
            WHERE source_law_id = ? AND target_law_id = ?
            """,
            ("LAW-12-2015", "LAW-60-2004"),
        ).fetchone()
        law_20_keep = conn.execute(
            """
            SELECT relation_type FROM law_relations
            WHERE source_law_id = ? AND target_law_id = ?
            """,
            ("LAW-20-1974", "LAW-18-1971"),
        ).fetchone()
        newer_target_changes = conn.execute(
            """
            SELECT COUNT(*) AS n FROM law_relations r
            JOIN laws s ON s.id = r.source_law_id
            JOIN laws t ON t.id = r.target_law_id
            WHERE r.relation_type IN ('amends', 'repeals', 'supersedes')
              AND t.year > s.year
            """
        ).fetchone()["n"]
        decree_158 = conn.execute(
            "SELECT keywords_json FROM laws WHERE id = ?",
            ("LEG-DECREE-158-1969",),
        ).fetchone()
        law_1_2006_end = conn.execute(
            "SELECT end_of_application_date, keywords_json FROM laws WHERE id = ?",
            ("LAW-1-2006",),
        ).fetchone()
        decree_84_art11 = conn.execute(
            """
            SELECT text_ar FROM law_article_versions
            WHERE law_id = ? AND article_number = ?
            """,
            ("LEG-DECREE-84-1953", "11"),
        ).fetchone()
        chrome_left = conn.execute(
            """
            SELECT COUNT(*) AS n FROM law_article_versions
            WHERE instr(text_ar, 'لايوجد حدث مرتبط باليوم') > 0
            """
        ).fetchone()["n"]
        instructions_12102 = conn.execute(
            """
            SELECT COALESCE(SUM(length(text_ar)), 0) AS n
            FROM law_article_versions WHERE law_id = ?
            """,
            ("REG-12102-2011",),
        ).fetchone()["n"]
        instructions_1111 = conn.execute(
            "SELECT COUNT(*) AS n FROM law_articles WHERE law_id = ?",
            ("REG-1111-2009",),
        ).fetchone()["n"]
        decree_120_signature = conn.execute(
            """
            SELECT COUNT(*) AS n FROM law_article_versions
            WHERE law_id = ? AND instr(text_ar, 'نعمان أزهري') > 0
            """,
            ("LEG-DECREE-120-1961",),
        ).fetchone()["n"]
        checks = {
            "law_count": len(ids),
            "demo_ids_present": demo_overlap,
            "truncated_20000": int(truncated),
            "decree_107_present": decree is not None,
            "decree_107_date": decree["entry_into_force_date"] if decree else None,
            "decree_107_articles": int(decree_articles),
            "decree_107_has_article_1": decree_art1 is not None,
            "decree_107_text_len": int(decree_text_len),
            "decree_107_alias": alias["law_id"] if alias else None,
            "decree_107_missing_articles": missing_decree_articles,
            "decree_107_start_marker": "start_date:in_force" in decree_keywords,
            "decree_107_article_61": (decree_art61["text_ar"] if decree_art61 else ""),
            "decree_107_article_89_note": (decree_art89["amendment_note"] if decree_art89 else None),
            "decree_107_article_90_note": (decree_art90["amendment_note"] if decree_art90 else None),
            "law_11_2015_link": dict(law11) if law11 else None,
            "non_active_laws": int(non_active),
            "relations_not_unconfirmed": int(confirmed_or_unmarked),
            "unsplit_stored_as_article_1": int(unsplit_as_article_1),
            "unsplit_marked": int(unsplit_marked),
            "missing_source_sha256": int(missing_sha),
            "leftover_letter_swaps": leftover_swaps,
            "missing_body_count": int(missing_body_count),
            "scan_url_count": int(scan_url_count),
            "source_not_in_force_count": int(not_in_force_count),
            "start_date_in_force_count": int(start_date_count),
            "law_31_2006_articles": [row["article_number"] for row in law31],
            "law_1_2016_repeal": dict(civil_proc) if civil_proc else None,
            "decree_50_1964_articles": int(decree_50_articles),
            "law_25_2003_date": law_25["entry_into_force_date"] if law_25 else None,
            "law_1_2016_date": law_1_2016["entry_into_force_date"] if law_1_2016 else None,
            "pres_127_link": pres_127["relation_type"] if pres_127 else None,
            "law_12_2015_tax_link": law_12_tax["relation_type"] if law_12_tax else None,
            "law_20_1974_link": law_20_keep["relation_type"] if law_20_keep else None,
            "newer_target_change_links": int(newer_target_changes),
            "decree_158_missing_body": bool(
                decree_158 and "missing_body" in (decree_158["keywords_json"] or "")
            ),
            "law_1_2006_end": law_1_2006_end["end_of_application_date"] if law_1_2006_end else None,
            "decree_84_article_11": (decree_84_art11["text_ar"] if decree_84_art11 else "")[:180],
            "calendar_chrome_articles": int(chrome_left),
            "reg_12102_2011_chars": int(instructions_12102),
            "reg_1111_2009_articles": int(instructions_1111),
            "decree_120_signature_kept": int(decree_120_signature) > 0,
        }
        art61 = checks["decree_107_article_61"]
        note89 = checks["decree_107_article_89_note"] or ""
        note90 = checks["decree_107_article_90_note"] or ""
        checks["ok"] = (
            not demo_overlap
            and int(truncated) == 0
            and len(ids) >= 1990
            and decree is not None
            and decree["entry_into_force_date"] == "2011-10-01"
            and "start_date:in_force" in decree_keywords
            and int(decree_articles) > 1
            and decree_art1 is not None
            and int(decree_text_len) > 20000
            and alias is not None
            and law11 is not None
            and "unconfirmed" in ((law11["note"] or "") if law11 else "")
            and not missing_decree_articles
            and "الواردة في" in art61
            and len(art61) > 80
            and "houmsilaw.com" in note89
            and "houmsilaw.com" in note90
            and int(non_active) == 0
            and int(confirmed_or_unmarked) == 0
            and int(unsplit_as_article_1) == 0
            and int(unsplit_marked) > 0
            and int(missing_sha) == 0
            and leftover_swaps["خالل"] < 200
            and leftover_swaps["إال"] < 80
            and leftover_swaps["املادة"] < 40
            and int(missing_body_count) >= 400
            and int(scan_url_count) >= 350
            and int(not_in_force_count) >= 80
            and int(start_date_count) >= 1
            and checks["law_31_2006_articles"] in (["unsplit"], _LAW_31_2006_ARTICLES)
            and civil_proc is not None
            and "unconfirmed" in ((civil_proc["note"] or "") if civil_proc else "")
            and int(decree_50_articles) >= 80
            and law_25 is not None
            and law_25["entry_into_force_date"] == "2004-01-01"
            and "start_date:in_force" in (law_25["keywords_json"] or "")
            and law_1_2016 is not None
            and law_1_2016["entry_into_force_date"] == "2016-02-01"
            and "start_date:in_force" in (law_1_2016["keywords_json"] or "")
            and pres_127 is not None
            and pres_127["relation_type"] == "refers_to"
            and law_12_tax is not None
            and law_12_tax["relation_type"] == "refers_to"
            and (law_20_keep is None or law_20_keep["relation_type"] == "refers_to")
            and int(newer_target_changes) == 0
            and decree_158 is not None
            and "missing_body" in (decree_158["keywords_json"] or "")
            and law_1_2006_end is not None
            and law_1_2006_end["end_of_application_date"] == "2007-01-03"
            and decree_84_art11 is not None
            and "التضمينات" in (decree_84_art11["text_ar"] or "")
            and int(chrome_left) == 0
            and int(instructions_12102) > 10000
            and int(instructions_1111) >= 30
            and int(decree_120_signature) > 0
        )
        checks["decree_107_article_61"] = art61[:180]
        return checks
    finally:
        conn.close()


def _replacement_blockers(report: IngestReport, *, accept_losses: bool) -> list[str]:
    """Reasons to keep the current database although the new one passed its checks."""
    blockers: list[str] = []
    if report.prepare_errors:
        blockers.append(f"{len(report.prepare_errors)} source files could not be read")
    if report.enact_errors:
        blockers.append(f"{len(report.enact_errors)} laws could not be saved")
    lost = severe_losses(report.content_review.get("smaller_than_before", []))
    if lost and not accept_losses:
        blockers.append(f"laws that are gone or lost most of their text: {', '.join(lost)}")
    return blockers


def _write_report(report: IngestReport, report_path: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def _refuse_postgres_with_a_log(uow_factory: Callable[[], Any]) -> None:
    with uow_factory() as uow:
        tip_seq, _ = uow.ledger.get_tip()
    if tip_seq:
        raise RuntimeError(
            f"The Postgres database already holds {tip_seq} events. The import can only fill an empty one."
        )


class _ChangeWatch:
    """Notices any change that is made to the accepted database while the import runs."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn = (
            sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) if db_path.exists() else None
        )
        self._version = self._data_version()

    def _data_version(self) -> Optional[int]:
        """SQLite changes this number when another connection commits."""
        return self._conn.execute("PRAGMA data_version").fetchone()[0] if self._conn else None

    def has_seen_a_change(self) -> bool:
        if self._conn is None:
            return self._db_path.exists()
        return self._data_version() != self._version

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()


def _build_next_version(
    prepared: list[PreparedLaw], *, base_db: Path, next_db: Path, limit: int, report: IngestReport
) -> HistoryUpdate:
    """Write `next_db`. If `base_db` exists, the new version keeps its event log and adds to it."""
    rebuilt_db = base_db.with_suffix(".reread.sqlite")
    rebuilt_db.unlink(missing_ok=True)
    init_sqlite_database(rebuilt_db).close()
    uow_factory = _uow_factory_for(rebuilt_db, "")
    enact_prepared_laws(prepared, uow_factory=uow_factory, report=report)
    write_amendment_links(prepared, uow_factory=uow_factory, report=report)
    first = HistoryUpdate(base_tip_seq=0, tip_seq=report.ingested, added=tuple(p.law_id for p in prepared))
    if limit > 0:
        report.verification = {"ok": True, "limited": True, "law_count": report.ingested}
        rebuilt_db.replace(next_db)
        return first

    report.verification = verify_canonical_db(rebuilt_db)
    if base_db.exists():
        update = continue_history(
            base_db=base_db,
            rebuilt_db=rebuilt_db,
            target_db=next_db,
            actor_id=IMPORT_ACTOR_ID,
            occurred_at=_utc_now(),
        )
        rebuilt_db.unlink()
    else:
        rebuilt_db.replace(next_db)
        update = first
    report.history = asdict(update)
    report.content_review = review_corpus(next_db, base_db)
    return update


def _replace_database(current: Path, new: Path, watch: _ChangeWatch) -> None:
    current.parent.mkdir(parents=True, exist_ok=True)
    if watch.has_seen_a_change():
        raise RuntimeError(f"{current} was changed during the import, so it was not replaced. Run it again")
    if current.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.copy2(current, current.with_name(f"{current.stem}.pre_reimport.{stamp}.bak"))
    new.replace(current)


def rebuild_canonical_corpus(
    *,
    sqlite_db: Path,
    laws_dir: Path,
    marsoum_dir: Path,
    report_path: Path,
    html_dir: Optional[Path] = None,
    postgres_url: str = "",
    limit: int = 0,
    replace_canonical: bool = True,
    accept_losses: bool = False,
) -> IngestReport:
    report = IngestReport(started_at=_utc_now().isoformat(), sqlite_db=str(sqlite_db))
    require_pdftotext()
    require_pypdf()
    if limit > 0 and replace_canonical and not postgres_url and sqlite_db.exists():
        raise ValueError("An import with a limit cannot replace a database, because it reads only some laws")
    if postgres_url:
        _refuse_postgres_with_a_log(_uow_factory_for(None, postgres_url))

    prepared = prepare_corpus(
        laws_dir=laws_dir,
        marsoum_dir=marsoum_dir,
        html_dir=html_dir,
        limit=limit,
        report=report,
    )

    if postgres_url:
        uow_factory = _uow_factory_for(None, postgres_url)
        enact_prepared_laws(prepared, uow_factory=uow_factory, report=report)
        write_amendment_links(prepared, uow_factory=uow_factory, report=report)
        report.finished_at = _utc_now().isoformat()
        _write_report(report, report_path)
        return report

    watch = _ChangeWatch(sqlite_db)
    try:
        return _import_into_sqlite(
            prepared, sqlite_db, watch, report, report_path,
            limit=limit, replace_canonical=replace_canonical, accept_losses=accept_losses,
        )
    finally:
        watch.close()


def _import_into_sqlite(
    prepared: list[PreparedLaw],
    sqlite_db: Path,
    watch: _ChangeWatch,
    report: IngestReport,
    report_path: Path,
    *,
    limit: int,
    replace_canonical: bool,
    accept_losses: bool,
) -> IngestReport:
    next_db = sqlite_db.with_suffix(".rebuild.sqlite")
    update = _build_next_version(prepared, base_db=sqlite_db, next_db=next_db, limit=limit, report=report)
    report.finished_at = _utc_now().isoformat()
    _write_report(report, report_path)
    if not replace_canonical:
        return report

    if limit <= 0 and not report.verification.get("ok"):
        raise RuntimeError(
            f"Rebuild verification failed; canonical DB left unchanged. See {report_path}"
        )
    blockers = _replacement_blockers(report, accept_losses=accept_losses)
    if limit <= 0 and blockers:
        raise RuntimeError(
            f"Canonical DB left unchanged: {'; '.join(blockers)}. See {report_path}"
        )
    if not update.has_changes:
        next_db.unlink()  # The import read what the database already holds
        return report
    _replace_database(sqlite_db, next_db, watch)
    return report

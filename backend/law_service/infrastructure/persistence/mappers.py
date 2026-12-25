"""Domain ↔ Relational (Postgres & SQLite) mapping and alias normalization helpers."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence

from law_service.domain import (
    ArticleStatus,
    ArticleVersion,
    ClearanceLevel,
    ContentHash,
    EffectiveRange,
    InstrumentType,
    Law,
    LawRelation,
    LawStatus,
    LifecycleEvent,
    LifecycleEventType,
    RelationType,
    SuspensionWindow,
)

# Normalize Eastern Arabic (٠-٩) and Extended Arabic/Persian (۰-۹) digits to ASCII 0-9
_DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)
_LAW_NUM_YEAR_RE = re.compile(r"(\d+)\s*(?:[/\\-]|لعام|\s+of\s+)\s*(\d{4})", re.I)

_LEGACY_LAW_STATUS_MAP: dict[str, LawStatus] = {
    "draft": LawStatus.DRAFT,
    "scheduled": LawStatus.SCHEDULED,
    "active": LawStatus.ACTIVE,
    "in_force": LawStatus.ACTIVE,
    "modified": LawStatus.MODIFIED,
    "amended": LawStatus.MODIFIED,
    "suspended": LawStatus.SUSPENDED,
    "cancelled": LawStatus.CANCELLED,
    "repealed": LawStatus.CANCELLED,
    "replaced": LawStatus.REPLACED,
    "superseded": LawStatus.REPLACED,
    "unknown": LawStatus.ACTIVE,
}

_LEGACY_INSTRUMENT_MAP: dict[str, InstrumentType] = {
    "constitution": InstrumentType.CONSTITUTION,
    "parliamentary_law": InstrumentType.PARLIAMENTARY_LAW,
    "law": InstrumentType.PARLIAMENTARY_LAW,
    "legislative": InstrumentType.PARLIAMENTARY_LAW,
    "legislative_decree": InstrumentType.LEGISLATIVE_DECREE,
    "presidential_decree": InstrumentType.PRESIDENTIAL_DECREE,
    "presidential": InstrumentType.PRESIDENTIAL_DECREE,
    "decree": InstrumentType.PRESIDENTIAL_DECREE,
    "cabinet_resolution": InstrumentType.CABINET_RESOLUTION,
    "national_regulation": InstrumentType.NATIONAL_REGULATION,
    "regulation": InstrumentType.NATIONAL_REGULATION,
}

_DECREE_NAMES = ("Decree {num}/{yr}", "مرسوم {num}/{yr}", "مرسوم رقم {num} لعام {yr}")

# Names each kind of instrument answers to. A kind must not register another kind's names.
_NUMBERED_NAMES: dict[InstrumentType, tuple[str, ...]] = {
    InstrumentType.PARLIAMENTARY_LAW: (
        "Law {num}/{yr}",
        "Law {num} of {yr}",
        "قانون {num}/{yr}",
        "قانون {num} لعام {yr}",
        "قانون رقم {num} لعام {yr}",
        "القانون رقم {num} لعام {yr}",
    ),
    InstrumentType.LEGISLATIVE_DECREE: (
        *_DECREE_NAMES,
        "Legislative Decree {num}/{yr}",
        "مرسوم تشريعي {num}/{yr}",
        "المرسوم التشريعي رقم {num} لعام {yr}",
    ),
    InstrumentType.PRESIDENTIAL_DECREE: (
        *_DECREE_NAMES,
        "Presidential Decree {num}/{yr}",
        "مرسوم رئاسي {num}/{yr}",
        "المرسوم الرئاسي رقم {num} لعام {yr}",
    ),
    InstrumentType.CABINET_RESOLUTION: (
        "Cabinet Resolution {num}/{yr}",
        "قرار مجلس الوزراء رقم {num} لعام {yr}",
    ),
    InstrumentType.NATIONAL_REGULATION: (
        "Decision {num}/{yr}",
        "قرار رقم {num} لعام {yr}",
        "القرار رقم {num} لعام {yr}",
    ),
}


def normalize_alias_key(text: str) -> str:
    """Normalize Arabic/English legal aliases and numbers for O(1) DB index lookup."""
    if not text:
        return ""
    ascii_digits = text.translate(_DIGIT_TRANSLATION).strip().lower()
    ascii_digits = re.sub(r"[#№]", " ", ascii_digits)
    ascii_digits = re.sub(r"\s*/\s*", "/", ascii_digits)
    return re.sub(r"\s+", " ", ascii_digits).strip()


def build_aliases_for_law(law: Law) -> dict[str, str]:
    """Generate deterministic `{normalized_alias: raw_alias}` lookup entries for `law`."""
    candidates: list[str] = [
        law.id.value,
        law.law_number,
        law.title_ar,
    ]
    if law.title_en:
        candidates.append(law.title_en)
    candidates.extend(law.aliases)

    # Extract (number, year) pairs from law_number or canonical_id
    for probe in (law.law_number, law.id.value):
        m = _LAW_NUM_YEAR_RE.search(probe.translate(_DIGIT_TRANSLATION))
        if m:
            num, yr = m.group(1), m.group(2)
            candidates.append(f"{num}/{yr}")
            candidates.extend(
                name.format(num=num, yr=yr)
                for name in _NUMBERED_NAMES.get(law.instrument_type, ())
            )
            break

    out: dict[str, str] = {}
    for raw in candidates:
        norm = normalize_alias_key(raw)
        if norm and norm not in out:
            out[norm] = raw.strip()
    return out


def parse_iso_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    return date.fromisoformat(s[:10])


def parse_iso_datetime(val: Any) -> datetime:
    if isinstance(val, datetime):
        # Postgres returns the session's time zone, but event hashes are computed on the UTC form
        return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _parse_str_list(val: Any) -> tuple[str, ...]:
    if val is None:
        return ()
    if isinstance(val, (list, tuple)):
        return tuple(str(x) for x in val if x is not None and str(x).strip())
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped:
            return ()
        if stripped.startswith("["):
            loaded = json.loads(stripped)
            return tuple(str(x) for x in loaded if x is not None and str(x).strip())
        return (stripped,)
    return ()


def map_law_status(raw: Any) -> LawStatus:
    key = str(raw or "active").strip().lower()
    return _LEGACY_LAW_STATUS_MAP.get(key, LawStatus.ACTIVE)


def map_instrument_type(raw: Any, fallback_issuer_type: Any = None) -> InstrumentType:
    for probe in (raw, fallback_issuer_type):
        if probe:
            key = str(probe).strip().lower()
            if key in _LEGACY_INSTRUMENT_MAP:
                return _LEGACY_INSTRUMENT_MAP[key]
    return InstrumentType.PARLIAMENTARY_LAW


def row_to_article_version(row: Mapping[str, Any]) -> ArticleVersion:
    eff_from = parse_iso_date(row["effective_from"])
    if eff_from is None:
        raise ValueError("ArticleVersion row missing effective_from")
    eff_to = parse_iso_date(row.get("effective_to"))
    raw_hash = row.get("content_hash")
    return ArticleVersion(
        law_id=str(row["law_id"]),
        article_number=str(row["article_number"]),
        version=int(row["version"]),
        title_ar=row.get("title_ar"),
        title_en=row.get("title_en"),
        text_ar=str(row["text_ar"]),
        text_en=row.get("text_en"),
        status=ArticleStatus(str(row["status"]).strip().lower()),
        effective_range=EffectiveRange(effective_from=eff_from, effective_to=eff_to),
        enacted_by_law_id=str(row["enacted_by_law_id"]),
        superseded_by_law_id=row.get("superseded_by_law_id"),
        amendment_note=row.get("amendment_note"),
        content_hash=ContentHash(str(raw_hash).strip()) if raw_hash else None,
    )


def row_to_suspension(row: Mapping[str, Any]) -> SuspensionWindow:
    eff_from = parse_iso_date(row["effective_from"])
    if eff_from is None:
        raise ValueError("SuspensionWindow row missing effective_from")
    eff_to = parse_iso_date(row.get("effective_to"))
    return SuspensionWindow(
        effective_range=EffectiveRange(effective_from=eff_from, effective_to=eff_to),
        acting_law_id=str(row["acting_law_id"]),
        reason=str(row.get("reason") or ""),
    )


def rows_to_law(
    law_row: Mapping[str, Any],
    article_rows: Iterable[Mapping[str, Any]] = (),
    suspension_rows: Iterable[Mapping[str, Any]] = (),
    explicit_aliases: Sequence[str] = (),
) -> Law:
    year = int(law_row["year"])
    eff_from = parse_iso_date(law_row.get("entry_into_force_date")) or date(year, 1, 1)
    eff_to = parse_iso_date(law_row.get("end_of_application_date"))
    instrument = map_instrument_type(
        law_row.get("instrument_type"),
        law_row.get("issuer_type"),
    )
    domains = (
        _parse_str_list(law_row.get("domains_json"))
        or _parse_str_list(law_row.get("scope"))
        or _parse_str_list(law_row.get("domain"))
        or ("general",)
    )
    entities = _parse_str_list(law_row.get("implementing_entities"))
    keywords = _parse_str_list(law_row.get("keywords_json") or law_row.get("keywords"))
    aliases = tuple(explicit_aliases) or _parse_str_list(law_row.get("aliases_json"))
    issuing_auth = (
        str(law_row.get("issuing_authority") or law_row.get("issuer") or "").strip()
        or "People's Assembly"
    )
    clearance_raw = int(law_row.get("clearance_level") or int(ClearanceLevel.PUBLIC))

    return Law.rehydrate(
        law_id=str(law_row["id"]),
        law_number=str(law_row["law_number"]),
        title_ar=str(law_row["title_ar"]),
        title_en=law_row.get("title_en"),
        year=year,
        instrument_type=instrument,
        issuing_authority=issuing_auth,
        status=map_law_status(law_row.get("status")),
        effective_range=EffectiveRange(effective_from=eff_from, effective_to=eff_to),
        domains=domains,
        implementing_entities=entities,
        clearance_level=ClearanceLevel(clearance_raw),
        summary_ar=law_row.get("summary_ar"),
        summary_en=law_row.get("summary_en"),
        keywords=keywords,
        aliases=aliases,
        superseded_by_law_id=law_row.get("superseded_by_law_id"),
        suspensions=[row_to_suspension(r) for r in suspension_rows],
        articles=[row_to_article_version(r) for r in article_rows],
        version=int(law_row.get("aggregate_version") or 1),
    )


def row_to_relation(row: Mapping[str, Any]) -> LawRelation:
    eff_date = parse_iso_date(row["effective_date"])
    if eff_date is None:
        raise ValueError("LawRelation row missing effective_date")
    return LawRelation(
        source_law_id=str(row["source_law_id"]),
        target_law_id=str(row["target_law_id"]),
        relation_type=RelationType(str(row["relation_type"]).strip().lower()),
        effective_date=eff_date,
        target_articles=_parse_str_list(row.get("target_articles")),
        note=str(row.get("note") or ""),
    )


def row_to_lifecycle_event(row: Mapping[str, Any]) -> LifecycleEvent:
    eff_date = parse_iso_date(row["effective_date"])
    if eff_date is None:
        raise ValueError("LifecycleEvent row missing effective_date")
    raw_meta = row.get("metadata") if "metadata" in row else row.get("metadata_json")
    if isinstance(raw_meta, Mapping):
        meta = dict(raw_meta)
    elif isinstance(raw_meta, str) and raw_meta.strip():
        meta = json.loads(raw_meta)
    else:
        meta = {}

    return LifecycleEvent(
        seq=int(row["seq"]),
        event_id=str(row["event_id"]),
        law_id=str(row["law_id"]),
        event_type=LifecycleEventType(str(row["event_type"]).strip().lower()),
        occurred_at=parse_iso_datetime(row["occurred_at"]),
        effective_date=eff_date,
        actor_id=str(row["actor_id"]).strip(),
        from_status=row.get("from_status"),
        to_status=str(row["to_status"]).strip(),
        acting_law_id=row.get("acting_law_id"),
        article_number=row.get("article_number"),
        article_version=int(row["article_version"]) if row.get("article_version") is not None else None,
        implementing_entities=_parse_str_list(row.get("implementing_entities")),
        reason=str(row.get("reason") or ""),
        metadata=meta,
        prev_hash=str(row["prev_hash"]).strip(),
        event_hash=str(row["event_hash"]).strip(),
    )

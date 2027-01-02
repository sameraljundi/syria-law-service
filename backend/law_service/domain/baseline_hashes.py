"""Baseline article content hashes for the 1,999 published laws (`seq=1..1999`).

Events #1..#1999 in the published corpus were written before `article_hashes` metadata
was recorded on `LAW_CREATED` events. Because existing installations and offline
mirrors depend on those exact `event_hash` values, this module binds each baseline
`event_hash` to its original per-article SHA-256 digests without modifying the ledger.
"""
from __future__ import annotations

import lzma
import struct
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

from law_service.domain.value_objects import normalize_article_number

_MAGIC = b"SLBH\x01"
_DATA_PATH = Path(__file__).with_name("published_baseline_hashes.bin.xz")


@lru_cache(maxsize=1)
def _load_baseline_index() -> Mapping[str, Mapping[tuple[str, int], str]]:
    if not _DATA_PATH.is_file():
        return {}
    raw = memoryview(lzma.decompress(_DATA_PATH.read_bytes()))
    if len(raw) < 7 or bytes(raw[:5]) != _MAGIC:
        raise ValueError(f"Invalid baseline hash file header: {_DATA_PATH}")
    (law_count,) = struct.unpack_from(">H", raw, 5)
    pos = 7
    index: dict[str, dict[tuple[str, int], str]] = {}
    for _ in range(law_count):
        event_hash = bytes(raw[pos : pos + 32]).hex()
        (art_count,) = struct.unpack_from(">H", raw, pos + 32)
        pos += 34
        articles: dict[tuple[str, int], str] = {}
        for _ in range(art_count):
            art_len, version = struct.unpack_from(">BH", raw, pos)
            pos += 3
            art_num = normalize_article_number(bytes(raw[pos : pos + art_len]).decode("utf-8"))
            pos += art_len
            content_hash = bytes(raw[pos : pos + 32]).hex()
            pos += 32
            articles[(art_num, int(version))] = content_hash
        index[event_hash] = articles
    return index


def baseline_article_hashes(event_hash: str) -> Optional[Mapping[tuple[str, int], str]]:
    """Return the committed baseline `{(article_number, version): content_hash}` for `event_hash`."""
    if not event_hash:
        return None
    return _load_baseline_index().get(event_hash.strip().lower())

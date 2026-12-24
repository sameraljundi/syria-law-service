"""Published corpus: unpack the committed law database and prebuild its vector index at image build time."""
from __future__ import annotations

import hashlib
import json
import lzma
import shutil
from pathlib import Path
from typing import Optional

from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database
from law_service.infrastructure.retrieval import (
    DeterministicHashEmbedder,
    NumpyVectorSearchAdapter,
)

DATABASE_FILENAME = "national_law_service.sqlite"
VECTORS_FILENAME = "national_law_service.vectors.npz"


def _tip_path(vectors_path: Path) -> Path:
    return vectors_path.with_suffix(".tip.json")


def _file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def prepare_published_corpus(published_dir: str | Path, output_dir: str | Path) -> int:
    """Unpack and verify the published database, then write its vector index. Returns the law count."""
    source = Path(published_dir)
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    db_path = target / DATABASE_FILENAME
    vectors_path = target / VECTORS_FILENAME

    expected = (source / f"{DATABASE_FILENAME}.sha256").read_text(encoding="utf-8").split()[0].lower()
    with lzma.open(source / f"{DATABASE_FILENAME}.xz") as packed, db_path.open("wb") as unpacked:
        shutil.copyfileobj(packed, unpacked)
    actual = _file_sha256(db_path)
    if actual != expected:
        db_path.unlink()
        raise ValueError(f"Published database SHA-256 mismatch: expected {expected}, got {actual}")

    init_sqlite_database(db_path).close()
    embedder = DeterministicHashEmbedder(dimension=128)
    vectors = NumpyVectorSearchAdapter(dimension=embedder.dimension)
    with SqliteUnitOfWork(db_path, read_only=True) as uow:
        tip_seq, tip_hash = uow.ledger.get_tip()
        laws = uow.laws.list_laws(include_drafts=False, limit=100_000)
        for law in laws:
            vectors.index_law(law, embedder)
    vectors.save_npz(vectors_path)
    _tip_path(vectors_path).write_text(
        json.dumps({"ledger_tip_seq": tip_seq, "ledger_tip_hash": tip_hash}), encoding="utf-8"
    )
    return len(laws)


def load_published_vectors(
    vectors_path: Optional[str | Path], *, ledger_tip: tuple[int, str]
) -> Optional[NumpyVectorSearchAdapter]:
    """Load the prebuilt index, or return None if it is absent or belongs to another ledger state."""
    if not vectors_path:
        return None
    path = Path(vectors_path)
    tip_file = _tip_path(path)
    if not path.is_file() or not tip_file.is_file():
        return None
    recorded = json.loads(tip_file.read_text(encoding="utf-8"))
    if (recorded["ledger_tip_seq"], recorded["ledger_tip_hash"]) != ledger_tip:
        return None
    return NumpyVectorSearchAdapter.load_npz(path)

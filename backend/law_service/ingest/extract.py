"""Full-text extraction from parliament PDFs and Marsoum sidecar files."""
from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

from law_service.ingest.letters import repair_pdf_pages, repair_remaining_letters

_SCAN_URL_RE = re.compile(
    rb"https?://(?:www\.)?parliament\.gov\.sy/laws/[^\s\"'<>]+?\.(?:tif|tiff|jpg|jpeg|pdf|htm|html)",
    re.I,
)


class MissingPdfToTextError(RuntimeError):
    """Raised when the system `pdftotext` binary is not available."""


class MissingPypdfError(RuntimeError):
    """Raised when pypdf is required for letter repair and is not installed."""


def require_pdftotext() -> str:
    """Return the `pdftotext` path, or fail with a clear operator error."""
    path = shutil.which("pdftotext")
    if not path:
        raise MissingPdfToTextError(
            "pdftotext is required to rebuild the national law corpus. "
            "Install poppler (for example `brew install poppler`) and retry."
        )
    return path


def require_pypdf() -> None:
    try:
        import pypdf  # noqa: F401
    except ImportError as exc:
        raise MissingPypdfError(
            "pypdf is required to repair PDF letter order. "
            "Install it with `pip install pypdf` and retry."
        ) from exc


def extract_pdftotext_pages(path: Path) -> list[str]:
    """Extract pdftotext pages, keeping logical word order."""
    binary = require_pdftotext()
    result = subprocess.run(
        [binary, "-enc", "UTF-8", str(path), "-"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"pdftotext failed for {path}: {err or result.returncode}")
    text = result.stdout or ""
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages or [text]


def extract_pypdf_pages(path: Path) -> list[str]:
    """Extract pypdf pages and apply NFKC so joined letters keep their spelling."""
    require_pypdf()
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages:
        pages.append(unicodedata.normalize("NFKC", page.extract_text() or ""))
    return pages


def extract_pdf_text(path: Path) -> str:
    """Extract PDF text using pdftotext order and pypdf spelling."""
    require_pypdf()
    order_pages = extract_pdftotext_pages(path)
    spell_pages = extract_pypdf_pages(path)
    return repair_remaining_letters(repair_pdf_pages(order_pages, spell_pages))


def extract_pdf_scan_url(path: Path) -> str:
    """Return the parliament scan URL embedded in a link-only PDF, if present."""
    data = path.read_bytes()
    match = _SCAN_URL_RE.search(data)
    if not match:
        # Some parliament captures wrap the scan URL in a PDF literal ending with ')'.
        loose = re.search(
            rb"https?://(?:www\.)?parliament\.gov\.sy/laws/[^\s\"'<>]+",
            data,
            re.I,
        )
        if not loose:
            return ""
        raw = loose.group(0)
    else:
        raw = match.group(0)
    return raw.decode("ascii", errors="ignore").rstrip(".,);]")


def extract_txt_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def extract_source_text(path: Path) -> str:
    """Load full text from a PDF or UTF-8 text sidecar. Images are not extracted."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return extract_txt_text(path)
    if suffix == ".pdf":
        return extract_pdf_text(path)
    raise ValueError(f"Unsupported ingest source type: {path}")

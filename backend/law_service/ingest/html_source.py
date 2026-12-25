"""Read law text from the saved parliament HTML pages.

The parliament PDFs are prints of these pages, and printing lost letters. The page
itself still has them. The pages declare `charset=windows-1256` but are saved as
UTF-8, so the declared charset is ignored and any other encoding is an error.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Mapping, Optional
from urllib.parse import quote, unquote, urljoin

HTML_TEXT_MARKER = "text_source:html"

_SITE = "http://parliament.gov.sy/"
_LAW_START = "معلومات عن هذا القانون"
_LAW_END = "عدد المشاهدات"
_SCAN_HREF_RE = re.compile(r'href="([^"]+\.(?:tiff?|jpe?g|pdf|html?))"', re.I)

_BLOCK_TAGS = frozenset("p div br tr li h1 h2 h3 h4 h5 h6 table ul ol blockquote hr section figure figcaption".split())
_SKIPPED_TAGS = frozenset({"script", "style", "title", "head", "noscript", "svg"})
_HIDDEN_RE = re.compile(r"display\s*:\s*none", re.I)
_LIST_STYLE_RE = re.compile(r"list-style(?:-type)?\s*:[^;]*?\b(none|disc|circle|square|decimal|lower-roman)\b", re.I)
_BULLET = "•"
_ROMAN = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii")
_ARTICLE_LINE_RE = re.compile(r"(?m)^\W*(?:الـ*مادّ?ة|مادّ?ة)\W*\d")
_LONG_CELL = 400


@dataclass
class _List:
    ordered: bool
    style: str
    next_number: int = 1


@dataclass
class _Table:
    """The open row of a table. Each cell collects its own pieces of text."""

    cells: list[list[str]] = field(default_factory=list)


def _list_style(attrs: Mapping[str, Optional[str]]) -> str:
    match = _LIST_STYLE_RE.search(attrs.get("style") or "")
    return match.group(1).lower() if match else ""


def _whole_number(value: Optional[str]) -> Optional[int]:
    """Return the number of `value="3"`. The site also writes `value="NaN"` and `value=""`."""
    return int(value) if value and value.strip().isdigit() else None


def _lines(pieces: Iterable[str]) -> str:
    lines = (re.sub(r"[^\S\n\t]+", " ", line).strip() for line in "".join(pieces).split("\n"))
    return "\n".join(line for line in lines if line)


def _row_text(cells: list[list[str]]) -> str:
    """Join a data row with tabs. A row that lays out law text keeps its lines."""
    texts = [text for text in map(_lines, cells) if text]
    layout = any(len(text) > _LONG_CELL or _ARTICLE_LINE_RE.search(text) for text in texts)
    if layout:
        return "\n".join(texts)
    return "\t".join(text.replace("\n", " ") for text in texts)


class _TextReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._pieces: list[str] = []
        self._tables: list[_Table] = []
        self._lists: list[_List] = []
        self._skipped = 0
        self._hidden_spans: list[bool] = []
        self._marker = ""

    def text(self) -> str:
        while self._tables:
            self._close_row()
            self._tables.pop()
        return _lines(self._pieces)

    def _add(self, piece: str) -> None:
        cells = next((table.cells for table in reversed(self._tables) if table.cells), None)
        (cells[-1] if cells else self._pieces).append(piece)

    def _close_row(self) -> None:
        if not self._tables or not self._tables[-1].cells:
            return
        row = _row_text(self._tables[-1].cells)
        self._tables[-1].cells = []
        self._add(f"\n{row}\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        values = dict(attrs)
        if tag in _SKIPPED_TAGS:
            self._skipped += 1
        elif tag == "span":
            self._hidden_spans.append(bool(_HIDDEN_RE.search(values.get("style") or "")))
        elif tag in ("td", "th"):
            if self._tables:
                self._tables[-1].cells.append([])
        elif tag in _BLOCK_TAGS:
            self._open_block(tag, values)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in _BLOCK_TAGS:
            self._add("\n")

    def _open_block(self, tag: str, values: Mapping[str, Optional[str]]) -> None:
        if tag == "tr":
            self._close_row()
        self._add("\n")
        if tag == "table":
            self._tables.append(_Table())
        elif tag in ("ol", "ul"):
            start = _whole_number(values.get("start")) or 1
            self._lists.append(_List(tag == "ol", _list_style(values), start))
        elif tag == "li":
            self._marker = self._next_marker(values)

    def _next_marker(self, values: Mapping[str, Optional[str]]) -> str:
        """Write the number or bullet that a browser draws in front of a list item."""
        if not self._lists:
            return ""
        current = self._lists[-1]
        style = _list_style(values) or current.style or ("decimal" if current.ordered else "disc")
        number = _whole_number(values.get("value")) or current.next_number
        current.next_number = number + 1
        if style == "none":
            return ""
        if style == "decimal":
            return f"{number}. "
        if style == "lower-roman" and number < len(_ROMAN):
            return f"{_ROMAN[number]}. "
        return f"{_BULLET} " if style in ("disc", "circle", "square") else f"{number}. "

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS:
            self._skipped = max(0, self._skipped - 1)
        elif tag == "span":
            if self._hidden_spans:
                self._hidden_spans.pop()
        elif tag in _BLOCK_TAGS:
            if tag in ("tr", "table"):
                self._close_row()
            if tag == "table" and self._tables:
                self._tables.pop()
            if tag in ("ol", "ul") and self._lists:
                self._lists.pop()
            if tag == "li":
                self._marker = ""
            self._add("\n")

    def handle_data(self, data: str) -> None:
        if self._skipped or any(self._hidden_spans):
            return
        text = re.sub(r"\s+", " ", data)
        if self._marker and text.strip():
            text = self._marker + text.lstrip()
            self._marker = ""
        self._add(text)


def html_to_text(html: str) -> str:
    """Return the visible text, one line for each block, with list numbers written out."""
    reader = _TextReader()
    reader.feed(html)
    reader.close()
    return reader.text()


def read_html(path: Path) -> str:
    """Decode a saved page. UnicodeDecodeError means the page is not UTF-8 and needs a look."""
    return path.read_bytes().decode("utf-8-sig")


def extract_html_text(path: Path) -> str:
    return html_to_text(read_html(path))


def html_scan_url(html: str) -> str:
    """Return the scan that the law section of a page links, or an empty string."""
    start, end = html.find(_LAW_START), html.rfind(_LAW_END)
    if not 0 <= start < end:
        return ""
    match = _SCAN_HREF_RE.search(html, start, end)
    if match is None or ("/laws/" not in match.group(1) and "/SD08/msf/" not in match.group(1)):
        return ""
    return urljoin(_SITE, quote(unquote(match.group(1)), safe="/:"))


def _page_key(path: Path) -> tuple[str, str]:
    """Return the year folder and the parliament page number, which PDF and HTML share."""
    return path.parent.name, path.name.split("_", 1)[0]


@dataclass(frozen=True)
class HtmlPages:
    """The saved pages, found by year folder and page number."""

    by_key: Mapping[tuple[str, str], Path]

    @classmethod
    def read(cls, html_dir: Optional[Path]) -> "HtmlPages":
        if html_dir is None or not html_dir.is_dir():
            return cls({})
        return cls({_page_key(path): path for path in sorted(html_dir.rglob("*.html"))})

    def find(self, pdf_path: Path) -> Optional[Path]:
        return self.by_key.get(_page_key(pdf_path))

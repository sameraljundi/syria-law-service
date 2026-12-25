"""Resolve a law that a text cites by name, such as "قانون السير والمركبات رقم 31 لعام 2004".

The word "قانون" in a name does not tell the kind of instrument. "قانون خدمة
العلم رقم 30 لعام 2007" is a legislative decree, and Law 30/2007 is another law.
So a named citation is resolved only when the name agrees with the stored title.
"""
from __future__ import annotations

import re
from typing import Mapping, Optional

from law_service.ingest.application_period import normalise_clause_text

_KINDS = ("LAW", "LEG-DECREE")
_WORD_RE = re.compile(r"[\u0621-\u064a]+")
_PREFIX_RE = re.compile(r"^(?:وال|بال|لل|ال|و)(?=[\u0621-\u064a]{3})")
_STEM_LENGTH = 4
_MIN_SHARED = 0.5
_GENERIC = frozenset({"قانون", "رقم", "لعام", "المرسوم", "التشريعي", "تعديل", "المتضمن", "النافذ"})


def _stems(text: str) -> frozenset[str]:
    words = [word for word in _WORD_RE.findall(text) if word not in _GENERIC]
    stems = [_PREFIX_RE.sub("", word)[:_STEM_LENGTH] for word in words]
    return frozenset(stem for stem in stems if len(stem) >= 3)


class LawNames:
    """The stored titles, folded for comparison with the names used in other laws."""

    def __init__(self, titles: Mapping[str, str]) -> None:
        self._stems = {
            law_id: _stems(normalise_clause_text(title)) for law_id, title in titles.items()
        }

    def resolve(self, *, name: str, number: int, year: int) -> Optional[str]:
        """Return the one law of that number and year whose title fits the name."""
        wanted = _stems(name)
        ids = [f"{kind}-{number}-{year}" for kind in _KINDS]
        stored = [law_id for law_id in ids if law_id in self._stems]
        if not wanted or not stored:
            return None
        shared = {
            law_id: len(wanted & self._stems[law_id]) / len(wanted) for law_id in stored
        }
        best = max(stored, key=lambda law_id: shared[law_id])
        if shared[best] >= _MIN_SHARED:
            return best
        # A title without a name cannot contradict the citation.
        if len(stored) == 1 and not self._stems[best]:
            return best
        return None

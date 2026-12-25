"""Repair the lam-alif swaps that both PDF readers got wrong, using the whole corpus.

A PDF that stores "لا" as one glyph can come out as "ال": "خلال" becomes "خالل"
and "الاجتماعية" becomes "االجتماعية". When both extractors agree on the wrong
order, one law alone cannot show the fault. The other 2,000 laws can.

Only the order of lam and alef inside a word is changed. No word is replaced by
another word, and a spelling that is a real word is changed only when its
neighbours show that the other word was meant.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Iterable, Optional, Protocol, Sequence, TypeVar

from law_service.ingest.html_source import HTML_TEXT_MARKER
from law_service.ingest.letters import fold_arabic_letters

_LETTERS = "\u0621-\u063a\u0641-\u064a"
_MARKS = "\u064b-\u0652\u0640"
# At least one letter: a lone tatweel used as a dash is not a word.
_WORD_RE = re.compile(rf"[{_MARKS}]*[{_LETTERS}][{_LETTERS}{_MARKS}]*")
_MARK_RE = re.compile(rf"[{_MARKS}]")
_ALEFS = "اأإآ"
# "األحكام" and "االجتماع": no Arabic word starts with alef, alef, lam.
_IMPOSSIBLE_START_RE = re.compile(rf"^([وفبك]{{0,2}})ا([{_ALEFS}])ل")
_MAX_SWAPS = 3
_MIN_KNOWN = 5
_MIN_RATIO = 8
_MIN_NEIGHBOURS = 2
_MIN_LENGTH = 4
_JOINED_PREFIX_RE = re.compile(r"^[وفبك]{1,2}(?=ال)")

# Both spellings of these are words, so the neighbours decide.
_REAL_WORDS = frozenset(
    """
    ثالث ثالثة وثالثة بثالثة الحكام فعال العالقة المالحة ليال الهالك سالمة عالمة عالمات
    عالج ماليين والية الحقة خالف العالم عالم الصالح صالح وال بال كال
    """.split()
)
# "الطالب" and "الطلاب" fit the same sentences, so the stored word stays.
_NEVER_CHANGED = frozenset({"الطالب", "والطالب", "للطالب", "بالطالب", "طالب"})
# A heading follows any sentence, so it says nothing about the word before it.
_HEADINGS = frozenset({"المادة", "مادة", "الماده", "ماده"})
_ALWAYS_WRONG = {"إال": "إلا", "أال": "ألا", "وإال": "وإلا"}


class _Law(Protocol):
    title_ar: str
    body: str
    articles: tuple[tuple[str, str], ...]


LawT = TypeVar("LawT", bound=_Law)


def _plain(word: str) -> str:
    return _MARK_RE.sub("", fold_arabic_letters(word))


def _swapped(word: str) -> set[str]:
    """Every spelling with one to three "ال" pairs turned back into "لا"."""
    pairs = [i for i in range(len(word) - 1) if word[i] in _ALEFS and word[i + 1] == "ل"]
    spellings: set[str] = set()
    for size in range(1, min(len(pairs), _MAX_SWAPS) + 1):
        for chosen in combinations(pairs, size):
            letters = list(word)
            for index in chosen:
                letters[index], letters[index + 1] = letters[index + 1], letters[index]
            spellings.add("".join(letters))
    return spellings - {word}


@dataclass(frozen=True)
class CorpusSpelling:
    """How often each word, and each pair of neighbours, occurs in all laws."""

    words: Counter[str]
    pairs: Counter[tuple[str, str]]

    @classmethod
    def read(cls, texts: Iterable[str]) -> "CorpusSpelling":
        words: Counter[str] = Counter()
        pairs: Counter[tuple[str, str]] = Counter()
        for text in texts:
            found = [_plain(word) for word in _WORD_RE.findall(text)]
            words.update(found)
            pairs.update(zip(found, found[1:]))
        return cls(words=words, pairs=pairs)

    def correct(self, word: str, before: str = "", after: str = "") -> Optional[str]:
        """Return the right spelling of a swapped word, or None when it is right or unsure."""
        if word in _ALWAYS_WRONG:
            return _ALWAYS_WRONG[word]
        options = _swapped(word)
        if not options or word in _NEVER_CHANGED:
            return None
        best = max(sorted(options), key=lambda option: self.words[option])
        if word in _REAL_WORDS:
            meant = self._beside(best, before, after)
            # Leave out the pairs that this very word forms.
            own = bool(before) + bool(after and after not in _HEADINGS)
            stored = self._beside(word, before, after) - own
            enough = meant >= _MIN_NEIGHBOURS and meant >= _MIN_RATIO * stored
            return best if enough else None
        known = self.words[best] if len(word) >= _MIN_LENGTH else 0
        if known >= _MIN_KNOWN and known >= _MIN_RATIO * self.words[word]:
            return best
        if _IMPOSSIBLE_START_RE.match(word):
            return self._repair_start(word, options)
        return None

    def _beside(self, word: str, before: str, after: str) -> int:
        follows = 0 if after in _HEADINGS else self.pairs.get((word, after), 0)
        return self.pairs.get((before, word), 0) + follows

    def _repair_start(self, word: str, options: set[str]) -> Optional[str]:
        start = _IMPOSSIBLE_START_RE.match(word)
        repaired = _IMPOSSIBLE_START_RE.sub(r"\1ال\2", word)
        # "االمدعى" is "المدعى" with a doubled alef, not a swap.
        single = _IMPOSSIBLE_START_RE.sub(r"\1ال", word)
        if start.group(2) == "ا" and self._known(single) > self._known(repaired):
            return None
        # "واإلفالس" holds a second swap: look the word up without "و".
        fixed = [option for option in options if not _IMPOSSIBLE_START_RE.match(option)]
        best = max(sorted(fixed), key=self._known, default=repaired)
        return best if self._known(best) > self._known(repaired) else repaired

    def _known(self, word: str) -> int:
        return self.words[word] + self.words[_JOINED_PREFIX_RE.sub("", word)]


def _respell(text: str, spelling: CorpusSpelling) -> str:
    found = list(_WORD_RE.finditer(text))
    words = [_plain(match.group(0)) for match in found]
    pieces: list[str] = []
    end = 0
    for index, match in enumerate(found):
        right = spelling.correct(
            words[index],
            words[index - 1] if index else "",
            words[index + 1] if index + 1 < len(words) else "",
        )
        if right is None:
            continue
        pieces.extend((text[end : match.start()], right))
        end = match.end()
    return "".join([*pieces, text[end:]])


def repair_corpus_spelling(laws: Sequence[LawT]) -> list[LawT]:
    """Return the laws with the same corrections in the title, the body and the articles."""
    spelling = CorpusSpelling.read(law.body for law in laws)
    repaired: list[LawT] = []
    for law in laws:
        if HTML_TEXT_MARKER in getattr(law, "keywords", ()):
            # The page was never printed to PDF, so its letters are in the order they were typed.
            repaired.append(law)
            continue
        body = _respell(law.body, spelling)
        articles = tuple((number, _respell(text, spelling)) for number, text in law.articles)
        title = _respell(law.title_ar, spelling)
        if (body, articles, title) == (law.body, law.articles, law.title_ar):
            repaired.append(law)
        else:
            repaired.append(replace(law, body=body, articles=articles, title_ar=title))
    return repaired

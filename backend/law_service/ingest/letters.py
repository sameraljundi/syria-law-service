"""Repair PDF letter order by taking spelling from pypdf and order from pdftotext."""
from __future__ import annotations

import difflib
import re
import unicodedata
from collections import defaultdict
from typing import Iterable, Sequence

_WORD_RE = re.compile(r"[\w\u0600-\u06FF]+", re.U)
_DIACRITIC_RE = re.compile(r"[\u064B-\u0652\u0640]")
_ORIENTATION_WINDOW = 250
_ARABIC_FOLD = str.maketrans(
    {
        "ی": "ي",
        "ک": "ك",
        "ھ": "ه",
        "ۀ": "ة",
        "ہ": "ه",
    }
)


def word_tokens(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def fold_arabic_letters(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").translate(_ARABIC_FOLD)


def _anagram_key(word: str) -> str:
    """Same letters in any order give the same key. Digits must also be in the same order.

    Letter order is what the two PDF readers disagree on. The digits of a number are
    right in pdftotext, and "17" must never take the spelling "71".
    """
    folded = _DIACRITIC_RE.sub("", fold_arabic_letters(word))
    digits = "".join(char for char in folded if char.isdigit())
    letters = sorted(char for char in folded if not char.isdigit())
    return f"{digits}|{''.join(letters)}"


def _cheap_ratio(order_words: Sequence[str], spell_words: Sequence[str]) -> float:
    if not order_words or not spell_words:
        return 0.0
    start = max(0, (min(len(order_words), len(spell_words)) // 5))
    left = [_anagram_key(w) for w in order_words[start : start + _ORIENTATION_WINDOW]]
    right = [_anagram_key(w) for w in spell_words[start : start + _ORIENTATION_WINDOW]]
    if not left or not right:
        left = [_anagram_key(w) for w in order_words[:_ORIENTATION_WINDOW]]
        right = [_anagram_key(w) for w in spell_words[:_ORIENTATION_WINDOW]]
    return difflib.SequenceMatcher(a=left, b=right, autojunk=False).ratio()


def _split_glued_token(token: str) -> list[str]:
    match = re.fullmatch(r"(\d+)([^\d\W_].*)", token) or re.fullmatch(
        r"([^\d\W_].*?)(\d+)", token
    )
    if not match:
        return [token]
    return [part for part in match.groups() if part]


def _split_glued_tokens(tokens: Sequence[str]) -> list[str]:
    split: list[str] = []
    for token in tokens:
        split.extend(_split_glued_token(token))
    return split


def logical_spell_tokens(spell_text: str, order_text: str) -> list[str]:
    """Return pypdf tokens in the same reading order as pdftotext."""
    as_is = _split_glued_tokens(word_tokens(spell_text))
    per_line: list[str] = []
    for line in (spell_text or "").splitlines():
        per_line.extend(reversed(_split_glued_tokens(word_tokens(line))))
    reversed_all = list(reversed(as_is))
    order_words = word_tokens(order_text)
    candidates = (as_is, per_line, reversed_all)
    return list(max(candidates, key=lambda cand: _cheap_ratio(order_words, cand)))


def _map_spellings(order_words: Sequence[str], spell_words: Sequence[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    if not order_words or not spell_words:
        return mapping
    matcher = difflib.SequenceMatcher(
        a=[_anagram_key(w) for w in order_words],
        b=[_anagram_key(w) for w in spell_words],
        autojunk=False,
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and (i2 - i1) == (j2 - j1)):
            for offset in range(min(i2 - i1, j2 - j1)):
                order_word = order_words[i1 + offset]
                spell_word = spell_words[j1 + offset]
                if tag == "equal" or _anagram_key(order_word) == _anagram_key(spell_word):
                    mapping[i1 + offset] = fold_arabic_letters(spell_word)
    vocab: dict[str, set[str]] = defaultdict(set)
    spellings = {fold_arabic_letters(word) for word in spell_words}
    for word in spell_words:
        vocab[_anagram_key(word)].add(fold_arabic_letters(word))
    for index, word in enumerate(order_words):
        if index in mapping:
            continue
        current = fold_arabic_letters(word)
        options = vocab.get(_anagram_key(word))
        if options and len(options) == 1 and current not in spellings:
            mapping[index] = fold_arabic_letters(next(iter(options)))
    return mapping


def _expand_glued_tokens(tokens: Sequence[str]) -> list[str]:
    expanded: list[str] = []
    for token in tokens:
        expanded.append(token)
        glued = re.fullmatch(r"(\d+)(\D+)", token) or re.fullmatch(r"(\D+)(\d+)", token)
        if glued:
            expanded.extend(part for part in glued.groups() if part)
    return expanded


def apply_unique_spellings(text: str, spell_words: Sequence[str]) -> str:
    vocab: dict[str, set[str]] = defaultdict(set)
    spellings = {fold_arabic_letters(word) for word in spell_words}
    for word in spell_words:
        folded = fold_arabic_letters(word)
        vocab[_anagram_key(folded)].add(folded)
    mapping: dict[int, str] = {}
    for index, word in enumerate(word_tokens(text)):
        current = fold_arabic_letters(word)
        options = vocab.get(_anagram_key(current))
        if options and len(options) == 1 and current not in spellings:
            mapping[index] = next(iter(options))
    return apply_spelling(text, mapping)


def apply_spelling(order_text: str, mapping: dict[int, str]) -> str:
    index = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal index
        replacement = mapping.get(index, fold_arabic_letters(match.group(0)))
        index += 1
        return replacement

    return _WORD_RE.sub(_replace, order_text or "")


def repair_with_spelling(order_text: str, spell_text: str) -> str:
    """Keep pdftotext word order and copy unambiguous pypdf spellings onto it."""
    order_words = word_tokens(order_text)
    spell_words = logical_spell_tokens(spell_text, order_text)
    return apply_spelling(order_text, _map_spellings(order_words, spell_words))


def _nonempty_pages(pages: Iterable[str]) -> list[str]:
    items = list(pages)
    while items and not items[-1].strip():
        items.pop()
    return items


_LA_FOLLOWERS = frozenset(
    {
        "يجوز",
        "يجب",
        "يتجاوز",
        "تتجاوز",
        "تقل",
        "يقل",
        "تزيد",
        "يزيد",
        "يعمل",
        "يزال",
        "تزال",
        "يشمل",
        "يمكن",
        "يقبل",
        "يجري",
    }
)
_THREE_FOLLOWERS = frozenset({"أشهر", "اشهر", "أنواع", "انواع", "أيام", "ايام", "سنوات", "أشهر"})
_THREE_LEADERS = frozenset({"خلال", "بعد", "مدة", "مهلة"})


def repair_remaining_letters(text: str) -> str:
    """Fix leftover لا/ثلاثة swaps that dual extraction did not resolve."""
    words = word_tokens(text)
    mapping: dict[int, str] = {}
    for index, word in enumerate(words):
        folded = fold_arabic_letters(word)
        nxt = fold_arabic_letters(words[index + 1]) if index + 1 < len(words) else ""
        prev = fold_arabic_letters(words[index - 1]) if index else ""
        if folded == "ال" and nxt in _LA_FOLLOWERS:
            mapping[index] = "لا"
        elif folded == "ثالثة" and (nxt in _THREE_FOLLOWERS or prev in _THREE_LEADERS):
            mapping[index] = "ثلاثة"
    return apply_spelling(text, mapping) if mapping else text


def repair_pdf_pages(order_pages: Sequence[str], spell_pages: Sequence[str]) -> str:
    """Align each page when both extractors produced a similar page count."""
    order = _nonempty_pages(order_pages)
    spell = _nonempty_pages(unicodedata.normalize("NFKC", page or "") for page in spell_pages)
    if not order:
        return ""
    if not spell:
        return "\n".join(order)

    page_delta = abs(len(order) - len(spell))
    if page_delta > 2 or min(len(order), len(spell)) == 0:
        return repair_with_spelling("\n".join(order), "\n".join(spell))

    logical_pages = [
        logical_spell_tokens(spell[i], order[i]) if i < len(spell) else []
        for i in range(len(order))
    ]
    vocab_words = _expand_glued_tokens([word for page in logical_pages for word in page])
    repaired: list[str] = []
    paired = min(len(order), len(spell))
    for i in range(len(order)):
        order_words = word_tokens(order[i])
        spell_words = logical_pages[i] if i < paired else vocab_words
        repaired.append(apply_spelling(order[i], _map_spellings(order_words, spell_words)))
    return apply_unique_spellings("\n".join(repaired), vocab_words)

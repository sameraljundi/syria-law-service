"""Gap-fill articles missing from a primary source PDF, with recorded provenance."""
from __future__ import annotations

from pathlib import Path

# Recovered from a published copy of Legislative Decree 107/2011 after the
# parliament and ministry captures skipped the garbled page that holds 89-90.
# Source PDF SHA-256: d9d6ff4b0de53935575241d23fe33797513b6bdc05f4f39aecb4d4ddfe0c97f4
# Source URL: https://www.houmsilaw.com/img/uploads1/law_112.pdf
DECREE_107_SUPPLEMENT_SHA256 = "d9d6ff4b0de53935575241d23fe33797513b6bdc05f4f39aecb4d4ddfe0c97f4"
DECREE_107_SUPPLEMENT_URL = "https://www.houmsilaw.com/img/uploads1/law_112.pdf"
DECREE_107_SUPPLEMENT_ARTICLES: dict[str, str] = {
    "89": (
        "على مجلس الوحدة الإدارية تأمين مقر لاجتماع اللجنة، ويمارس المختار فيه "
        "مهامه اليومية، ويقع على عاتق المختار دفع النفقات والالتزامات كافة التي "
        "تترتب على استخدام هذا المقر (ماء – كهرباء – هاتف ...)."
    ),
    "90": (
        "يشترط في المختار ما يلي:\n"
        "1- أن يكون متمتعاً بجنسية الجمهورية العربية السورية منذ خمس سنوات على الأقل.\n"
        "2- أن يكون من غير العاملين في الدولة.\n"
        "3- أن يكون مقيداً على سجل الأحوال المدنية للوحدة الإدارية، وفي حال عدم "
        "وجود سجل أحوال مدنية يمكن أن يعين من المقيمين إقامة دائمة فيها.\n"
        "4- أن لا يقل عمره عن 35 عاماً.\n"
        "5- أن يكون حاصلاً على مرحلة التعليم الأساسي على الأقل.\n"
        "6- غير محكوم بجناية أو جرم شائن.\n"
        "7- أن يكون قادراً على القيام بمهامه بشكل سليم."
    ),
}

_DECREE_107_ID = "LEG-DECREE-107-2011"
_LOCAL_SUPPLEMENT = Path("data/raw/supplements/decree_107_2011_houmsilaw.pdf")


def supplement_article_note() -> str:
    return (
        "recovered from alternate published copy; "
        f"source_url:{DECREE_107_SUPPLEMENT_URL}; "
        f"source_sha256:{DECREE_107_SUPPLEMENT_SHA256}"
    )


def fill_missing_articles(
    law_id: str,
    articles: tuple[tuple[str, str], ...],
) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...], dict[str, str]]:
    """Insert recovered articles that the primary extract omitted."""
    if law_id != _DECREE_107_ID:
        return articles, (), {}
    have = {number for number, _text in articles}
    missing = {
        number: text
        for number, text in DECREE_107_SUPPLEMENT_ARTICLES.items()
        if number not in have
    }
    if not missing:
        return articles, (), {}
    merged = list(articles)
    for number, text in missing.items():
        merged.append((number, text))
    merged.sort(key=lambda item: (int(item[0]) if item[0].isdigit() else 10_000, item[0]))
    keywords = (
        "supplement_source:houmsilaw",
        f"supplement_sha256:{DECREE_107_SUPPLEMENT_SHA256}",
        f"supplement_url:{DECREE_107_SUPPLEMENT_URL}",
        "supplement_articles:" + ",".join(sorted(missing, key=lambda n: int(n))),
    )
    if _LOCAL_SUPPLEMENT.is_file():
        keywords = keywords + (f"supplement_file:{_LOCAL_SUPPLEMENT.as_posix()}",)
    notes = {number: supplement_article_note() for number in missing}
    return tuple(merged), keywords, notes

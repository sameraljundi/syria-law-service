"""Unit tests for corpus cleaning, identity, article splitting, and relation extraction."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from law_service.domain import RelationType
from law_service.ingest.application_period import (
    parse_end_of_application,
    parse_in_force_date,
)
from law_service.ingest.articles import split_articles
from law_service.ingest.clean import clean_extracted_text, strip_bidi_controls
from law_service.ingest.extract import MissingPdfToTextError, require_pdftotext
from law_service.ingest.identity import (
    page_source_not_in_force,
    page_status_is_active,
    parse_filename_identity,
    parse_gregorian_date,
    parse_page_identity,
    resolve_identity,
)
from law_service.ingest.letters import repair_with_spelling
from law_service.ingest.pipeline import DEMO_LAW_IDS
from law_service.ingest.relations import extract_relation_candidates

REPO = Path(__file__).resolve().parents[2]
DECREE_107_PDF = (
    REPO
    / "data/raw/syrian_law_1920-2024_ar/2011/4390_المرسوم التشريعي 107 لعام 2011 قانون الإدارة المحلية.pdf"
)
LAW_11_PDF = (
    REPO
    / "data/raw/syrian_law_1920-2024_ar/2015/15266_القانون 11 لعام 2015 تعديل المرسوم التشريعي 107 لعام 2011 قانون الإدارة المحلية.pdf"
)
CIVIL_CODE_PDF = REPO / "data/raw/syrian_law_1920-2024_ar/1940/12162_القانون المدني.pdf"
LAW_24_PDF = REPO / "data/raw/syrian_law_1920-2024_ar/2003/5386_القانون 24 لعام 2003 قانون ضريبة الدخل.pdf"
LAW_31_PDF = (
    REPO
    / "data/raw/syrian_law_1920-2024_ar/2006/5039_القانون 31 لعام 2006 قانون الأحوال الشخصية للطوائف الكاثوليكية.pdf"
)
LINK_ONLY_PDF = (
    REPO
    / "data/raw/syrian_law_1920-2024_ar/1930/13851_المرسوم الاشتراعي 4 لعام 1933 رسوم الباندرول على التبغ والتنباك.pdf"
)
MARSOUM_TXT = (
    REPO
    / "data/raw/syrian_memory_marsoum/2026/03/المرسوم 69 لعام 2026 - تشكيل لجان تقدير الضرر ومنح إعفاءات ضريبية ورسومية للمنشآت التجارية والصناعية والسياحية المتضررة.txt"
)


DECREE_107_RAW = """
Change Language
عن المجلس
المرسوم التشريعي  107لعام  2011قانون الإدارة المحلية
مرسوم تشريعي رقم  /107/للعام 2011
التاريخ-ميلادي2011-08-23 :
نشر بتاريخ2011-08-23 :
القسم :مرسوم تشريعي
نافذ
المرسوم التشريعي  107لعام 2011
قانون الإدارة المحلية
رئيس الجمهورية
يرسم ما يلي:
المادة (:)1
يقصد بالتعابير الواردة في معرض تطبيق هذا القانون المعاني المبينة بجانب كل منها:
المادة (:)2
تحدث وحدات الإدارة المحلية.
المحامي ناهل المصري
عدد المشاهدات: 12
"""

LAW_11_BODY = """
رئيس الجمهورية
المادة 1
يعدل البند 1 من المادة 55 من قانون الإدارة المحلية الصادر بالمرسوم التشريعي رقم 107 لعام 2011
ليصبح كالآتي:
المادة 2
ينشر هذا القانون في الجريدة الرسمية.
"""

CIVIL_HEADER = """
القانون المدني
مرسوم تشريعي رقم /84/ للعام 1949
التاريخ-ميلادي: 1949-05-18
نشر بتاريخ: 1949-05-18
القسم: مرسوم تشريعي
نافذ
القانون المدني
باب تمهيدي
المادة 1
تسري النصوص التشريعية على جميع المسائل.
المادة 2
لا يجوز إلغاء نص تشريعي إلا بتشريع لاحق.
"""

MARSOUM_TXT_FIXTURE = """
Title : المرسوم 69 لعام 2026: تشكيل لجان تقدير الضرر
Date  : 2026-03-18
Type  : مرسوم / قانون
Lang  : العربية
Issuer: رئاسة الجمهورية العربية السورية
URL   : https://syrianmemory.org/archive/documents/example
ID    : example
======================================================================

الجمهورية العربية السورية
المرسوم رقم 69 لعام 2026
رئيس الجمهورية
يرسم ما يلي:
المادة (1):
يقصد بالكلمات والعبارات الواردة في هذا المرسوم المعاني المبينة بجانب كل منها:
المادة (2):
تشكل لجنة أو أكثر في كل محافظة لتقدير الضرر.
"""


def test_bidi_strip_and_dual_extract_spelling() -> None:
    raw = "قانون \u202bالإدارة\u202c المحلية التاريخ-ميلادي"
    stripped = strip_bidi_controls(raw)
    assert "\u202b" not in stripped
    repaired = repair_with_spelling(
        "لا يجوز العمل خالل ثالثة أيام في املادة الأولى إلا بسبب العالقة",
        "لا يجوز العمل خلال ثلاثة أيام في المادة الأولى إلا بسبب العلاقة",
    )
    assert "خلال" in repaired
    assert "ثلاثة" in repaired
    assert "المادة" in repaired
    assert "العلاقة" in repaired
    assert "خالل" not in repaired
    assert "املادة" not in repaired


def test_decree_107_cleaning_keeps_full_body_and_drops_chrome() -> None:
    cleaned = clean_extracted_text(DECREE_107_RAW, source_kind="parliament")
    assert "Change Language" not in cleaned.body
    assert "المحامي ناهل المصري" not in cleaned.body
    assert "المادة (:)1" in cleaned.body
    assert "الإدارة" in cleaned.body
    assert "2011-08-23" in cleaned.metadata_text


def test_article_split_decree_107_headers_and_civil_code() -> None:
    decree = split_articles("المادة (:)1\nتعاريف\nالمادة (:)2\nإحداث الوحدات")
    assert decree.unsplit is False
    assert [n for n, _ in decree.articles] == ["1", "2"]

    civil = split_articles("باب تمهيدي\nالمادة 1\nنص أول\nالمادة 2\nنص ثان")
    assert [n for n, _ in civil.articles] == ["1", "2"]
    assert "باب تمهيدي" in civil.articles[0][1]

    marsoum = split_articles("المادة (1):\nتعريف\nالمادة (2):\nلجنة")
    assert [n for n, _ in marsoum.articles] == ["1", "2"]

    dashed = split_articles("المادة – – 1\nتعريف\nالمادة ـ 2\nنص\nمادة –  – 3نص ثالث")
    assert [n for n, _ in dashed.articles] == ["1", "2", "3"]

    eastern = split_articles("المادة ١\nنص")
    assert eastern.articles[0][0] == "1"

    unsplit = split_articles("هذا نص بلا ترويسة مواد.")
    assert unsplit.unsplit is True
    assert unsplit.articles[0][0] == "unsplit"

    long_one = split_articles("المادة 1\n" + ("نص طويل " * 2000))
    assert long_one.unsplit is True
    assert long_one.articles[0][0] == "unsplit"

    mid = split_articles(
        "المادة (:)61\nنص سابق\n"
        "للمجالس المادة ( )62يتولى المكتب التنفيذي\n"
        "المادة ()63\nنص لاحق\n"
        "الخ\".المادة ()133أحكام ختامية"
    )
    assert [n for n, _ in mid.articles] == ["61", "62", "63", "133"]
    cited = split_articles("المادة 1\nيعدل البند 1 من المادة ( )32من القانون.\nالمادة 2\nينشر.")
    assert [n for n, _ in cited.articles] == ["1", "2"]
    cited_above = split_articles(
        "المادة (:)61\nإضافة إلى الاختصاصات الواردة في المادة ( )60أعلاه يتولى المجلس.\n"
        "المادة ( )62يتولى المكتب."
    )
    assert [n for n, _ in cited_above.articles] == ["61", "62"]
    assert "يتولى المجلس" in cited_above.articles[0][1]

    wrapped = split_articles(
        "المادة 1\nنص أول\n"
        "المادة 2\nيستثنى من شمول هذا القانون الجرائم المنصوص عليها في\n"
        "المادة 365 وحتى المادة 367 من قانون العقوبات.\n"
        "المادة 3\nينشر."
    )
    assert [n for n, _ in wrapped.articles] == ["1", "2", "3"]
    assert "المادة 365" in wrapped.articles[1][1]

    slash = split_articles("/مادة / 1\nتعريف\n/مادة /2\nحكم\n(المادة )3\nختام")
    assert [n for n, _ in slash.articles] == ["1", "2", "3"]

    quoted = split_articles(
        "المادة 1\n"
        "يعدّل رقم المادة الوارد ضمن مقدمة المادة ( )33 بعنوان الظروف ليصبح 18.\n"
        "المادة 2\nينشر هذا المرسوم التشريعي."
    )
    assert [n for n, _ in quoted.articles] == ["1", "2"]
    assert "المادة ( )33" in quoted.articles[0][1]


def test_internal_clause_is_not_a_new_article() -> None:
    split = split_articles("المادة 1\nيعدل البند 1 من المادة 55 من القانون.\nالمادة 2\nينشر هذا القانون.")
    assert [n for n, _ in split.articles] == ["1", "2"]
    assert "المادة 55" in split.articles[0][1]


def test_filename_and_page_identity() -> None:
    path = Path("4390_المرسوم التشريعي 107 لعام 2011 قانون الإدارة المحلية.pdf")
    ident = parse_filename_identity(path)
    assert ident is not None
    assert ident.law_id == "LEG-DECREE-107-2011"

    karar = parse_filename_identity(Path("6434_القرار 1558 لعام 1984 نظام توزيع المقاسم.pdf"))
    assert karar is not None
    assert karar.law_id == "REG-1558-1984"

    ishtirai = parse_filename_identity(Path("المرسوم الاشتراعي 2 لعام 1933 رسوم المشروبات الروحية.pdf"))
    assert ishtirai is not None
    assert ishtirai.law_id == "LEG-DECREE-2-1933"

    lilam = parse_filename_identity(Path("المرسوم التشريعي 50 للعام 2001.pdf"))
    assert lilam is not None
    assert lilam.law_id == "LEG-DECREE-50-2001"

    jumhuri = parse_filename_identity(Path("4371_القرار الجمهوري 33 لعام 2011 تشكيل اللجنة الوطنية.pdf"))
    assert jumhuri is not None
    assert jumhuri.law_id == "PRES-DEC-33-2011"

    marsoum_paren = parse_filename_identity(
        Path("المرسوم رقم (263) لعام 2025 يقضي بتشكيل اللجنة الوطنية.txt")
    )
    assert marsoum_paren is not None
    assert marsoum_paren.law_id == "PRES-DEC-263-2025"

    civil = resolve_identity(Path("12162_القانون المدني.pdf"), CIVIL_HEADER)
    assert civil is not None
    assert civil.law_id == "LEG-DECREE-84-1949"

    news = resolve_identity(
        Path("22958_الرئيس الأسد يصدر قانوناً خاصاً بالجريمة المعلوماتية.pdf"),
        "قانون رقم /18/ للعام 2022\nالقسم :قانون\nالتاريخ-ميلادي2022-04-17 :",
    )
    assert news is not None
    assert news.law_id == "LAW-18-2022"

    underscored = parse_filename_identity(
        Path("19424_القانون رقم _15_ لعام 2018 المتضمن تعديل مقدار تعويض المكتبة المنصوص عليه في القانون رقم 3 لعام 1995.pdf")
    )
    assert underscored is not None
    assert underscored.law_id == "LAW-15-2018"

    amending = resolve_identity(
        Path("19424_القانون رقم _15_ لعام 2018 المتضمن تعديل القانون رقم 3 لعام 1995.pdf"),
        "قانون رقم /15/ للعام 2018\nالقسم :قانون\n",
    )
    assert amending is not None
    assert amending.law_id == "LAW-15-2018"

    cited = resolve_identity(
        Path("12278_قانون العقوبات العام 148 لعام 1949 (المعدّل بــ المرسوم التشريعي 1 لعام 2011).pdf"),
        "قانون رقم /148/ للعام 1949\nالقسم :قانون\n",
    )
    assert cited is not None
    assert cited.law_id == "LAW-148-1949"

    instructions = resolve_identity(
        Path("16288_التعليمات التنفيذية لقانون المنافسة ومنع الاحتكار رقم _7_ لعام 2008.pdf"),
        "قانون رقم /7/ للعام 2008\nالقسم :قانون\n",
    )
    assert instructions is None


def test_real_gregorian_dates_and_reported_fallback(tmp_path: Path) -> None:
    day = parse_gregorian_date(metadata_text="التاريخ-ميلادي: 2011-08-23", year_hint=2011)
    assert day.value == date(2011, 8, 23)
    assert day.precision == "day"

    marsoum = parse_gregorian_date(
        metadata_text=MARSOUM_TXT_FIXTURE,
        marsoum_headers={"date": "2026-03-18"},
        year_hint=2026,
    )
    assert marsoum.value == date(2026, 3, 18)
    assert marsoum.precision == "day"

    month_path = tmp_path / "2025" / "06" / "المرسوم 1 لعام 2025.txt"
    month = parse_gregorian_date(metadata_text="", path=month_path, year_hint=2025)
    assert month.value == date(2025, 6, 1)
    assert month.precision == "month"

    year_only = parse_gregorian_date(metadata_text="", year_hint=1999)
    assert year_only.value == date(1999, 1, 1)
    assert year_only.precision == "year"

    in_force = parse_in_force_date(
        "ويعتبر نافذا من تاريخ .2011-10-1",
        issue_date=date(2011, 8, 23),
        year_hint=2011,
    )
    assert in_force == date(2011, 10, 1)
    assert parse_in_force_date("لا يذكر يوم النفاذ هنا", year_hint=2011) is None
    assert parse_in_force_date(
        "وإلا تصبح نافذة من تاريخ نشرها في الجريدة الرسمية",
        issue_date=date(1975, 7, 16),
        year_hint=1975,
    ) is None
    assert parse_in_force_date(
        "ويعتبر نافذا من تاريخ صدوره",
        issue_date=date(1969, 1, 26),
        year_hint=1969,
    ) == date(1969, 1, 26)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعتبر نافذا من أول السنة التالية لتاريخ صدوره.",
        issue_date=date(2003, 11, 18),
        year_hint=2003,
    ) == date(2004, 1, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعمل به بدءا من أول الشهر الذي يلي تاريخ نشره.",
        issue_date=date(2016, 1, 3),
        publication_date=date(2016, 1, 3),
        year_hint=2016,
    ) == date(2016, 2, 1)
    assert parse_in_force_date(
        "ويعمل به اعتبارا من تاريخ 1/4/2008م.",
        issue_date=date(2007, 12, 9),
        year_hint=2007,
    ) == date(2008, 4, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعمل به من أول الشهر التالي لصدوره.",
        issue_date=date(1980, 1, 20),
        year_hint=1980,
    ) == date(1980, 2, 1)
    assert parse_in_force_date(
        "ينشر هذا المرسوم التشريعي في الجريدة الرسمية ويعمل به اعتبارا من . /1/5/2008/",
        issue_date=date(2008, 5, 1),
        year_hint=2008,
    ) == date(2008, 5, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعتبر نافذا بعد خمسة عشر يوما تلي تاريخ نشره.",
        issue_date=date(1993, 7, 5),
        publication_date=date(1993, 7, 5),
        year_hint=1993,
    ) == date(1993, 7, 20)
    assert parse_in_force_date(
        "ينشر هذا المرسوم التشريعي ويعتبر نافذاً من تاريخـ 1989-7-1",
        issue_date=date(1989, 7, 17),
        year_hint=1989,
    ) == date(1989, 7, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعتبر نافذاً من بداية الشهر الذي يلي تاريخ صدوره.",
        issue_date=date(2003, 12, 11),
        year_hint=2003,
    ) == date(2004, 1, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعتبر نافذا اعتبارا من أول العام الذي يلي تاريخ صدوره.",
        issue_date=date(2004, 10, 26),
        year_hint=2004,
    ) == date(2005, 1, 1)
    assert parse_end_of_application(
        "يعمل بهذا القانون اعتبارا من تاريخ صدوره ولمدة سنة.",
        start=date(2006, 1, 3),
    ) == date(2007, 1, 3)
    assert parse_in_force_date(
        "يعتبر هذا القانون نافذ المفعول اعتبارا من 1960-5-1 وتلغى الأحكام المخالفة.",
        issue_date=date(1961, 11, 26),
        year_hint=1961,
    ) == date(1960, 5, 1)
    assert parse_in_force_date(
        "ينشر هذا القانون ويعتبر نافذا بعد مدة ثلاثة أشهر من تاريخ نشره في الجريدة الرسمية.",
        issue_date=date(1980, 4, 3),
        publication_date=date(1980, 4, 3),
        year_hint=1980,
    ) == date(1980, 7, 3)
    assert parse_in_force_date(
        "يعمل به ابتداء من نشر في نشرة المفوضية العليا الرسمية.",
        issue_date=date(1929, 5, 24),
        publication_date=date(1929, 5, 24),
        year_hint=1929,
    ) == date(1929, 5, 24)
    assert parse_in_force_date(
        "ينشر هذا القانون في الجريدة الرسمية ويعمل به من تاريخ اليوم التالي لصدوره.",
        issue_date=date(2014, 1, 6),
        year_hint=2014,
    ) == date(2014, 1, 7)
    assert parse_in_force_date(
        "ينشر هذا المرسوم التشريعي في الجريدة الرسمية ويعمل به اعتباراً من أول أيلول لعام 1980.",
        issue_date=date(1980, 8, 31),
        year_hint=1980,
    ) == date(1980, 9, 1)
    assert parse_end_of_application(
        "يعمل به اعتباراً من أول أيلول لعام 1980 وحتى 31كانون الأول عام 1981م.",
        start=date(1980, 9, 1),
    ) == date(1982, 1, 1)


def test_source_not_in_force_is_not_treated_as_active() -> None:
    assert page_source_not_in_force("معلومات عن هذا القانون:\nغير نافذ")
    assert page_status_is_active("معلومات عن هذا القانون:\nغير نافذ") is False
    assert page_status_is_active("معلومات عن هذا القانون:\nنافذ") is True
    assert page_source_not_in_force(
        "معلومات عن هذا القانون:\nنافذ\nوإلا كانت القسمة غير نافذة في حقهم"
    ) is False


def test_law_11_links_to_decree_107_article_55() -> None:
    scan = extract_relation_candidates(
        source_law_id="LAW-11-2015",
        title_ar="القانون 11 لعام 2015 تعديل المرسوم التشريعي 107 لعام 2011 قانون الإدارة المحلية",
        body=LAW_11_BODY,
        known_ids={"LAW-11-2015", "LEG-DECREE-107-2011"},
    )
    assert scan.candidates
    hit = next(c for c in scan.candidates if c.target_law_id == "LEG-DECREE-107-2011")
    assert hit.relation_type == RelationType.AMENDS
    assert "55" in hit.target_articles


def test_late_repeal_clause_links_civil_procedure_code() -> None:
    body = ("مادة تمهيدية.\n" * 400) + (
        "تلغى أحكام المرسوم التشريعي رقم 84 تاريخ 1953-09-28 وتعديلاته"
    )
    scan = extract_relation_candidates(
        source_law_id="LAW-1-2016",
        title_ar="القانون 1 لعام 2016 قانون أصول المحاكمات",
        body=body,
        known_ids={"LAW-1-2016", "LEG-DECREE-84-1953"},
    )
    hit = next(c for c in scan.candidates if c.target_law_id == "LEG-DECREE-84-1953")
    assert hit.relation_type == RelationType.REPEALS


def test_citation_and_amendments_are_not_stored_as_amends() -> None:
    scan = extract_relation_candidates(
        source_law_id="PRES-DEC-127-2020",
        title_ar="المرسوم 127 لعام 2020 إنهاء تعيين محافظ",
        body=(
            "بناء على أحكام قانون الإدارة المحلية الصادر بالمرسوم التشريعي رقم 107 لعام 2011 وتعديلاته"
        ),
        known_ids={"PRES-DEC-127-2020", "LEG-DECREE-107-2011"},
    )
    hit = next(c for c in scan.candidates if c.target_law_id == "LEG-DECREE-107-2011")
    assert hit.relation_type == RelationType.REFERS_TO

    waived = extract_relation_candidates(
        source_law_id="LAW-12-2015",
        title_ar="القانون 12 لعام 2015 الإعفاء من الغرامات",
        body="يعفى المكلفون الخاضعون لأحكام القانون رقم 60 لعام 2004 وتعديلاته من الغرامات.",
        known_ids={"LAW-12-2015", "LAW-60-2004"},
    )
    hit = next(c for c in waived.candidates if c.target_law_id == "LAW-60-2004")
    assert hit.relation_type == RelationType.REFERS_TO

    kept = extract_relation_candidates(
        source_law_id="LAW-20-1974",
        title_ar="القانون 20 لعام 1974 قانون الاستملاك",
        body="تبقى أحكام القانون رقم 18 لعام 1971 نافذة المفعول.",
        known_ids={"LAW-20-1974", "LAW-18-1971"},
    )
    hit = next(c for c in kept.candidates if c.target_law_id == "LAW-18-1971")
    assert hit.relation_type == RelationType.REFERS_TO

    cited = extract_relation_candidates(
        source_law_id="LAW-14-2015",
        title_ar="القانون 14 لعام 2015 قانون التجارة الداخلية",
        body=(
            "إعلان المخالف إذا تكررت المخالفة. مع مراعاة أحكام قانون الإدارة المحلية "
            "الصادر بالمرسوم التشريعي رقم 107 لعام 2011 تشكل لجان لتحديد الأسعار."
        ),
        known_ids={"LAW-14-2015", "LEG-DECREE-107-2011"},
    )
    hit = next(c for c in cited.candidates if c.target_law_id == "LEG-DECREE-107-2011")
    assert hit.relation_type == RelationType.REFERS_TO

    prefixed = extract_relation_candidates(
        source_law_id="LAW-11-2015",
        title_ar="القانون 11 لعام 2015",
        body="ويعدل المرسوم التشريعي رقم 107 لعام 2011 وفق الآتي.",
        known_ids={"LAW-11-2015", "LEG-DECREE-107-2011"},
    )
    hit = next(c for c in prefixed.candidates if c.target_law_id == "LEG-DECREE-107-2011")
    assert hit.relation_type == RelationType.AMENDS

    wrapped_year = extract_relation_candidates(
        source_law_id="LEG-DECREE-9-2017",
        title_ar="المرسوم التشريعي 9 لعام 2017",
        body="تعدل المواد ذوات الأرقام 1 و 49 من المرسوم التشريعي رقم /12/لعام\n/1970/المتضمن قانون مزاولة المهن الطبية لتصبح على الشكل الآتي.",
        known_ids={"LEG-DECREE-9-2017", "LEG-DECREE-12-1970"},
    )
    hit = next(c for c in wrapped_year.candidates if c.target_law_id == "LEG-DECREE-12-1970")
    assert hit.relation_type == RelationType.AMENDS

    split_verb = extract_relation_candidates(
        source_law_id="LEG-DECREE-30-2023",
        title_ar="المرسوم التشريعي 30 لعام 2023",
        body="تعّد ل الفقرة ب من المادة 6 من المرسوم التشريعي رقم 51 لعام 2006 وتعديلاته، لتصبح على النحو الآتي.",
        known_ids={"LEG-DECREE-30-2023", "LEG-DECREE-51-2006"},
    )
    hit = next(c for c in split_verb.candidates if c.target_law_id == "LEG-DECREE-51-2006")
    assert hit.relation_type == RelationType.AMENDS

    other_object = extract_relation_candidates(
        source_law_id="LAW-19-2012",
        title_ar="القانون 19 لعام 2012 قانون مكافحة الإرهاب",
        body=(
            "تلغى المواد من المادة 304 وحتى 306 من قانون العقوبات وعقوبة تمويل الإرهاب "
            "المنصوص عليها بالمادة 14 من قانون مكافحة غسل الأموال الصادر بالمرسوم التشريعي "
            "رقم 33 لعام 2005 وتعديلاته."
        ),
        known_ids={"LAW-19-2012", "LEG-DECREE-33-2005"},
    )
    hit = next(c for c in other_object.candidates if c.target_law_id == "LEG-DECREE-33-2005")
    assert hit.relation_type == RelationType.AMENDS
    assert hit.target_articles == ("14",)

    deemed = extract_relation_candidates(
        source_law_id="LAW-5-2001",
        title_ar="القانون 5 لعام 2001 تعديلات على مراسيم خاصة بأصحاب المعاشات التقاعدية",
        body=(
            "تلغى المادة /5/ من المرسوم التشريعي رقم /8/ تاريخ ، 1995-10-2 كما تلغى السقوف "
            "الرقمية للمعاشات ويعتبر المرسوم التشريعي رقم /37/ تاريخ 2000-8-26 معدلا بما يتفق "
            "مع أحكام هذه المادة."
        ),
        known_ids={"LAW-5-2001", "LEG-DECREE-37-2000", "LEG-DECREE-8-1995"},
    )
    hit = next(c for c in deemed.candidates if c.target_law_id == "LEG-DECREE-37-2000")
    assert hit.relation_type == RelationType.AMENDS
    hit = next(c for c in deemed.candidates if c.target_law_id == "LEG-DECREE-8-1995")
    assert hit.relation_type == RelationType.AMENDS
    assert hit.target_articles == ("5",)

    named = extract_relation_candidates(
        source_law_id="LEG-DECREE-44-2005",
        title_ar="المرسوم التشريعي 44 لعام 2005",
        body=(
            "تلغى جميع الأحكام المخالفة لهذا المرسوم التشريعي وبصورة خاصة أحكام "
            "القانون رقم 1 لعام 1981."
        ),
        known_ids={"LEG-DECREE-44-2005", "LAW-1-1981"},
    )
    hit = next(c for c in named.candidates if c.target_law_id == "LAW-1-1981")
    assert hit.relation_type == RelationType.REPEALS

    shared = extract_relation_candidates(
        source_law_id="LAW-61-2004",
        title_ar="القانون 61 لعام 2004 تعديل بعض مراسيم توزيع الدولة للأراضي",
        body=(
            "تعدل أحكام البند أولاً من المادة 16 من المرسوم التشريعي رقم / 88 /لعام ،1963 "
            "والمادة 5 من المرسوم التشريعي رقم 166 لعام 1968."
        ),
        known_ids={"LAW-61-2004", "LEG-DECREE-88-1963", "LEG-DECREE-166-1968"},
    )
    hit = next(c for c in shared.candidates if c.target_law_id == "LEG-DECREE-166-1968")
    assert hit.relation_type == RelationType.AMENDS

    prior = extract_relation_candidates(
        source_law_id="LAW-1-2022",
        title_ar="القانون 1 لعام 2022",
        body=(
            "تعدل المادة 6 من القانون رقم 18 لعام 2004 والمعدلة بالمرسوم التشريعي "
            "رقم 28 لعام 2015 لتصبح على النحو الآتي."
        ),
        known_ids={"LAW-1-2022", "LAW-18-2004", "LEG-DECREE-28-2015"},
    )
    hit = next(c for c in prior.candidates if c.target_law_id == "LAW-18-2004")
    assert hit.relation_type == RelationType.AMENDS
    hit = next(c for c in prior.candidates if c.target_law_id == "LEG-DECREE-28-2015")
    assert hit.relation_type == RelationType.REFERS_TO

    agent = extract_relation_candidates(
        source_law_id="LEG-DECREE-42-2012",
        title_ar="المرسوم التشريعي 42 لعام 2012",
        body="يلغى المرسوم التشريعي رقم 8 لعام 1980 وتعديلاته بالقانون رقم 40 لعام 1981.",
        known_ids={"LEG-DECREE-42-2012", "LEG-DECREE-8-1980", "LAW-40-1981"},
    )
    hit = next(c for c in agent.candidates if c.target_law_id == "LEG-DECREE-8-1980")
    assert hit.relation_type == RelationType.REPEALS
    hit = next(c for c in agent.candidates if c.target_law_id == "LAW-40-1981")
    assert hit.relation_type == RelationType.REFERS_TO

    revived = extract_relation_candidates(
        source_law_id="LAW-25-2012",
        title_ar=(
            "القانون 25 لعام 2012 إنهاء العمل بالمرسوم التشريعي 15 لعام 2011 "
            "وإعادة العمل بالمرسوم التشريعي 190 لعام 1970"
        ),
        body="ينشر هذا القانون.",
        known_ids={"LAW-25-2012", "LEG-DECREE-15-2011", "LEG-DECREE-190-1970"},
    )
    hit = next(c for c in revived.candidates if c.target_law_id == "LEG-DECREE-15-2011")
    assert hit.relation_type == RelationType.REPEALS
    hit = next(c for c in revived.candidates if c.target_law_id == "LEG-DECREE-190-1970")
    assert hit.relation_type == RelationType.REFERS_TO


def test_implementing_instructions_title_is_not_treated_as_appendix() -> None:
    raw = """
نافذ
القرار 12102 لعام 2011
التعليمات التنفيذية للمرسوم التشريعي 27 لعام 2011
الفصل الأول
تعاريف
يكون للكلمات والعبارات الواردة في هذا القرار المعاني المخصصة لها.
المادة 27
ينشر هذا القرار في الجريدة الرسمية.
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "الفصل الأول" in cleaned.body
    assert "ينشر هذا القرار" in cleaned.body

    raw_with_preamble = """
نافذ
الجريدة الرسمية
وزارة المالية
القرارات
القرار 12102 لعام 2011
التعليمات التنفيذية للمرسوم التشريعي 27 لعام 2011
الفصل الأول
تعاريف
المادة 1
يكون للكلمات والعبارات الواردة في هذا القرار المعاني المخصصة لها.
"""
    cleaned = clean_extracted_text(raw_with_preamble, source_kind="parliament")
    assert "الفصل الأول" in cleaned.body
    assert "المعاني المخصصة لها" in cleaned.body


def test_wrapped_instructions_citation_is_not_cut_as_appendix() -> None:
    raw = """
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 4
تتخذ بحقها العقوبات المنصوص عليها بالمادة 101 من
التعليمات التنفيذية للمرسوم التشريعي رقم 55 لعام 2004.
المادة 5
تلغى أحكام المادة 3 من المرسوم التشريعي رقم 35.
المادة 6
ينشر هذا المرسوم.
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "المادة 5" in cleaned.body
    assert "ينشر هذا المرسوم" in cleaned.body


def test_trailing_instructions_appendix_is_dropped() -> None:
    raw = """
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 1
ينشر هذا القانون في الجريدة الرسمية.
رئيس الجمهورية
بشار الأسد
تم التدقيق والتصحيح من قبل المحامي ناهل المصري
التعليمات التنفيذية للقانون 11 لعام 2008
المادة 1
عند إشغال غير السوري عقارا يجب إعلام الوحدة الشرطية.
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "ينشر هذا القانون" in cleaned.body
    assert "إشغال غير السوري" not in cleaned.body
    assert "المحامي ناهل المصري" not in cleaned.body

    raw_decision = """
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 1
ينشر هذا المرسوم التشريعي في الجريدة الرسمية.
رئيس الجمهورية
بشار الأسد
قرار رقم 105 ن
التعليمات التنفيذية لمرسوم إعمار العرصات
المادة 1
يتم إفراز العقار بناء على طلب المرخص له.
اقرأ أيضاً
القانون 10 لعام 2006 تعديل القانون 6 لعام 2001
"""
    cleaned = clean_extracted_text(raw_decision, source_kind="parliament")
    assert "ينشر هذا المرسوم التشريعي" in cleaned.body
    assert "إفراز العقار" not in cleaned.body
    assert "اقرأ أيضا" not in cleaned.body

    raw_attached = """
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 1
ينشر هذا المرسوم التشريعي في الجريدة الرسمية.
رئيس الجمهورية
بشار الأسد
القرار 12102 لعام 2011 التعليمات التنفيذية للمرسوم التشريعي 27 لعام 2011
قوانين مرتبطة
المرسوم التشريعي 33 لعام 2005
"""
    cleaned = clean_extracted_text(raw_attached, source_kind="parliament")
    assert "ينشر هذا المرسوم التشريعي" in cleaned.body
    assert "12102" not in cleaned.body
    assert "قوانين مرتبطة" not in cleaned.body


def test_comment_form_does_not_drop_following_signature() -> None:
    raw = """
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 1
ينشر هذا المرسوم التشريعي في الجريدة الرسمية.
وزير المالية والتموين
والاقتصاد
التعليقات:
إرسال تعليق:
الاسم الكامل:
البريد الإلكتروني:
عزة النص
وزير المالية والتموين
نعمان أزهري
عدد المشاهدات: 12
شروط الاستخدام
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "عزة النص" in cleaned.body
    assert "نعمان أزهري" in cleaned.body
    assert "إرسال تعليق" not in cleaned.body
    assert "التعليقات" not in cleaned.body


def test_comment_form_is_not_kept_as_law_text() -> None:
    raw = """
القانون 2 لعام 2007
قانون خزانة تقاعد المهندسين الزراعيين
إرسال تعليق:
الاسم الكامل:
البريد الإلكتروني:
البلد :سوريا
التعليقات:
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "إرسال تعليق" not in cleaned.body
    assert "الاسم الكامل" not in cleaned.body


def test_footer_marker_inside_law_text_is_kept() -> None:
    raw = """
مرسوم تشريعي رقم /50/ للعام 1964
التاريخ-ميلادي: 1964-08-25
نافذ
رئيس الجمهورية
يرسم ما يلي:
المادة 1
تحدد شروط الاستخدام وأصوله وفقا لتعليمات تصدرها وزارة الخارجية.
المادة 2
ينشر هذا المرسوم.
عدد المشاهدات: 12
شروط الاستخدام
"""
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    assert "تحدد شروط الاستخدام وأصوله" in cleaned.body
    assert "عدد المشاهدات" not in cleaned.body


def test_jard_decision_page_prefers_archived_text_and_signing_date() -> None:
    from law_service.ingest.jard import classify_from_archived_text, parse_decision_page

    html = """
    <html><body>
    <p>تاريخ النشر: 2026-12-21</p>
    <h2>النص المؤرشف الكامل</h2>
    <p>المرسوم رقم (248) لعام 2026</p>
    <p>المادة (1): يعين رئيساً لهيئة التخطيط والإحصاء.</p>
    <p>دمشق 15 كانون الأول 2026 م.</p>
    <p>© 2026 جَرد</p>
    <script>مرسوم تشريعي رقم 29</script>
    </body></html>
    """
    cand = classify_from_archived_text(
        parse_decision_page("https://jard.chat/decisions/presidential-decree-248-2026", html)
    )
    assert cand.law_id == "PRES-DEC-248-2026"
    assert cand.signing_date == "2026-12-15"
    assert "المادة" in cand.archived_text
    assert "تشريعي رقم 29" not in cand.archived_text


def test_demo_ids_are_listed_for_canonical_exclusion() -> None:
    assert "LAW-24-2010" in DEMO_LAW_IDS
    assert "CONST-2012" in DEMO_LAW_IDS
    assert len(DEMO_LAW_IDS) == 14


def test_pdftotext_is_required() -> None:
    try:
        path = require_pdftotext()
    except MissingPdfToTextError:
        pytest.skip("pdftotext is not installed")
    assert path


@pytest.mark.skipif(not DECREE_107_PDF.is_file(), reason="local Decree 107 PDF is not present")
def test_live_decree_107_extract_date_and_articles() -> None:
    from law_service.ingest.extract import extract_source_text

    raw = extract_source_text(DECREE_107_PDF)
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    parsed = parse_gregorian_date(metadata_text=cleaned.metadata_text, year_hint=2011)
    split = split_articles(cleaned.body)
    assert parsed.value == date(2011, 8, 23)
    assert "الإدارة" in cleaned.body
    assert "خلال" in cleaned.body
    assert "خالل" not in cleaned.body
    assert len(cleaned.body) > 20000
    assert split.unsplit is False
    numbers = {num for num, _ in split.articles}
    assert "1" in numbers
    assert {"62", "133"} <= numbers
    assert len(split.articles) > 10
    art61 = dict(split.articles).get("61", "")
    assert "الواردة في" in art61
    assert len(art61) > 80
    from law_service.ingest.pipeline import prepare_source

    prepared, skip = prepare_source(DECREE_107_PDF, source_tag="syrian_law_1920_2024")
    assert skip is None and prepared is not None
    prepared_numbers = {num for num, _ in prepared.articles}
    assert {"62", "89", "90", "133"} <= prepared_numbers
    assert prepared.effective_from == date(2011, 10, 1)
    assert "start_date:in_force" in prepared.keywords
    notes = dict(prepared.article_notes)
    assert "houmsilaw.com" in notes["89"]
    assert "houmsilaw.com" in notes["90"]
    assert any(k.startswith("source_sha256:") for k in prepared.keywords)
    assert any(k.startswith("source_file:") for k in prepared.keywords)


@pytest.mark.skipif(not LAW_11_PDF.is_file(), reason="local Law 11/2015 PDF is not present")
def test_live_law_11_identity_and_amendment() -> None:
    from law_service.ingest.extract import extract_source_text

    raw = extract_source_text(LAW_11_PDF)
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    ident = resolve_identity(LAW_11_PDF, cleaned.metadata_text)
    parsed = parse_gregorian_date(metadata_text=cleaned.metadata_text, year_hint=2015)
    assert ident is not None and ident.law_id == "LAW-11-2015"
    assert parsed.value == date(2015, 7, 26)
    scan = extract_relation_candidates(
        source_law_id="LAW-11-2015",
        title_ar=LAW_11_PDF.stem,
        body=cleaned.body,
        known_ids={"LAW-11-2015", "LEG-DECREE-107-2011"},
    )
    hit = next(c for c in scan.candidates if c.target_law_id == "LEG-DECREE-107-2011")
    assert hit.relation_type == RelationType.AMENDS


@pytest.mark.skipif(not CIVIL_CODE_PDF.is_file(), reason="local Civil Code PDF is not present")
def test_live_civil_code_page_identity() -> None:
    from law_service.ingest.extract import extract_source_text

    raw = extract_source_text(CIVIL_CODE_PDF)
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    ident = resolve_identity(CIVIL_CODE_PDF, cleaned.metadata_text)
    split = split_articles(cleaned.body)
    assert ident is not None and ident.law_id == "LEG-DECREE-84-1949"
    assert len(split.articles) > 100


@pytest.mark.skipif(not LAW_24_PDF.is_file(), reason="local Law 24/2003 PDF is not present")
def test_live_law_24_repairs_font_and_splits_articles() -> None:
    from law_service.ingest.extract import extract_source_text

    raw = extract_source_text(LAW_24_PDF)
    cleaned = clean_extracted_text(raw, source_kind="parliament")
    split = split_articles(cleaned.body)
    assert "املادة" not in cleaned.body
    assert "المادة" in cleaned.body
    assert split.unsplit is False
    assert len(split.articles) > 10


@pytest.mark.skipif(not LAW_31_PDF.is_file(), reason="local Law 31/2006 PDF is not present")
def test_live_law_31_is_stored_unsplit() -> None:
    from law_service.ingest.pipeline import prepare_source

    prepared, skip = prepare_source(LAW_31_PDF, source_tag="syrian_law_1920_2024")
    assert skip is None and prepared is not None
    assert prepared.unsplit is True
    assert prepared.articles[0][0] == "unsplit"
    assert "unsplit" in prepared.keywords


@pytest.mark.skipif(not LINK_ONLY_PDF.is_file(), reason="local link-only PDF is not present")
def test_download_stub_is_marked_missing_body() -> None:
    from law_service.ingest.pipeline import _is_missing_body

    body = (
        "القانون 51 لعام 2004\n"
        "نظام العقود للجهات العامة مع التعليمات التنفيذية\n"
        "يرجى تحميل الملف الى جهازك باستخدام الرابط الملف بصيغة pdf"
    )
    assert _is_missing_body(body)


@pytest.mark.skipif(not LINK_ONLY_PDF.is_file(), reason="local link-only PDF is not present")
def test_live_link_only_law_is_marked_missing_body() -> None:
    from law_service.ingest.pipeline import prepare_source

    prepared, skip = prepare_source(LINK_ONLY_PDF, source_tag="syrian_law_1920_2024")
    assert skip is None and prepared is not None
    assert "missing_body" in prepared.keywords
    assert any(k.startswith("scan_url:http") and k.endswith(".tif") for k in prepared.keywords)


@pytest.mark.skipif(not MARSOUM_TXT.is_file(), reason="local Marsoum text fixture is not present")
def test_live_marsoum_text_headers() -> None:
    from law_service.ingest.extract import extract_source_text

    raw = extract_source_text(MARSOUM_TXT)
    cleaned = clean_extracted_text(raw, source_kind="marsoum")
    ident = resolve_identity(MARSOUM_TXT, cleaned.metadata_text + "\n" + MARSOUM_TXT.name)
    parsed = parse_gregorian_date(
        metadata_text=cleaned.metadata_text,
        marsoum_headers=cleaned.marsoum_headers,
        path=MARSOUM_TXT,
        year_hint=2026,
        body=cleaned.body,
    )
    split = split_articles(cleaned.body)
    assert cleaned.marsoum_headers.get("date") == "2026-03-18"
    assert parsed.precision == "day"
    assert ident is not None and ident.law_id == "PRES-DEC-69-2026"
    assert split.unsplit is False

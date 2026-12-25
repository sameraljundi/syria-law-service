"""Links between laws: a repeal of a part is not a repeal of the law."""
from __future__ import annotations

import pytest

from law_service.domain import RelationType
from law_service.ingest.law_names import LawNames
from law_service.ingest.relation_grammar import article_numbers
from law_service.ingest.relations import extract_relation_candidates

AMENDS, REPEALS = RelationType.AMENDS, RelationType.REPEALS
REFERS, SUPERSEDES = RelationType.REFERS_TO, RelationType.SUPERSEDES


def _links(body: str, *targets: str, title: str = "", source: str = "LAW-1-2025", names=None):
    scan = extract_relation_candidates(
        source_law_id=source,
        title_ar=title,
        body=body,
        known_ids={source, *targets},
        names=LawNames(names) if names else None,
    )
    return {c.target_law_id: (c.relation_type, c.target_articles) for c in scan.candidates}


@pytest.mark.parametrize(
    ("body", "target", "articles"),
    [
        (
            "تلغى أحكام المادتين 74 و 75 من قانون العمل الصادر بقرار بالقانون رقم 91 لسنة 1959 والأحكام المخالفة.",
            "LAW-91-1959",
            ("74", "75"),
        ),
        ("تلغى المادة الرابعة من القانون رقم / 2 /لعام . 1982", "LAW-2-1982", ("4",)),
        (
            "تلغى أحكام البندين 6 /و / 7من الجدول رقم / 2 /الملحق بالمرسوم التشريعي رقم /44 /لعام 2005 المتضمن رسم الطابع .",
            "LEG-DECREE-44-2005",
            (),
        ),
        (
            "ينهى العمل بالإعفاء من الرسوم الجمركية المنصوص عليها بالقانون رقم 10لعام 1991وتعديلاته",
            "LAW-10-1991",
            (),
        ),
        (
            "ينهى العمل بأحكام ينالمادت ( ) 9 - 8من القانون رقم  /12/لعام  2012م.",
            "LAW-12-2012",
            ("8", "9"),
        ),
        ("تلغي الرسوم الواردة في المادة /4/ من المرسوم التشريعي رقم /18/ لعام 2010،", "LEG-DECREE-18-2010", ("4",)),
        (
            "تلغى عبارة \"وزير الاقتصاد\" أينما وردت في القانون رقم 23لعام 2002ويستعاض عنها بعبارة أخرى",
            "LAW-23-2002",
            (),
        ),
        ("تلغي كل النصوص المخالفة في القانون رقم 31 لعام 2006.", "LAW-31-2006", ()),
        ("وتطوى الفقرة 2 من المادة 24 من القانون رقم 27 لعام 2009.", "LAW-27-2009", ("24",)),
    ],
)
def test_repeal_of_a_part_is_an_amendment(body: str, target: str, articles: tuple[str, ...]) -> None:
    assert _links(body, target)[target] == (AMENDS, articles)


def test_article_ranges_are_written_out() -> None:
    links = _links(
        "تلغى المواد من 506إلى 534من قانون أصول المحاكمات الصادر بالمرسوم التشريعي رقم 84لعام 1953وتعديلاته.",
        "LEG-DECREE-84-1953",
    )
    assert links["LEG-DECREE-84-1953"] == (AMENDS, tuple(str(n) for n in range(506, 535)))
    links = _links("تلغى المواد من 57 – 49من المرسوم التشريعي رقم 47لعام 1946بشأن الرسوم", "LEG-DECREE-47-1946")
    assert links["LEG-DECREE-47-1946"][1] == tuple(str(n) for n in range(49, 58))


def test_repeal_of_the_law_itself_carries_no_articles() -> None:
    body = (
        "المادة 11\nكل نص آخر.\nالمادة ()12 يصدر الوزير التعليمات.\n"
        "المادة ()13\nينهى العمل بأحكام القانون رقم 67 لعام 2006 وتعديله بالمرسوم التشريعي رقم 27 لعام 2010."
    )
    links = _links(body, "LAW-67-2006", "LEG-DECREE-27-2010")
    assert links["LAW-67-2006"] == (REPEALS, ())
    assert links["LEG-DECREE-27-2010"][0] == REFERS


@pytest.mark.parametrize(
    ("body", "target"),
    [
        (
            "يلغى الترخيص الممنوح للوسيلة استناداً لقانون الإعلام الصادر بالمرسوم التشريعي /108/لعام 2011",
            "LEG-DECREE-108-2011",
        ),
        ("يلغى الترخيص أصولا بناء على أحكام القانون رقم /2/ لعام 2009", "LAW-2-2009"),
        (
            "يلغى المرسوم التشريعي رقم /106/تاريخ 2011-8-22ويطبق القانون رقم /17/لعام 2008على مركز الباسل",
            "LAW-17-2008",
        ),
        (
            "تلغى الأحكام الخاصة بمكتب القطع ،وتنتقل كافة مهامه المذكورة في المرسوم التشريعي رقم 208لعام 1952إلى المصرف",
            "LEG-DECREE-208-1952",
        ),
        (
            "تحل الهيئة المحدثة بموجب أحكام هذا القانون محل الهيئة المحدثة بموجب المرسوم التشريعي رقم 9 لعام 2007",
            "LEG-DECREE-9-2007",
        ),
        (
            "ينهى العمل بالقانون رقم 21 لعام 1986 المتضمن تعديل المادة 790 من القانون المدني الصادر بالمرسوم التشريعي رقم 84 لعام 1949",
            "LEG-DECREE-84-1949",
        ),
        (
            "يضاف التعويض المعيشي الممنوح بموجب أحكام المرسوم التشريعي رقم 7 لعام 2015 إلى الرواتب المقطوعة",
            "LEG-DECREE-7-2015",
        ),
        (
            "تضاف نسبة 50% إلى رواتب العسكريين المشمولين بأحكام قانون الخدمة العسكرية الصادر بالمرسوم التشريعي رقم 18 لعام 2003",
            "LEG-DECREE-18-2003",
        ),
        (
            "تعدل المادة 31 من المرسوم التشريعي رقم 30 لعام 2007 المعدلة بالقانون رقم 36 لعام 2009 والمرسوم التشريعي رقم 94 لعام 2011 ليصبح",
            "LEG-DECREE-94-2011",
        ),
    ],
)
def test_law_that_is_only_cited_is_a_reference(body: str, target: str) -> None:
    assert _links(body, target)[target][0] == REFERS


def test_repeal_list_reaches_every_item() -> None:
    body = (
        "ينهى العمل بأحكام النصوص التشريعية التالية بدءاً من تاريخ نفاذ هذا المرسوم التشريعي:\n"
        "-1 القانون رقم 178 تاريخ .26/5/1945\n-2 القانون رقم 254 تاريخ .19/2/1959\n"
        "-3 قانون المطبوعات الصادر بالمرسوم التشريعي رقم 50 لعام .2001\n"
        "-4 المادة 3 من المرسوم التشريعي رقم 56 تاريخ .2004-1-6"
    )
    links = _links(
        body, "LAW-178-1945", "LAW-254-1959", "LEG-DECREE-50-2001", "LEG-DECREE-56-2004"
    )
    assert links["LAW-178-1945"][0] == REPEALS
    assert links["LAW-254-1959"][0] == REPEALS
    assert links["LEG-DECREE-50-2001"][0] == REPEALS
    assert links["LEG-DECREE-56-2004"] == (AMENDS, ("3",))


def test_items_joined_by_and_are_read_one_by_one() -> None:
    body = (
        "تلغى المادة /14/من المرسوم التشريعي رقم /36/لعام 2001وتعديلاته بالمرسوم التشريعي رقم /47/لعام ،2007"
        "والفقرة (ز) من المادة /2/من القانون رقم /6/لعام 2006وتعديلاته ،والمرسوم التشريعي رقم /15/لعام ،2012"
        "والفقرة /8/من المادة /3/من المرسوم التشريعي رقم /47/لعام .2013"
    )
    links = _links(
        body,
        "LEG-DECREE-36-2001",
        "LEG-DECREE-47-2007",
        "LAW-6-2006",
        "LEG-DECREE-15-2012",
        "LEG-DECREE-47-2013",
    )
    assert links["LEG-DECREE-36-2001"] == (AMENDS, ("14",))
    assert links["LEG-DECREE-47-2007"][0] == REFERS
    assert links["LAW-6-2006"] == (AMENDS, ("2",))
    assert links["LEG-DECREE-15-2012"] == (REPEALS, ())
    assert links["LEG-DECREE-47-2013"] == (AMENDS, ("3",))


def test_law_that_takes_the_place_of_another_supersedes_it() -> None:
    links = _links("يحل هذا القانون محل القانون رقم 1 تاريخ 1975-01-31", "LAW-1-1975")
    assert links["LAW-1-1975"][0] == SUPERSEDES


def test_extension_changes_the_law_that_it_extends() -> None:
    links = _links("يمدد العمل بالمرسوم التشريعي رقم ( )28 تاريخ 2013-5-13 لسنة ثالثة.", "LEG-DECREE-28-2013")
    assert links["LEG-DECREE-28-2013"][0] == AMENDS


def test_law_cited_by_name_is_found_only_when_the_title_agrees() -> None:
    names = {
        "LAW-31-2004": "القانون 31 لعام 2004 قانون السير والمركبات",
        "LAW-30-2007": "القانون 30 لعام 2007 تعديل القانون 19 لعام 1979",
        "LEG-DECREE-30-2007": "المرسوم التشريعي 30 لعام 2007 قانون خدمة العلم",
        "LAW-1-2006": "القانون 1 لعام 2006 تسوية أوضاع البضائع المتروكة",
    }
    traffic = _links(
        "تعدل المادتان 96و 180من قانون السير والمركبات رقم 31لعام 2004وتعديلاته", *names, names=names
    )
    assert traffic == {"LAW-31-2004": (AMENDS, ("96", "180"))}
    service = _links("تعدل المادة 10 من قانون خدمة العلم رقم 30 لعام 2007", *names, names=names)
    assert service == {"LEG-DECREE-30-2007": (AMENDS, ("10",))}
    assert _links("وعلى أحكام قانون تنظيم الجامعات رقم 1 لعام 2006", *names, names=names) == {}


def test_no_law_changes_one_that_was_made_after_it() -> None:
    links = _links("تعدل المادة 4 من القانون رقم 9 لعام 2030", "LAW-9-2030")
    assert links["LAW-9-2030"][0] == REFERS


@pytest.mark.parametrize("verb", ["لا يلغى", "لا تعدل أحكام", "ولا يلغى"])
def test_negated_change_is_a_reference(verb: str) -> None:
    links = _links(f"المادة 1\n{verb} القانون رقم 1 لعام 2000.", "LAW-1-2000")
    assert links["LAW-1-2000"][0] is RelationType.REFERS_TO


def test_article_range_between_one_pair_of_slashes_is_read() -> None:
    assert article_numbers("المواد من /116 وحتي 127/ ") == tuple(str(n) for n in range(116, 128))

"""Unit tests for ai/recommendations/planning.py (term sequence and skill gaps).

Uses made-up audits and a stand-in connection (no real student data, no database).
Run from the repo root:
    python -m pytest tests/test_planning.py
"""

from datetime import date

import pytest

from ai.recommendations import planning
from ai.recommendations.planning import (
    build_sequence,
    build_skill_gaps,
    first_planned_term,
    level_needed,
    requirement_clauses,
    term_name,
)

CATALOG = "Undergraduate 2026-2027"


class FakeConn:
    """Answers each query by the first registered fragment its SQL contains."""

    def __init__(self, answers):
        self.answers = answers
        self.rows = []

    def execute(self, sql, _params=None):
        for fragment, rows in self.answers:
            if fragment in sql:
                self.rows = rows
                return self
        raise AssertionError(f"unexpected query: {sql[:80]}")

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


# ---- requirement text


def test_clauses_split_and_from_or():
    text = "ITSC 2214; and ITSC 3155, or ITIS 3300, or ITIS 3310; or permission of instructor."
    assert requirement_clauses(text) == [["ITSC 2214"], ["ITSC 3155", "ITIS 3300", "ITIS 3310"]]


def test_grade_wording_and_permission_are_not_alternatives():
    assert requirement_clauses("ITSC 2214 with grade of C or above") == [["ITSC 2214"]]
    assert requirement_clauses("ITSC 1213 or permission of department.") == [["ITSC 1213"]]


def test_bare_numbers_take_the_previous_subject():
    assert requirement_clauses("MATH 1241 and 1242") == [["MATH 1241"], ["MATH 1242"]]
    assert requirement_clauses("") == [] and requirement_clauses(None) == []


# ---- terms


def test_plan_starts_after_the_latest_registered_term():
    audit = {"audit_date": "10/26/2026", "courses_preregistered": [{"code": "X", "term": "Spring 2027"}]}
    assert term_name(first_planned_term(audit, include_summer=True)) == "Summer 2027"
    assert term_name(first_planned_term(audit, include_summer=False)) == "Fall 2027"


def test_plan_without_audit_date_uses_today():
    assert term_name(first_planned_term({}, True, today=date(2026, 11, 30))) == "Spring 2027"
    assert term_name(first_planned_term({}, True, today=date(2027, 3, 1))) == "Summer 2027"
    assert term_name(first_planned_term({}, False, today=date(2027, 3, 1))) == "Fall 2027"


# ---- sequence


def course(code, credits=3, prerequisite=None, corequisite=None, pre_or_co=None):
    return (code, f"Title {code}", credits, credits, str(credits), prerequisite, corequisite, pre_or_co)


AUDIT = {
    "level": "Undergraduate",
    "audit_date": "10/26/2026",
    "courses_completed": [{"code": "ITSC 1213"}, {"code": "ITSC 2214"}],
    "courses_in_progress": [],
    "courses_preregistered": [],
    "courses_not_taken": [{"block": "Major", "course_codes": ["ITSC 4155", "ITSC 3155", "ITSC 3160", "ITSC 3688"]}],
}


def sequence(rows, codes, credits=6, include_summer=False, priority="Finish sooner", audit=AUDIT, gaps=frozenset()):
    conn = FakeConn([("FROM courses", rows)])
    return build_sequence(conn, audit, CATALOG, codes, credits, include_summer, priority, gap_courses=gaps)


def test_course_waits_for_a_planned_prerequisite():
    rows = [course("ITSC 4155", prerequisite="ITSC 2214; and ITSC 3155, or ITIS 3300; or permission of instructor."),
            course("ITSC 3155", prerequisite="ITSC 2214 with grade of C or above")]
    result = sequence(rows, ["ITSC 4155", "ITSC 3155"])
    assert [t["term"] for t in result["terms"]] == ["Spring 2027", "Fall 2027"]
    assert [c["code"] for c in result["terms"][0]["courses"]] == ["ITSC 3155"]
    assert result["terms"][1]["courses"][0] == {
        "code": "ITSC 4155", "title": "Title ITSC 4155", "credits": 3, "credit_label": "3", "after": ["ITSC 3155"],
        "satisfied_by": ["ITSC 2214"]}
    assert result["checks"] == []


def test_terms_respect_the_credit_cap_and_skip_summer():
    rows = [course(c) for c in ("ITSC 3155", "ITSC 3160", "ITSC 3688")]
    result = sequence(rows, ["ITSC 3155", "ITSC 3160", "ITSC 3688"], credits=6)
    assert [(t["term"], t["credits"]) for t in result["terms"]] == [("Spring 2027", 6), ("Fall 2027", 3)]
    assert result["summer_limit"] is None


def test_summer_is_capped_lower():
    rows = [course(c) for c in ("A 1001", "A 1002", "A 1003", "A 1004", "A 1005")]
    result = sequence(rows, ["A 1001", "A 1002", "A 1003", "A 1004", "A 1005"], credits=12, include_summer=True,
                      audit={**AUDIT, "audit_date": "02/01/2027"})
    assert [(t["term"], t["credits"]) for t in result["terms"]] == [("Summer 2027", 9), ("Fall 2027", 6)]
    assert result["summer_limit"] == 9


def test_unmet_prerequisite_outside_the_plan_is_flagged():
    rows = [course("ITSC 4155", prerequisite="ITSC 3155, or ITIS 3300"), course("ITSC 3160", prerequisite="ITSC 1213")]
    result = sequence(rows, ["ITSC 4155", "ITSC 3160"])
    assert result["checks"] == [{"code": "ITSC 4155", "needs": [["ITSC 3155", "ITIS 3300"]]}]


def test_one_done_alternative_is_enough():
    rows = [course("ITSC 4155", prerequisite="ITIS 3300 or ITSC 2214")]
    assert sequence(rows, ["ITSC 4155"])["checks"] == []


def test_corequisite_may_share_the_term():
    rows = [course("PHYS 2101", corequisite="PHYS 2101L"), course("PHYS 2101L", credits=1)]
    result = sequence(rows, ["PHYS 2101", "PHYS 2101L"], credits=6)
    assert [c["code"] for c in result["terms"][0]["courses"]] == ["PHYS 2101", "PHYS 2101L"]


def test_finish_sooner_puts_unlocking_courses_first():
    rows = [course("BBBB 2000"), course("AAAA 1000"), course("CCCC 3000", prerequisite="AAAA 1000")]
    sooner = sequence(rows, ["BBBB 2000", "AAAA 1000", "CCCC 3000"], credits=3)
    fit = sequence(rows, ["BBBB 2000", "AAAA 1000", "CCCC 3000"], credits=3, priority="Close skill gaps")
    assert [t["courses"][0]["code"] for t in sooner["terms"]] == ["AAAA 1000", "BBBB 2000", "CCCC 3000"]
    assert [t["courses"][0]["code"] for t in fit["terms"]] == ["BBBB 2000", "AAAA 1000", "CCCC 3000"]
    gaps = sequence(rows, ["BBBB 2000", "AAAA 1000", "CCCC 3000"], credits=3, priority="Close skill gaps",
                    gaps=frozenset({"AAAA 1000"}))
    assert [t["courses"][0]["code"] for t in gaps["terms"]] == ["AAAA 1000", "BBBB 2000", "CCCC 3000"]


def test_a_prerequisite_loop_still_places_every_course():
    rows = [course("AAAA 1000", prerequisite="BBBB 1000"), course("BBBB 1000", prerequisite="AAAA 1000")]
    result = sequence(rows, ["AAAA 1000", "BBBB 1000"], credits=3)
    assert sorted(c["code"] for t in result["terms"] for c in t["courses"]) == ["AAAA 1000", "BBBB 1000"]
    assert result["unscheduled"] == []


def test_satisfied_by_lists_every_taken_course_meeting_a_clause():
    audit = {**AUDIT, "courses_in_progress": [{"code": "MATH 1120"}], "courses_preregistered": [{"code": "PHYS 2101L"}]}
    rows = [course("STAT 3110", prerequisite="MATH 1241 or MATH 1120 or ITSC 1213; and ITSC 9000",
                   corequisite="PHYS 2101L")]
    placed = sequence(rows, ["STAT 3110"], audit=audit)["terms"][0]["courses"][0]
    # Both taken alternatives of the "or" clause, the registered corequisite, nothing untaken.
    assert placed["satisfied_by"] == ["MATH 1120", "ITSC 1213", "PHYS 2101L"]


def test_codes_missing_from_the_catalog_are_reported():
    result = sequence([course("ITSC 3160")], ["ITSC 3160", "ITSC 9999"])
    assert result["not_in_catalog"] == ["ITSC 9999"]


# ---- skill gaps


def test_levels_map_to_course_counts():
    assert level_needed(None) == ("Basic", 1)
    assert level_needed(2.9) == ("Basic", 1)
    assert level_needed(3.6) == ("Intermediate", 2)
    assert level_needed(5.2) == ("Advanced", 3)


def gaps_conn(coverage, options, fit=(), syllabus=("ITSC 1212",)):
    return FakeConn([
        ("FROM occupations", [("15-1252.00", "Software Developers")]),
        ("occupation_transferable_skills", [
            ("15-1252.00", "Programming", "skill", 4.5, 5.0),        # Advanced: 3 courses
            ("15-1252.00", "Writing", "skill", 3.5, 3.6),            # Intermediate: 2 courses
            ("15-1252.00", "Mathematics", "knowledge", 3.2, 2.0),    # Basic: 1 course
            ("15-1252.00", "Negotiation", "skill", 2.0, 2.0),        # not important enough
        ]),
        ("FROM course_career_scores", list(fit)),
        ("SELECT DISTINCT course_code", [(code,) for code in syllabus]),
        ("AND course_code = ANY", coverage),
        ("GROUP BY career_term, course_code", options),
        ("SELECT code, title FROM courses", [("ITSC 3155", "Software Engineering"), ("COMM 2101", "Speaking")]),
    ])


GAP_AUDIT = {
    "level": "Undergraduate",
    "courses_completed": [{"code": "ITSC 1212"}, {"code": "MATH 1241"}],
    "courses_in_progress": [],
    "courses_preregistered": [],
    "courses_not_taken": [{"block": "Major", "course_codes": ["ITSC 3155", "ITSC 3160"]}],
}


@pytest.fixture(autouse=True)
def published(monkeypatch):
    monkeypatch.setattr(planning, "publication_current", lambda conn: True)


def test_gaps_count_covering_courses_and_point_to_a_recommended_course():
    conn = gaps_conn(
        coverage=[("Programming", "ITSC 1212", 0.9, "program flow", 0.8),
                  ("Mathematics", "ITSC 1212", 0.8, "math", 0.9)],
        options=[("Programming", "ITSC 3155", 0.7, "software design", 0.75),
                 ("Writing", "COMM 2101", 0.9, "writing", 0.9)],
        fit=[("COMM 2101", 4.2)],
    )
    result = build_skill_gaps(conn, GAP_AUDIT, CATALOG, ["15-1252.00"], ["ITSC 3155"])
    by_skill = {g["skill"]: g for g in result["gaps"]}
    assert set(by_skill) == {"Programming", "Writing"}  # Mathematics is covered; Negotiation unimportant
    assert result["skills_considered"] == 3 and result["skills_covered"] == 1
    programming = by_skill["Programming"]
    assert (programming["current"], programming["target"], programming["covered_by"]) == ("Introduced", "Advanced", ["ITSC 1212"])
    assert programming["course"] == {"code": "ITSC 3155", "source": "recommended", "concept": "software design",
                                     "title": "Software Engineering"}
    assert by_skill["Writing"]["course"]["source"] == "elective"
    assert result["courses_without_syllabus"] == ["MATH 1241"]
    # Largest importance-weighted shortfall first: Writing has none of its 2, Programming 1 of 3.
    assert [g["skill"] for g in result["gaps"]] == ["Writing", "Programming"]


def test_weak_or_poorly_fitting_electives_are_not_suggested():
    conn = gaps_conn(coverage=[], options=[("Writing", "COMM 2101", 0.9, "writing", 0.9)], fit=[("COMM 2101", 2.0)])
    result = build_skill_gaps(conn, GAP_AUDIT, CATALOG, ["15-1252.00"], ["ITSC 3155"])
    assert {g["skill"]: g["course"] for g in result["gaps"]}["Writing"] is None


def test_gaps_unavailable_until_evidence_is_published(monkeypatch):
    monkeypatch.setattr(planning, "publication_current", lambda conn: False)
    result = build_skill_gaps(FakeConn([]), GAP_AUDIT, CATALOG, ["15-1252.00"], [])
    assert result["available"] is False and result["gaps"] == []

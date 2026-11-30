"""Unit tests for ai/recommendations/degree_plan.py (degree-fit plans and skill groups).

Made-up rules, courses and skills; no database. Run from the repo root:
    python -m pytest tests/test_degree_plan.py
"""

from ai.recommendations.degree_plan import (
    Course,
    Need,
    audit_rules,
    credits_remaining,
    eligible_options,
    explain_plan,
    parse_rule,
    select_plan,
    skill_groups,
)

# ---- rules


def test_rules_read_amount_unit_and_options():
    rule = parse_rule("Major Elective", "3 Credits in ITSC 3688 or 4155 or ITIS 4@")
    assert (rule.amount, rule.unit) == (3, "credits")
    assert rule.bundles == (("ITSC 3688",), ("ITSC 4155",))
    assert rule.patterns == (("ITIS", "4"),)
    assert parse_rule("Lab", "1 Class in PHYS 2101 and 2101L").bundles == (("PHYS 2101", "PHYS 2101L"),)
    assert parse_rule("Stats", "2 Classes in STAT 2122 or 3110").unit == "classes"


def test_any_course_pools_and_excepts():
    rule = parse_rule("Free", "3 Credits in @ @ Except ITSC 1@ or MATH 1241")
    assert rule.patterns == (("@", ""),)
    assert rule.exclude_patterns == (("ITSC", "1"),) and rule.exclude_codes == {"MATH 1241"}
    catalog = {"ITSC 1212", "ITSC 3155", "MATH 1241", "MATH 2164", "STAT 2122"}
    assert eligible_options(rule, catalog, taken={"STAT 2122"}) == [("ITSC 3155",), ("MATH 2164",)]


def test_qualifiers_are_ignored_and_unreadable_text_is_reported():
    assert parse_rule("B", "3 Credits in ITSC 3@ with a grade of C or better").patterns == (("ITSC", "3"),)
    assert parse_rule("B", "Complete the capstone") is None
    rules, unreadable = audit_rules({"courses_not_taken": [
        {"block": "Core", "text": "1 Class in ITSC 3155", "course_codes": ["ITSC 3155"]},
        {"block": "Capstone", "text": "Capstone approval", "course_codes": []},
    ]})
    assert [r.block for r in rules] == ["Core"]
    assert unreadable == [{"block": "Capstone", "text": "Capstone approval"}]


def test_credits_remaining():
    assert credits_remaining({"credits_required": 120, "credits_applied": 64}) == 56
    assert credits_remaining({"credits_required": 120, "credits_applied": 130}) == 0


# ---- selection

SKILLS = {
    "Programming": Need(weight=0.9, needed=2),
    "Writing": Need(weight=0.6, needed=1),
    "Statistics": Need(weight=0.5, needed=1),
}


def course(code, credits=3, covers=(), rating=0.0, prereqs=()):
    return Course(code=code, title=f"Title {code}", credits=credits, rating=rating,
                  coverage={s: (0.9, s.lower()) for s in covers}, prereqs=[list(c) for c in prereqs])


def catalog(*courses):
    return {c.code: c for c in courses}


def plan(rules, courses, budget=30, have=None, taken=frozenset()):
    return select_plan(rules, courses, set(taken), SKILLS, have or {}, budget)


def codes(result, reason=None):
    return [p["code"] for p in result["picks"] if reason is None or p["reason"] == reason]


def test_single_course_rules_are_required():
    courses = catalog(course("ITSC 3155"))
    result = plan([parse_rule("SE", "1 Class in ITSC 3155")], courses)
    assert result["picks"][0] == {"code": "ITSC 3155", "credits": 3, "reason": "required", "rule": "SE", "closes": []}


def test_choices_go_to_skill_gain_not_rating():
    courses = catalog(course("ITSC 3688", rating=4.9), course("ITSC 4155", covers=["Programming"], rating=1.0))
    result = plan([parse_rule("Major Elective", "3 Credits in ITSC 3688 or ITSC 4155")], courses)
    assert codes(result, "rule") == ["ITSC 4155"]
    assert result["picks"][0]["closes"] == ["Programming"]


def test_rating_breaks_ties():
    courses = catalog(course("ITSC 3688", rating=2.0), course("ITSC 4155", rating=3.0))
    result = plan([parse_rule("E", "1 Class in ITSC 3688 or ITSC 4155")], courses)
    assert codes(result) == ["ITSC 4155"]


def test_pools_fill_their_credits_with_the_best_courses():
    courses = catalog(course("ITSC 4155", covers=["Programming"]), course("ITSC 4166", covers=["Programming"]),
                      course("ITSC 4180"), course("ITIS 3135", covers=["Programming", "Writing"]))
    result = plan([parse_rule("Major Elective", "6 Credits in ITSC 4@")], courses)
    assert sorted(codes(result, "rule")) == ["ITSC 4155", "ITSC 4166"]  # ITIS 3135 is not in the pool


def test_budget_limits_choices_and_free_electives_fill_only_while_they_close_gaps():
    courses = catalog(course("ITSC 3155"), course("ENGL 2116", covers=["Writing"]),
                      course("STAT 2122", covers=["Statistics"]), course("ARTH 1211"))
    result = plan([parse_rule("SE", "1 Class in ITSC 3155")], courses, budget=6)
    assert codes(result, "required") == ["ITSC 3155"]
    assert len(codes(result, "free_elective")) == 1  # 3 credits left: one gap-closing elective
    assert result["credits"] == {"remaining": 6, "planned": 6, "open": 0}
    roomy = plan([parse_rule("SE", "1 Class in ITSC 3155")], courses, budget=30)
    assert sorted(codes(roomy, "free_elective")) == ["ENGL 2116", "STAT 2122"]  # ARTH 1211 closes nothing
    assert roomy["credits"]["open"] == 21


def test_missing_prerequisites_are_pulled_in_or_the_option_skipped():
    courses = catalog(course("ITSC 4155", covers=["Programming"], prereqs=[["ITSC 3155"]]), course("ITSC 3155"),
                      course("ITSC 3688"))
    rule = parse_rule("E", "3 Credits in ITSC 4155 or ITSC 3688")
    result = plan([rule], courses, budget=12)
    assert codes(result) == ["ITSC 3155", "ITSC 4155"]
    assert result["picks"][0]["reason"] == "prerequisite" and result["picks"][0]["for"] == "ITSC 4155"
    # 4155 + its prerequisite cost 6 > 3 credits: the other option is taken instead.
    tight = plan([rule], courses, budget=3)
    assert codes(tight) == ["ITSC 3688"]
    # Already taken prerequisites cost nothing.
    assert codes(plan([rule], courses, budget=3, taken={"ITSC 3155"})) == ["ITSC 4155"]


def test_coverage_counts_toward_the_level_needed():
    courses = catalog(course("A 1000", covers=["Programming"]), course("B 1000", covers=["Programming"]),
                      course("C 1000", covers=["Programming"]))
    result = plan([parse_rule("E", "2 Classes in AAAA 1000 or BBBB 1000")], courses, have={"Programming": 2})
    # Programming already meets its level from taken courses: nothing to gain, nothing closed.
    assert all(not p["closes"] for p in result["picks"])


def test_rules_that_cannot_be_met_are_reported():
    result = plan([parse_rule("Cap", "1 Class in ITSC 4990")], catalog(course("ITSC 3155")))
    assert result["unfilled"][0] == {"block": "Cap", "text": "1 Class in ITSC 4990", "still": 1,
                                     "unit": "classes", "reason": "no eligible course in the catalog"}


def test_explain_plan_rebuilds_reasons_for_given_courses():
    courses = catalog(course("ITSC 3155"), course("ITSC 4155", covers=["Programming"], prereqs=[["ITSC 3155"]]),
                      course("ITSC 3688"), course("ENGL 2116", covers=["Writing"]))
    rules = [parse_rule("E", "3 Credits in ITSC 4155 or ITSC 3688")]
    out = explain_plan(["ITSC 3155", "ITSC 4155", "ENGL 2116"], rules, courses, set(), SKILLS, {}, 30)
    assert [(p["code"], p["reason"]) for p in out["picks"]] == [
        ("ITSC 3155", "prerequisite"), ("ITSC 4155", "rule"), ("ENGL 2116", "free_elective")]


# ---- skill groups


def test_skill_groups_split_missing_plan_and_taken_with_swaps():
    courses = catalog(
        course("ITSC 1212", covers=["Writing"]),  # taken
        course("ITSC 3688", covers=[]),  # picked for the rule, closes nothing
        course("ITSC 4155", covers=["Programming"]),  # picked
        course("ITIS 4166", covers=["Statistics"]),  # eligible alternative, not picked
    )
    rules = [parse_rule("Major Elective", "6 Credits in ITSC 3688 or ITSC 4155 or ITIS 4166")]
    picks = [
        {"code": "ITSC 4155", "credits": 3, "reason": "rule", "rule": "Major Elective", "closes": ["Programming"]},
        {"code": "ITSC 3688", "credits": 3, "reason": "rule", "rule": "Major Elective", "closes": []},
    ]
    meta = {name: {"skill": name, "kind": "skill", "importance": 4.0, "level": 3.0} for name in SKILLS}
    groups = skill_groups(picks, rules, courses, taken={"ITSC 1212"}, done=["ITSC 1212"], skills_meta=meta,
                          skills=SKILLS, open_credits=0)
    assert [g["skill"] for g in groups["already_covered"]] == ["Writing"]
    assert groups["already_covered"][0]["covered_by"] == ["ITSC 1212"]
    # Programming needs 2 courses: 1 from the plan is not enough.
    missing = {g["skill"]: g for g in groups["missing"]}
    assert set(missing) == {"Programming", "Statistics"}
    assert missing["Programming"]["planned_by"] == ["ITSC 4155"]
    assert missing["Statistics"]["swap"] == {"code": "ITIS 4166", "title": "Title ITIS 4166", "concept": "statistics",
                                             "replaces": "ITSC 3688", "rule": "Major Elective"}
    assert missing["Programming"]["swap"] is None  # no other eligible course covers it


def test_covered_by_plan_lists_the_plan_courses():
    courses = catalog(course("STAT 2122", covers=["Statistics"]))
    picks = [{"code": "STAT 2122", "credits": 3, "reason": "free_elective", "rule": None, "closes": ["Statistics"]}]
    meta = {name: {"skill": name, "kind": "skill", "importance": 3.0, "level": 2.0} for name in SKILLS}
    groups = skill_groups(picks, [], courses, set(), [], meta, SKILLS, 0)
    assert [(g["skill"], g["planned_by"]) for g in groups["covered_by_plan"]] == [("Statistics", ["STAT 2122"])]

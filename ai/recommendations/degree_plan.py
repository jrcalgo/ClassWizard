"""Degree-fit course plans that close a career's skill gaps.

A student's remaining DegreeWorks rules ("Still needed: 1 Class in ITSC 3155",
"3 Credits in ITSC 3688 or ITSC 4155", "6 Credits in ITSC 4@", "3 Credits in
@ @ Except ITSC 1@") decide which catalog courses are eligible. For one career
(or several together) the plan:

  1. takes every rule that leaves no choice ("required");
  2. fills the other rules greedily with the eligible course that newly covers
     the most important career skills per credit, career rating breaking ties;
  3. pulls in an untaken prerequisite when a pick needs one, counting its credits;
  4. spends leftover credits (credits required - credits applied) on free
     electives while a course still closes a gap.

A skill counts as covered once enough courses cover it for the O*NET level the
career needs (planning.level_needed). Coverage comes from the published Spark
evidence linking syllabus concepts to career skills.

Pure functions take plain data so they can be tested without a database;
load_inputs() reads that data in one pass. Nothing here is stored: plans are
rebuilt per request from the audit in Redis.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ai.recommendations.planning import (
    COVER_MIN_CONFIDENCE,
    COVER_MIN_SIMILARITY,
    MIN_IMPORTANCE,
    _TERMS_SQL,
    coverage_label,
    level_needed,
    requirement_clauses,
)
from ai.recommendations.ranking import satisfied_codes, taken_codes
from ai.recommendations.skill_evidence import publication_current

DEFAULT_CREDITS = 3
MAX_FREE_ELECTIVES = 40  # a guard, far above any real plan
EPS = 1e-9
# Skill gain is compared per credit, but a 1-credit course counts as 3 so labs
# and ensembles do not crowd out full courses.
MIN_COST = 3.0
# Free electives, any-subject pools ("@ @") and swaps into them only take
# courses that rate in the top 30% of the catalog for the career (Spark hybrid
# rating, 0-5), when ratings exist; otherwise any course that closes a gap
# would qualify, however unrelated to the career.
OPEN_MIN_RATING = 3.5
_LAB = re.compile(r"\d{4}L$")  # a lab section, taken with its lecture

# ---- requirement rules

_RULE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s+(Classes|Class|Credits|Credit)\s+in\s+(.+?)\s*$", re.IGNORECASE)
_EXCEPT = re.compile(r"\s+Except\s+", re.IGNORECASE)
# Qualifiers we do not model ("with a grade of C", "(SUBJ attribute)").
_TAIL = re.compile(r"\s+(?:with|which|that|in\s+the|taken)\b.*$|\s*\(.*$", re.IGNORECASE)
_OR = re.compile(r"\s+or\s+|\s*,\s*", re.IGNORECASE)
_AND = re.compile(r"\s+and\s+|\s*&\s*", re.IGNORECASE)
_ITEM = re.compile(r"^(?:([A-Z]{2,5}|@)\s+)?(\d{4}[A-Z]?|\d{0,3}@)$")


@dataclass(frozen=True)
class Rule:
    """One still-needed rule: an amount of classes or credits from its options."""

    block: str
    text: str
    amount: float
    unit: str  # "classes" or "credits"
    bundles: tuple[tuple[str, ...], ...] = ()  # exact codes; a bundle is taken together
    patterns: tuple[tuple[str, str], ...] = ()  # (subject or "@", number prefix)
    exclude_codes: frozenset[str] = frozenset()
    exclude_patterns: tuple[tuple[str, str], ...] = ()


def _items(text: str) -> tuple[list[tuple[str, ...]], list[tuple[str, str]]]:
    """'ITSC 3688 or 4155 or ITIS 4@' -> exact bundles and (subject, prefix) patterns."""
    bundles, patterns, subject = [], [], None
    for option in _OR.split(text.strip()):
        bundle = []
        for item in _AND.split(option.strip()):
            match = _ITEM.match(item.strip())
            if match is None:
                continue
            subject = match.group(1) or subject
            number = match.group(2)
            if subject is None:
                continue
            if subject == "@" or number.endswith("@"):
                patterns.append((subject, number.rstrip("@")))
            else:
                bundle.append(f"{subject} {number}")
        if bundle:
            bundles.append(tuple(bundle))
    return bundles, patterns


def parse_rule(block: str, text: str) -> Rule | None:
    """A still-needed rule, or None when the text is not a form we can read."""
    match = _RULE.match(text or "")
    if match is None:
        return None
    amount, unit, rest = float(match.group(1)), match.group(2).lower(), match.group(3)
    rest = _TAIL.sub("", rest)
    if _EXCEPT.search(rest):
        include, exclude = _EXCEPT.split(rest, maxsplit=1)
    else:
        include, exclude = rest, ""
    bundles, patterns = _items(include)
    if not bundles and not patterns:
        return None
    ex_bundles, ex_patterns = _items(exclude) if exclude else ([], [])
    return Rule(
        block=block.strip(),
        text=text.strip(),
        amount=amount,
        unit="classes" if unit.startswith("class") else "credits",
        bundles=tuple(bundles),
        patterns=tuple(patterns),
        exclude_codes=frozenset(code for bundle in ex_bundles for code in bundle),
        exclude_patterns=tuple(ex_patterns),
    )


def audit_rules(audit: dict) -> tuple[list[Rule], list[dict]]:
    """Parsed rules, and the still-needed rules that could not be read."""
    rules, unreadable = [], []
    for requirement in audit.get("courses_not_taken") or []:
        rule = parse_rule(requirement.get("block") or "", requirement.get("text") or "")
        if rule is None:
            # Older parsed audits have no text: fall back to their named codes.
            codes = requirement.get("course_codes") or []
            if codes and not requirement.get("text"):
                rules.append(Rule(block=requirement.get("block") or "", text="", amount=1, unit="classes",
                                  bundles=tuple((code,) for code in codes)))
            else:
                unreadable.append({"block": requirement.get("block") or "", "text": requirement.get("text") or ""})
        else:
            rules.append(rule)
    return rules, unreadable


def _matches(code: str, pattern: tuple[str, str]) -> bool:
    subject, _, number = code.partition(" ")
    want_subject, prefix = pattern
    return (want_subject == "@" or subject == want_subject) and number.startswith(prefix)


def eligible_options(rule: Rule, catalog: set[str] | dict, taken: set[str]) -> list[tuple[str, ...]]:
    """The rule's options among catalog courses not taken: exact bundles, then pattern matches."""
    def allowed(code: str) -> bool:
        return (code in catalog and code not in taken and code not in rule.exclude_codes
                and not any(_matches(code, p) for p in rule.exclude_patterns))

    options, seen = [], set()
    for bundle in rule.bundles:
        rest = tuple(code for code in bundle if code not in taken)
        if rest and all(allowed(code) for code in rest) and rest not in seen:
            seen.add(rest)
            options.append(rest)
    if rule.patterns:
        for code in sorted(catalog):
            if _LAB.search(code):
                continue  # labs come with their lecture, not on their own from a pool
            if (code,) not in seen and allowed(code) and any(_matches(code, p) for p in rule.patterns):
                seen.add((code,))
                options.append((code,))
    return options


def credits_remaining(audit: dict) -> float:
    """Credits still to earn: DegreeWorks counts in-progress and registered courses as applied."""
    try:
        return max(0.0, float(audit.get("credits_required") or 0) - float(audit.get("credits_applied") or 0))
    except (TypeError, ValueError):
        return 0.0


# ---- selection


@dataclass
class Course:
    code: str
    title: str = ""
    credits: float = DEFAULT_CREDITS
    rating: float = 0.0
    coverage: dict[str, tuple[float, str]] = field(default_factory=dict)  # skill -> (strength, concept)
    prereqs: list[list[str]] = field(default_factory=list)  # clauses: one course from each


@dataclass(frozen=True)
class Need:
    weight: float  # (importance - 1) / 4
    needed: int  # covering courses for the career's level


class _Plan:
    def __init__(self, rules, courses, taken, skills, have, budget):
        self.rules, self.courses, self.taken, self.skills = rules, courses, taken, skills
        self.have = dict(have)
        self.budget = budget
        self.picks: dict[str, dict] = {}
        self.progress = [0.0] * len(rules)
        self.rated = any(c.rating for c in courses.values())
        self.options = [self._open_floor(rule, eligible_options(rule, courses, taken)) for rule in rules]
        self.eligible = [{code for option in opts for code in option} for opts in self.options]

    def well_rated(self, code: str) -> bool:
        return not self.rated or self.courses[code].rating >= OPEN_MIN_RATING

    def _open_floor(self, rule: Rule, options: list) -> list:
        """An any-subject pool keeps only well-rated courses (unless that leaves none)."""
        if not any(subject == "@" for subject, _ in rule.patterns):
            return options
        kept = [o for o in options if len(o) > 1 or o[0] in {c for b in rule.bundles for c in b} or self.well_rated(o[0])]
        return kept or options

    def open(self, i: int) -> bool:
        return self.progress[i] < self.rules[i].amount - EPS

    def gain(self, codes) -> float:
        extra: dict[str, int] = {}
        total = 0.0
        for code in codes:
            for skill in self.courses[code].coverage:
                need = self.skills.get(skill)
                if need is None:
                    continue
                if self.have.get(skill, 0) + extra.get(skill, 0) < need.needed:
                    total += need.weight
                extra[skill] = extra.get(skill, 0) + 1
        return total

    def prerequisites(self, codes, depth: int = 2) -> list[str]:
        """Untaken, unplanned prerequisites the codes need: the best option of each clause."""
        extra: list[str] = []
        pending = list(codes)
        for _ in range(depth):
            added = []
            for code in pending:
                for clause in self.courses[code].prereqs:
                    if any(c in self.taken or c in self.picks or c in codes or c in extra or c in added for c in clause):
                        continue
                    options = [c for c in clause if c in self.courses and c not in self.taken]
                    if options:
                        added.append(max(options, key=lambda c: (self.gain([c]), -self.courses[c].credits,
                                                                 self.courses[c].rating, c)))
            if not added:
                break
            extra.extend(added)
            pending = added
        return extra

    def cost(self, codes) -> float:
        return sum(self.courses[c].credits for c in codes)

    def take(self, code: str, reason: str, rule: str | None = None, rule_index: int | None = None, for_course=None):
        closes = []
        for skill in self.courses[code].coverage:
            need = self.skills.get(skill)
            if need is None:
                continue
            if self.have.get(skill, 0) < need.needed:
                closes.append(skill)
            self.have[skill] = self.have.get(skill, 0) + 1
        self.budget -= self.courses[code].credits
        pick = {"code": code, "credits": self.courses[code].credits, "reason": reason, "rule": rule,
                "closes": sorted(closes)}
        if for_course:
            pick["for"] = for_course
        self.picks[code] = pick
        if rule_index is not None:
            self.progress[rule_index] += 1 if self.rules[rule_index].unit == "classes" else self.courses[code].credits

    def take_prerequisite(self, code: str, for_course: str):
        # A prerequisite that also fills an open rule counts toward it.
        for i, rule in enumerate(self.rules):
            if self.open(i) and code in self.eligible[i]:
                self.take(code, "rule", rule.block, i)
                return
        self.take(code, "prerequisite", for_course=for_course)

    def take_option(self, i: int, option, reason: str):
        new = [c for c in option if c not in self.picks]
        extra = self.prerequisites(new)
        for code in extra:
            self.take_prerequisite(code, new[0])
        for n, code in enumerate(new):
            # A bundle counts once toward a class rule.
            self.take(code, reason, self.rules[i].block, i if n == 0 or self.rules[i].unit == "credits" else None)

    def best(self, candidates):
        """Most skill gain per credit (prerequisites included) that fits; rating, then code, break ties."""
        best, best_key = None, None
        for item in candidates:
            option = item[1]
            new = [c for c in option if c not in self.picks]
            if not new:
                continue
            extra = self.prerequisites(new)
            cost = self.cost(new + extra)
            if cost > self.budget + EPS:
                continue
            key = (self.gain(new + extra) / max(cost, MIN_COST), max(self.courses[c].rating for c in new))
            if best_key is None or key > best_key:
                best, best_key = item, key
        return best, best_key


def select_plan(rules: list[Rule], courses: dict[str, Course], taken: set[str], skills: dict[str, Need],
                have: dict[str, int], budget: float) -> dict:
    """Fill the rules, then free electives, within `budget` credits; see the module docstring."""
    plan = _Plan(rules, courses, taken, skills, have, budget)

    # 1. Rules that leave no choice.
    for i, rule in enumerate(rules):
        options = plan.options[i]
        total = len(options) if rule.unit == "classes" else sum(plan.cost(o) for o in options)
        if options and total <= rule.amount + EPS:
            for option in options:
                plan.take_option(i, option, "required")

    # 2. Choices, most skill gain first.
    while True:
        candidates = [(i, option) for i in range(len(rules)) if plan.open(i) for option in plan.options[i]]
        best, _ = plan.best(candidates)
        if best is None:
            break
        plan.take_option(best[0], best[1], "rule")

    # 3. Free electives while a course still closes a gap.
    for _ in range(MAX_FREE_ELECTIVES):
        pool = [(None, (code,)) for code in sorted(courses)
                if code not in taken and code not in plan.picks and not _LAB.search(code) and plan.well_rated(code)]
        best, key = plan.best(pool)
        if best is None or key[0] <= 0:
            break
        code = best[1][0]
        for extra in plan.prerequisites([code]):
            plan.take_prerequisite(extra, code)
        plan.take(code, "free_elective")

    unfilled = [
        {"block": rule.block, "text": rule.text, "still": round(rule.amount - plan.progress[i], 2), "unit": rule.unit,
         "reason": "no eligible course in the catalog" if not plan.options[i] else "not enough credits remaining"}
        for i, rule in enumerate(rules) if plan.open(i)
    ]
    planned = sum(p["credits"] for p in plan.picks.values())
    return {
        "picks": list(plan.picks.values()),
        "unfilled": unfilled,
        "credits": {"remaining": budget, "planned": planned, "open": max(0.0, budget - planned)},
    }


def explain_plan(codes: list[str], rules: list[Rule], courses: dict[str, Course], taken: set[str],
                 skills: dict[str, Need], have: dict[str, int], budget: float) -> dict:
    """Why each course of a given plan is in it (a saved plan keeps its courses; reasons are rebuilt)."""
    plan = _Plan(rules, courses, taken, skills, have, budget)
    codes = [c for c in codes if c in courses and c not in taken]
    needed_by = {}
    for code in codes:
        for clause in courses[code].prereqs:
            for target in clause:
                needed_by.setdefault(target, code)
    for code in codes:
        index = next((i for i, rule in enumerate(rules) if plan.open(i) and code in plan.eligible[i]), None)
        if index is not None:
            options = plan.options[index]
            fixed = sum(1 if rules[index].unit == "classes" else plan.cost(o) for o in options) <= rules[index].amount + EPS
            plan.take(code, "required" if fixed else "rule", rules[index].block, index)
        elif code in needed_by and needed_by[code] in codes:
            plan.take(code, "prerequisite", for_course=needed_by[code])
        else:
            plan.take(code, "free_elective")
    unfilled = [
        {"block": rule.block, "text": rule.text, "still": round(rule.amount - plan.progress[i], 2), "unit": rule.unit,
         "reason": "no eligible course in the catalog" if not plan.options[i] else "not in this plan"}
        for i, rule in enumerate(rules) if plan.open(i)
    ]
    planned = sum(p["credits"] for p in plan.picks.values())
    return {
        "picks": list(plan.picks.values()),
        "unfilled": unfilled,
        "credits": {"remaining": budget, "planned": planned, "open": max(0.0, budget - planned)},
        "_plan": plan,
    }


# ---- skill groups


def skill_groups(picks: list[dict], rules: list[Rule], courses: dict[str, Course], taken: set[str],
                 done: list[str], skills_meta: dict[str, dict], skills: dict[str, Need], open_credits: float) -> dict:
    """Every important skill as still missing, covered by the plan, or already covered by taken courses.

    A missing skill carries a swap: an eligible course covering it that could replace a picked course
    of similar credits under the same rule (or a free elective), or be added within the open credits.
    """
    covering_taken = {s: [c for c in done if c in courses and s in courses[c].coverage] for s in skills}
    picked = [p["code"] for p in picks]
    covering_plan = {s: [c for c in picked if s in courses[c].coverage] for s in skills}
    by_skill: dict[str, list[str]] = {}
    for code, course in courses.items():
        for skill in course.coverage:
            by_skill.setdefault(skill, []).append(code)
    rule_by_block = {rule.block: rule for rule in rules}
    planned = set(picked)
    rated = any(c.rating for c in courses.values())

    def open_ok(code: str) -> bool:
        return not rated or courses[code].rating >= OPEN_MIN_RATING

    def swap_for(skill: str) -> dict | None:
        holders = [c for c in by_skill.get(skill, []) if c not in taken and c not in planned and not _LAB.search(c)]
        if not holders:
            return None
        strength = lambda c: courses[c].coverage[skill][0]  # noqa: E731
        # Replace the picked course that closes the fewest skills, under a rule that allows the holder.
        for pick in sorted((p for p in picks if p["reason"] in ("rule", "free_elective")),
                           key=lambda p: (len(p["closes"]), p["code"])):
            rule = rule_by_block.get(pick["rule"]) if pick["reason"] == "rule" else None
            allowed = (set(c for o in eligible_options(rule, courses, taken) for c in o) if rule else None)
            any_subject = rule is not None and any(subject == "@" for subject, _ in rule.patterns)
            fits = [c for c in holders
                    if (c in allowed if allowed is not None else True)
                    and (open_ok(c) if allowed is None or any_subject else True)
                    and abs(courses[c].credits - pick["credits"]) <= 1]
            if fits:
                best = max(fits, key=lambda c: (strength(c), courses[c].rating, c))
                return {"code": best, "title": courses[best].title, "concept": courses[best].coverage[skill][1],
                        "replaces": pick["code"], "rule": pick["rule"] if rule else "Free elective"}
        fits = [c for c in holders if courses[c].credits <= open_credits + EPS and open_ok(c)]
        if fits:
            best = max(fits, key=lambda c: (strength(c), courses[c].rating, c))
            return {"code": best, "title": courses[best].title, "concept": courses[best].coverage[skill][1],
                    "replaces": None, "rule": "Free elective"}
        return None

    groups = {"missing": [], "covered_by_plan": [], "already_covered": []}
    for name in sorted(skills, key=lambda s: (-skills_meta[s]["importance"], s)):
        need = skills[name]
        have_taken = len(covering_taken[name])
        have_all = have_taken + len(covering_plan[name])
        entry = {
            **skills_meta[name],
            "courses_needed": need.needed,
            "covered_by": covering_taken[name],
            "planned_by": covering_plan[name],
            "current": coverage_label(have_all),
        }
        if have_taken >= need.needed:
            groups["already_covered"].append(entry)
        elif have_all >= need.needed:
            groups["covered_by_plan"].append(entry)
        else:
            groups["missing"].append({**entry, "swap": swap_for(name)})
    return groups


# ---- database inputs


@dataclass
class Inputs:
    catalog: str
    courses: dict[str, Course]
    rules: list[Rule]
    unreadable: list[dict]
    taken: set[str]
    done: list[str]
    budget: float
    available: bool  # skill evidence published
    titles: dict[str, str]  # soc -> career title
    skills: dict[str, dict[str, dict]]  # soc -> skill -> meta (importance, level, kind)
    evidence: dict[str, dict[str, dict[str, tuple[float, str]]]]  # soc -> course -> skill -> (strength, concept)
    ratings: dict[str, dict[str, float]]  # soc -> course -> hybrid rating
    with_syllabus: set[str] = field(default_factory=set)  # taken courses with any syllabus evidence


_EVIDENCE_SQL = """
    SELECT soc_code, career_term, course_code, max(confidence * similarity) AS strength,
           (array_agg(concept ORDER BY confidence * similarity DESC))[1] AS concept
    FROM course_career_match_evidence
    WHERE catalog_name = %s AND soc_code = ANY(%s) AND kind IN ('skill', 'knowledge')
      AND confidence >= %s AND similarity >= %s
    GROUP BY soc_code, career_term, course_code
"""


def load_inputs(conn, audit: dict, catalog: str, soc_codes: list[str]) -> Inputs:
    courses = {}
    for code, title, cmin, prerequisite in conn.execute(
        "SELECT code, title, credit_min, prerequisite_raw FROM courses WHERE catalog_name = %s", (catalog,)
    ).fetchall():
        courses[code] = Course(code=code, title=title or "", credits=float(cmin) if cmin else DEFAULT_CREDITS,
                               prereqs=[c for c in requirement_clauses(prerequisite) if code not in c])
    titles = dict(conn.execute("SELECT soc_code, title FROM occupations WHERE soc_code = ANY(%s)",
                               (soc_codes,)).fetchall())
    skills: dict[str, dict[str, dict]] = {soc: {} for soc in soc_codes}
    for soc, name, kind, importance, level in conn.execute(_TERMS_SQL, (soc_codes,)).fetchall():
        if importance is None or float(importance) < MIN_IMPORTANCE:
            continue
        current = skills[soc].get(name)
        if current is None or float(importance) > current["importance"]:
            skills[soc][name] = {"skill": name, "kind": kind, "importance": round(float(importance), 2),
                                 "level": None if level is None else round(float(level), 2)}
    available = publication_current(conn)
    evidence: dict[str, dict[str, dict]] = {soc: {} for soc in soc_codes}
    if available:
        for soc, term, code, strength, concept in conn.execute(
            _EVIDENCE_SQL, (catalog, soc_codes, COVER_MIN_CONFIDENCE, COVER_MIN_SIMILARITY)
        ).fetchall():
            if term in skills.get(soc, {}):
                evidence[soc].setdefault(code, {})[term] = (float(strength), concept)
    ratings: dict[str, dict[str, float]] = {soc: {} for soc in soc_codes}
    for code, soc, rating in conn.execute(
        "SELECT course_code, soc_code, hybrid_rating FROM course_career_scores WHERE catalog_name = %s AND soc_code = ANY(%s)",
        (catalog, soc_codes),
    ).fetchall():
        ratings[soc][code] = float(rating)
    rules, unreadable = audit_rules(audit)
    done = sorted(satisfied_codes(audit))
    with_syllabus = {row[0] for row in conn.execute(
        "SELECT DISTINCT course_code FROM course_career_match_evidence WHERE catalog_name = %s AND course_code = ANY(%s)",
        (catalog, done)).fetchall()} if available and done else set()
    return Inputs(catalog=catalog, courses=courses, rules=rules, unreadable=unreadable, taken=taken_codes(audit),
                  done=done, budget=credits_remaining(audit), available=available,
                  titles=titles, skills=skills, evidence=evidence, ratings=ratings, with_syllabus=with_syllabus)


def career_view(inputs: Inputs, soc_codes: list[str]) -> tuple[dict[str, Course], dict[str, Need], dict[str, dict], dict[str, int]]:
    """Courses, skill needs and taken coverage for one career, or several together (the joint plan)."""
    meta: dict[str, dict] = {}
    for soc in soc_codes:
        for name, entry in inputs.skills.get(soc, {}).items():
            current = meta.get(name)
            careers = (current or {}).get("careers", [])
            title = inputs.titles.get(soc, soc)
            merged = dict(entry) if current is None or entry["importance"] > current["importance"] else dict(current)
            if current is not None and entry["level"] is not None:
                merged["level"] = max(current["level"] or 0, entry["level"])
            merged["careers"] = careers + ([title] if title not in careers else [])
            meta[name] = merged
    for entry in meta.values():
        entry["target"], _ = level_needed(entry["level"])
    needs = {name: Need(weight=(m["importance"] - 1) / 4, needed=level_needed(m["level"])[1]) for name, m in meta.items()}
    courses = {}
    for code, base in inputs.courses.items():
        coverage: dict[str, tuple[float, str]] = {}
        for soc in soc_codes:
            for skill, value in inputs.evidence.get(soc, {}).get(code, {}).items():
                if skill in needs and (skill not in coverage or value[0] > coverage[skill][0]):
                    coverage[skill] = value
        rating = max((inputs.ratings.get(soc, {}).get(code, 0.0) for soc in soc_codes), default=0.0)
        courses[code] = Course(code=code, title=base.title, credits=base.credits, rating=rating,
                               coverage=coverage, prereqs=base.prereqs)
    have = {}
    for code in inputs.done:
        for skill in courses.get(code, Course(code)).coverage:
            have[skill] = have.get(skill, 0) + 1
    return courses, needs, meta, have


def plan_career(inputs: Inputs, soc_codes: list[str]) -> dict:
    """The selected plan for one career (or several together)."""
    courses, needs, _, have = career_view(inputs, soc_codes)
    result = select_plan(inputs.rules, courses, inputs.taken, needs, have, inputs.budget)
    result["unreadable"] = inputs.unreadable
    return result


def describe_plan(inputs: Inputs, soc_codes: list[str], codes: list[str]) -> dict:
    """Reasons, credits and skill groups for a given plan (as shown, or as saved)."""
    courses, needs, meta, have = career_view(inputs, soc_codes)
    explained = explain_plan(codes, inputs.rules, courses, inputs.taken, needs, have, inputs.budget)
    explained.pop("_plan")
    groups = skill_groups(explained["picks"], inputs.rules, courses, inputs.taken, inputs.done, meta, needs,
                          explained["credits"]["open"])
    return {
        **explained,
        "unreadable": inputs.unreadable,
        "skill_gaps": {
            "available": inputs.available,
            **groups,
            "skills_considered": len(needs),
            "skills_covered": len(groups["covered_by_plan"]) + len(groups["already_covered"]),
            "courses_counted": [c for c in inputs.done if c in inputs.with_syllabus],
            "courses_without_syllabus": [c for c in inputs.done if c not in inputs.with_syllabus],
        },
    }

"""Term sequence and skill gaps for a student's recommended courses.

Both are built per request from the audit held in Redis and are never stored,
for signed-in users too: they are derived from the audit (which courses are
done, which skills those courses covered).

Sequence
    The recommended courses spread over the coming terms, at most the chosen
    number of credits per term, Summer only when the student includes it.
    A course goes after the planned courses it needs (catalog prerequisites).
    Prerequisites come from course_links, which flattens "A or B" rules; the
    catalog text decides whether one target is enough ("or") or all are.

Skill gaps
    The important O*NET skills and knowledge areas of the chosen careers
    (importance 3+ of 5), against the courses the student has completed or is
    taking. A course "covers" a skill when the published Spark evidence links
    one of its syllabus concepts to that skill with the same confidence and
    similarity floors the chat citations use. O*NET's level (0-7) decides how
    many covering courses count as enough. Each gap points to the recommended
    course with the strongest evidence for that skill, else another still-needed
    course, else an elective from the catalog.
"""

from __future__ import annotations

import re
from datetime import date

from ai.recommendations.ranking import candidate_courses, satisfied_codes, taken_codes
from ai.recommendations.skill_evidence import MIN_CONFIDENCE, MIN_SIMILARITY, publication_current

# ---- terms

SEASONS = ("Spring", "Summer", "Fall")
SUMMER_MAX_CREDITS = 9  # a summer term is lighter than the chosen cap
DEFAULT_CREDITS = 3     # a catalog course with no credit value
MAX_TERMS = 16          # stop rather than plan forever on bad input

_TERM = re.compile(r"(Spring|Summer|Fall|Winter)\s+(\d{4})")
_AUDIT_DATE = re.compile(r"(\d{1,2})/\d{1,2}/(\d{4})")


def _term_key(term: str | None) -> tuple[int, int] | None:
    match = _TERM.search(term or "")
    if match is None:
        return None
    season = match.group(1)
    # Winter sits before Spring of the same year; plan from Spring after it.
    return int(match.group(2)), SEASONS.index(season) if season != "Winter" else -1


def _term_of(day: date) -> tuple[int, int]:
    """The term a date falls in: Jan-Apr Spring, May-Jul Summer, Aug-Dec Fall."""
    return day.year, 0 if day.month <= 4 else 1 if day.month <= 7 else 2


def _current_term(audit: dict, today: date | None) -> tuple[int, int]:
    match = _AUDIT_DATE.search(audit.get("audit_date") or "")
    if match:
        return _term_of(date(int(match.group(2)), int(match.group(1)), 1))
    return _term_of(today or date.today())


def _next_term(key: tuple[int, int], include_summer: bool) -> tuple[int, int]:
    year, season = key
    season += 1
    if season == 1 and not include_summer:
        season = 2
    if season > 2:
        return year + 1, 0
    return year, season


def term_name(key: tuple[int, int]) -> str:
    return f"{SEASONS[key[1]]} {key[0]}"


def first_planned_term(audit: dict, include_summer: bool, today: date | None = None) -> tuple[int, int]:
    """The term after the current one and after any term the student is registered for."""
    latest = _current_term(audit, today)
    for key in ("courses_in_progress", "courses_preregistered"):
        for course in audit.get(key) or []:
            term = _term_key(course.get("term"))
            if term and term > latest:
                latest = term
    return _next_term(latest, include_summer)


# ---- sequence

# Catalog requirement text: "ITSC 2214; and ITSC 3155, or ITIS 3300; or permission of instructor."
_CODE = re.compile(r"\b([A-Z]{3,4})\s?(\d{4}[A-Z]?)\b|\b(\d{4}[A-Z]?)\b")
_NOISE = re.compile(
    r"(?:with\s+)?(?:an?\s+)?(?:minimum\s+)?grade\s+of\s+[A-F][+-]?\s+or\s+(?:above|better|higher)"
    r"|\bor\s+(?:permission|consent|approval)\b[^;.]*",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r";|\band\b", re.IGNORECASE)


def requirement_clauses(text: str | None) -> list[list[str]]:
    """Catalog requirement text as clauses that all apply, each met by one of its courses.

    "ITSC 2214; and ITSC 3155, or ITIS 3300" -> [["ITSC 2214"], ["ITSC 3155", "ITIS 3300"]].
    Grade wording ("C or above") and "or permission of ..." are not alternatives.
    A bare number takes the subject before it ("MATH 1241 and 1242").
    """
    clauses, subject = [], None
    for part in _CLAUSE.split(_NOISE.sub(" ", text or "")):
        codes = []
        for match in _CODE.finditer(part):
            if match.group(1):
                subject = match.group(1)
                code = f"{subject} {match.group(2)}"
            elif subject:
                code = f"{subject} {match.group(3)}"
            else:
                continue
            if code not in codes:
                codes.append(code)
        if codes:
            clauses.append(codes)
    return clauses


def _credit_value(credit_min, credit_max, credit_raw):
    """(credits used for the cap, label shown)."""
    if credit_min is None:
        return DEFAULT_CREDITS, credit_raw or None
    label = str(credit_min) if credit_max in (None, credit_min) else f"{credit_min}-{credit_max}"
    return int(credit_min), label


def build_sequence(conn, audit: dict, catalog: str, course_codes: list[str], credits: int,
                   include_summer: bool, priority: str = "Finish sooner", today: date | None = None,
                   gap_courses: frozenset[str] = frozenset()) -> dict:
    """Spread `course_codes` (best match first) over terms.

    "Finish sooner" places the courses other planned courses wait on first;
    "Close skill gaps" places `gap_courses` (those that close a skill gap) first.
    """
    rank = {code: i for i, code in enumerate(course_codes)}
    rows = conn.execute(
        """SELECT code, title, credit_min, credit_max, credit_raw,
                  prerequisite_raw, corequisite_raw, pre_or_corequisite_raw
           FROM courses WHERE catalog_name = %s AND code = ANY(%s)""",
        (catalog, course_codes),
    ).fetchall()
    courses, requirements = {}, {}
    for code, title, cmin, cmax, raw, prerequisite, corequisite, pre_or_co in rows:
        value, label = _credit_value(cmin, cmax, raw)
        courses[code] = {"code": code, "title": title, "credits": value, "credit_label": label}
        requirements[code] = (("before", prerequisite), ("with", corequisite), ("with", pre_or_co))
    planned = set(courses)

    done = taken_codes(audit)  # registered courses finish before the plan starts
    before: dict[str, set[str]] = {code: set() for code in courses}  # planned, in an earlier term
    with_: dict[str, set[str]] = {code: set() for code in courses}   # planned, earlier or same term
    checks: dict[str, list[list[str]]] = {}
    satisfied_by: dict[str, list[str]] = {code: [] for code in courses}  # taken courses meeting a clause
    for code in courses:
        for timing, text in requirements[code]:
            for clause in requirement_clauses(text):
                clause = [c for c in clause if c != code]
                met = [c for c in clause if c in done]
                for taken in met:
                    if taken not in satisfied_by[code]:
                        satisfied_by[code].append(taken)
                if not clause or met:
                    continue
                options = [c for c in clause if c in planned]
                if options:
                    # One option is enough: wait for the best-ranked planned one.
                    (before if timing == "before" else with_)[code].add(min(options, key=rank.get))
                elif clause not in checks.setdefault(code, []):
                    checks[code].append(clause)

    # Courses that others wait on go first when finishing sooner.
    dependents = {code: 0 for code in courses}
    for code in courses:
        for target in before[code] | with_[code]:
            dependents[target] += 1

    def order(code):
        if priority == "Finish sooner":
            return (-dependents[code], rank.get(code, 0))
        return (code not in gap_courses, rank.get(code, 0))

    placed: dict[str, int] = {}
    terms = []
    key = first_planned_term(audit, include_summer, today)
    remaining = set(courses)
    while remaining and len(terms) < MAX_TERMS:
        index = len(terms)
        cap = min(credits, SUMMER_MAX_CREDITS) if key[1] == 1 else credits
        chosen, used = [], 0
        progress = True
        while progress:
            progress = False
            for code in sorted(remaining, key=order):
                ready = all(placed.get(t, MAX_TERMS) < index for t in before[code]) and \
                        all(placed.get(t, MAX_TERMS) <= index for t in with_[code])
                size = courses[code]["credits"]
                if ready and (used + size <= cap or not chosen):
                    chosen.append(code)
                    placed[code] = index
                    used += size
                    remaining.discard(code)
                    progress = True
                    break
        if not chosen and key[1] != 1:
            # A prerequisite loop: place the best remaining course anyway.
            code = min(remaining, key=order)
            chosen, used = [code], courses[code]["credits"]
            placed[code] = index
            remaining.discard(code)
        if chosen:
            terms.append({
                "term": term_name(key),
                "credits": used,
                "courses": [
                    {**{k: courses[c][k] for k in ("code", "title", "credits", "credit_label")},
                     "after": sorted(before[c] | with_[c]),
                     "satisfied_by": satisfied_by[c]}
                    for c in sorted(chosen, key=lambda c: rank.get(c, 0))
                ],
            })
        else:
            terms.append(None)  # an empty summer keeps its index so ordering stays right
        key = _next_term(key, include_summer)

    return {
        "credit_limit": credits,
        "summer_limit": min(credits, SUMMER_MAX_CREDITS) if include_summer else None,
        "terms": [term for term in terms if term],
        "unscheduled": sorted(remaining, key=lambda c: rank.get(c, 0)),
        "not_in_catalog": [code for code in course_codes if code not in courses],
        # Requirements neither done nor planned: one course from each list.
        "checks": [{"code": code, "needs": checks[code]} for code in sorted(checks, key=rank.get)],
    }


# ---- skill gaps

MIN_IMPORTANCE = 3.0  # same floor as the Spark ratings
MAX_GAPS = 10
# A syllabus concept covers a skill at this match quality. Looser than the chat
# citation floors (skill_evidence.MIN_SIMILARITY), which must be quotable, and
# tighter than Spark's 0.55 term-link floor.
COVER_MIN_CONFIDENCE = MIN_CONFIDENCE
COVER_MIN_SIMILARITY = 0.65
# An elective is only suggested when it is a strong, quotable match (the chat
# citation floor) and rates in the top 30% of the catalog for a chosen career.
ELECTIVE_MIN_SIMILARITY = MIN_SIMILARITY
ELECTIVE_MIN_RATING = 3.5


def level_needed(level: float | None) -> tuple[str, int]:
    """O*NET level (0-7) as a label and the number of covering courses that is enough."""
    if level is None or level < 3:
        return "Basic", 1
    if level < 4.5:
        return "Intermediate", 2
    return "Advanced", 3


def coverage_label(count: int) -> str:
    return ("Not covered yet", "Introduced", "Practiced")[count] if count < 3 else "Strong"


_TERMS_SQL = """
    SELECT soc_code, element_name, kind,
           max(score) FILTER (WHERE scale_id = 'IM') AS importance,
           max(score) FILTER (WHERE scale_id = 'LV') AS level
    FROM (
        SELECT soc_code, element_name, scale_id, score, 'skill' AS kind FROM occupation_skills
        UNION ALL
        SELECT soc_code, element_name, scale_id, score, 'skill' FROM occupation_transferable_skills
        UNION ALL
        SELECT soc_code, element_name, scale_id, score, 'knowledge' FROM occupation_knowledge
    ) t
    WHERE soc_code = ANY(%s)
    GROUP BY soc_code, element_name, kind
"""

_COVERAGE_SQL = """
    SELECT career_term, course_code, max(confidence * similarity) AS strength,
           (array_agg(concept ORDER BY confidence * similarity DESC))[1] AS concept,
           max(similarity) AS similarity
    FROM course_career_match_evidence
    WHERE catalog_name = %s AND soc_code = ANY(%s) AND kind IN ('skill', 'knowledge')
      AND career_term = ANY(%s) AND confidence >= %s AND similarity >= %s
      {courses}
    GROUP BY career_term, course_code
"""


def _empty_gaps(available: bool) -> dict:
    return {"available": available, "gaps": [], "skills_considered": 0, "skills_covered": 0,
            "courses_counted": [], "courses_without_syllabus": []}


def build_skill_gaps(conn, audit: dict, catalog: str, soc_codes: list[str], course_codes: list[str]) -> dict:
    """Important career skills the audit's courses do not yet cover enough."""
    if not publication_current(conn):
        return _empty_gaps(False)

    titles = dict(conn.execute("SELECT soc_code, title FROM occupations WHERE soc_code = ANY(%s)",
                               (soc_codes,)).fetchall())
    skills: dict[str, dict] = {}
    for soc, name, kind, importance, level in conn.execute(_TERMS_SQL, (soc_codes,)).fetchall():
        if importance is None or float(importance) < MIN_IMPORTANCE:
            continue
        entry = skills.setdefault(name, {"skill": name, "kind": kind, "importance": 0.0,
                                         "level": None, "careers": []})
        entry["importance"] = max(entry["importance"], float(importance))
        if level is not None:
            entry["level"] = max(entry["level"] or 0.0, float(level))
        if titles.get(soc, soc) not in entry["careers"]:
            entry["careers"].append(titles.get(soc, soc))
    names = sorted(skills)
    if not names:
        return _empty_gaps(True)

    done = sorted(satisfied_codes(audit))
    floors = (COVER_MIN_CONFIDENCE, COVER_MIN_SIMILARITY)
    covered: dict[str, list[dict]] = {}
    with_syllabus: set[str] = set()
    if done:
        for term, code, strength, concept, _ in conn.execute(
            _COVERAGE_SQL.format(courses="AND course_code = ANY(%s)"),
            (catalog, soc_codes, names, *floors, done),
        ).fetchall():
            covered.setdefault(term, []).append({"code": code, "concept": concept, "strength": float(strength)})
        # Only courses with syllabus concepts have evidence rows; the others cannot count.
        with_syllabus = {row[0] for row in conn.execute(
            """SELECT DISTINCT course_code FROM course_career_match_evidence
               WHERE catalog_name = %s AND course_code = ANY(%s)""",
            (catalog, done)).fetchall()}

    # Where each gap can be closed: a recommended course first, then another
    # still-needed course, then the catalog course that best fits the careers.
    still_needed = [c for c in candidate_courses(audit) if c not in course_codes]
    taken = taken_codes(audit)
    options: dict[str, dict[str, tuple[float, str]]] = {}
    for term, code, strength, concept, similarity in conn.execute(
        _COVERAGE_SQL.format(courses=""), (catalog, soc_codes, names, *floors)
    ).fetchall():
        if code not in taken:
            options.setdefault(term, {})[code] = (float(strength), concept, float(similarity))
    rank = {code: i for i, code in enumerate(course_codes)}

    gaps, covered_count = [], 0
    for name in names:
        entry = skills[name]
        target, needed = level_needed(entry["level"])
        courses = sorted(covered.get(name, []), key=lambda c: -c["strength"])
        have = len(courses)
        if have >= needed:
            covered_count += 1
            continue
        weight = (entry["importance"] - 1) / 4
        gaps.append({
            **entry,
            "importance": round(entry["importance"], 2),
            "level": None if entry["level"] is None else round(entry["level"], 2),
            "target": target,
            "courses_needed": needed,
            "current": coverage_label(have),
            "covered_by": [c["code"] for c in courses],
            "course": None,
            "_order": (-weight * (needed - have) / needed, -entry["importance"], name),
        })
    gaps.sort(key=lambda g: g.pop("_order"))
    gaps = gaps[:MAX_GAPS]

    electives = {code for gap in gaps for code, (_, _, sim) in options.get(gap["skill"], {}).items()
                 if code not in rank and code not in still_needed and sim >= ELECTIVE_MIN_SIMILARITY}
    fit = dict(conn.execute(
        """SELECT course_code, max(hybrid_rating) FROM course_career_scores
           WHERE catalog_name = %s AND soc_code = ANY(%s) AND course_code = ANY(%s)
           GROUP BY course_code""",
        (catalog, soc_codes, sorted(electives)),
    ).fetchall()) if electives else {}
    for gap in gaps:
        found = options.get(gap["skill"], {})
        for source, pool in (("recommended", course_codes), ("still_needed", still_needed)):
            hits = [c for c in pool if c in found]
            if hits:
                best = max(hits, key=lambda c: (found[c][0], -rank.get(c, 0)))
                gap["course"] = {"code": best, "source": source, "concept": found[best][1]}
                break
        else:
            pool = [c for c in found if c in electives and (fit.get(c) or 0) >= ELECTIVE_MIN_RATING]
            if pool:
                # Best fit to the careers among courses that teach the skill.
                best = max(pool, key=lambda c: (fit.get(c) or 0, found[c][0], c))
                gap["course"] = {"code": best, "source": "elective", "concept": found[best][1]}

    codes = sorted({g["course"]["code"] for g in gaps if g["course"]})
    course_titles = dict(conn.execute(
        "SELECT code, title FROM courses WHERE catalog_name = %s AND code = ANY(%s)", (catalog, codes)
    ).fetchall()) if codes else {}
    for gap in gaps:
        if gap["course"]:
            gap["course"]["title"] = course_titles.get(gap["course"]["code"])
    return {
        "available": True,
        "gaps": gaps,
        "skills_considered": len(names),
        "skills_covered": covered_count,
        "courses_counted": sorted(with_syllabus),
        "courses_without_syllabus": [c for c in done if c not in with_syllabus],
    }

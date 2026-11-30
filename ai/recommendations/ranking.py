"""Rank the courses a student still needs against the careers they chose.

Implements the "/recommend" plan in the semantic-search spec. No language
model is involved: candidates come from the parsed DegreeWorks audit, and
candidates use current Spark hybrid ratings when complete, otherwise cosine
similarity between catalog and occupation vectors (text_chunks).

Decisions taken (Nov 6, defaults from the spec):
  * Each chosen career gets its own ranked list ("roles"), top `limit` each.
    `recommendations` is the union of those lists, ordered by MAX score: a
    course that strongly serves one chosen career is not pulled down by the others.
  * Prerequisites are a FLAG, never a filter: course_links flattens "A or B"
    rules, so it cannot decide eligibility on its own.
  * Elective pools ("3 Credits in ITSC 4@") are not expanded yet: the parser
    returns no codes for them. Planned as a separate parser change.
  * Each audit is ranked against the catalog for its level: undergraduate
    audits against "Undergraduate 2026-2027", graduate audits against
    "Graduate 2026-2027". A level whose catalog zip was not supplied raises
    UnsupportedAudit with a message saying which catalog is missing.

Student data: only course codes, requirement blocks and the audit's level
are read. Nothing from the audit is logged or returned beyond course codes.

The functions take a psycopg connection and plain dicts, so they can be
tested without HTTP or Redis. backend/main.py wires them to POST /recommend.
"""

from __future__ import annotations

import math
from ai.recommendations.scoring import release_key, SCORING_VERSION

from ai.nlp.embeddings.sentence_transformer import MODEL_NAME

CATALOG_YEAR = "2026-2027"
CATALOG = f"Undergraduate {CATALOG_YEAR}"  # default for callers with no audit


class UnsupportedAudit(ValueError):
    """The audit's level is unknown, or its catalog is not loaded."""


class MissingVectors(RuntimeError):
    """Occupation or course vectors are missing: the embedding step has not run."""


def audit_level(audit: dict) -> str | None:
    """'Undergraduate' or 'Graduate' from the audit's Level field, else None.

    "undergrad" is checked first because "Undergraduate" also contains "grad".
    """
    level = (audit.get("level") or "").lower()
    if "undergrad" in level:
        return "Undergraduate"
    if any(word in level for word in ("grad", "master", "doctor")):
        return "Graduate"
    return None


def catalog_for(audit: dict) -> str | None:
    """Catalog name for the audit's level, e.g. 'Graduate 2026-2027'."""
    level = audit_level(audit)
    return f"{level} {CATALOG_YEAR}" if level else None


def is_supported(audit: dict) -> bool:
    """True when the audit's level maps to a catalog (whether or not it is loaded)."""
    return catalog_for(audit) is not None


def catalog_loaded(conn, catalog: str) -> bool:
    row = conn.execute("SELECT 1 FROM courses WHERE catalog_name = %s LIMIT 1", (catalog,)).fetchone()
    return row is not None


def taken_codes(audit: dict) -> set[str]:
    """Courses the student has completed, is taking, or is registered for."""
    keys = ("courses_completed", "courses_in_progress", "courses_preregistered")
    return {course["code"] for key in keys for course in audit.get(key) or []}


def satisfied_codes(audit: dict) -> set[str]:
    """Courses that count toward prerequisites: completed or in progress.

    Preregistered courses are not counted: they have not been started.
    """
    keys = ("courses_completed", "courses_in_progress")
    return {course["code"] for key in keys for course in audit.get(key) or []}


def candidate_courses(audit: dict) -> dict[str, list[str]]:
    """Still-needed course codes, minus taken ones, mapped to their requirement blocks.

    A course named in several "Still needed" blocks keeps all of them.
    """
    taken = taken_codes(audit)
    blocks: dict[str, list[str]] = {}
    for requirement in audit.get("courses_not_taken") or []:
        block = requirement.get("block") or ""
        for code in requirement.get("course_codes") or []:
            if code in taken:
                continue
            names = blocks.setdefault(code, [])
            if block not in names:
                names.append(block)
    return blocks


def catalog_has(conn, catalog: str, code: str) -> bool:
    return conn.execute("SELECT 1 FROM courses WHERE catalog_name = %s AND code = %s", (catalog, code)).fetchone() is not None


def _credits(credit_min, credit_max, credit_raw):
    if credit_min is not None and credit_min == credit_max:
        return credit_min
    return credit_raw


def degree_plans(conn, audit: dict, catalog: str, soc_codes: list[str]) -> dict:
    """Each career's degree-fit plan, and the joint plan for 2+ careers (degree_plan.py)."""
    from ai.recommendations import degree_plan

    inputs = degree_plan.load_inputs(conn, audit, catalog, soc_codes)
    plans = {soc: degree_plan.plan_career(inputs, [soc]) for soc in soc_codes}
    joint = degree_plan.plan_career(inputs, soc_codes) if len(soc_codes) > 1 else None
    return {"roles": {soc: [p["code"] for p in plan["picks"]] for soc, plan in plans.items()},
            "combined": [p["code"] for p in joint["picks"]] if joint else None,
            "rules": {p["code"]: p["rule"] for plan in [*plans.values(), *([joint] if joint else [])]
                      for p in plan["picks"] if p["rule"]}}


def recommend(conn, audit: dict, soc_codes: list[str], limit: int = 10, catalog: str | None = None,
              planner=degree_plans) -> dict:
    """Each career's degree-fit plan (planner), scored against the chosen careers.

    With planner=None, the still-needed courses named in the audit are ranked per
    career instead, top `limit` each (the pre-plan behaviour).
    """
    catalog = catalog or catalog_for(audit)
    if catalog is None:
        raise UnsupportedAudit(f"audit level {audit.get('level')!r} is not recognised")
    if not catalog_loaded(conn, catalog):
        raise UnsupportedAudit(f"the {catalog} catalog is not loaded yet")

    occupations = conn.execute(
        "SELECT soc_code, title FROM occupations WHERE soc_code = ANY(%s)",
        (soc_codes,),
    ).fetchall()
    titles = dict(occupations)
    missing = [soc for soc in soc_codes if soc not in titles]
    if missing:
        raise MissingVectors(f"occupations not loaded: {', '.join(missing)}")
    candidates = candidate_courses(audit)
    plans = planner(conn, audit, catalog, soc_codes) if planner else None
    if plans:
        named = {code: blocks for code, blocks in candidates.items()}
        candidates = {code: named.get(code) or ([plans["rules"][code]] if plans["rules"].get(code) else [])
                      for role in [*plans["roles"].values(), plans["combined"] or []] for code in role}
    codes = sorted(candidates)
    rows = conn.execute(
        """
        SELECT code, title, credit_min, credit_max, credit_raw
        FROM courses WHERE catalog_name = %s AND code = ANY(%s)
        """,
        (catalog, codes),
    ).fetchall()
    courses = {code: (title, _credits(cmin, cmax, raw)) for code, title, cmin, cmax, raw in rows}
    named = candidate_courses(audit)
    unmatched = [
        {"code": code, "requirement_blocks": named[code]}
        for code in sorted(named)
        if code not in courses and not catalog_has(conn, catalog, code)
    ]
    matched = sorted(courses)

    result = {
        "catalog": catalog,
        "model": MODEL_NAME,
        "scoring_method": "cosine_similarity",
        "occupations": [{"soc_code": soc, "title": titles[soc]} for soc in soc_codes],
        "recommendations": [],
        "unmatched": unmatched,
        "candidate_count": len(codes),
        "roles": [{"soc_code": soc, "title": titles[soc], "courses": []} for soc in soc_codes],
    }
    if not matched:
        return result

    from ai.recommendations.scoring import marker
    from ai.recommendations.scoring import training_identity, BLEND_VERSION, ALS_TRAINING_VERSION
    spark_scores, components = {}, {}
    use_spark = False
    if marker(conn, 'spark_hybrid') == release_key(conn):
        rows = conn.execute("""SELECT course_code,soc_code,hybrid_rating,als_score,
            normalized_als_score,blended_rating FROM course_career_scores
            WHERE catalog_name=%s AND soc_code=ANY(%s)
            AND EXISTS (SELECT 1 FROM courses c WHERE c.catalog_name=course_career_scores.catalog_name
                        AND c.code=course_career_scores.course_code)""", (catalog,soc_codes)).fetchall()
        catalog_count = conn.execute('SELECT count(*) FROM courses WHERE catalog_name=%s', (catalog,)).fetchone()[0]
        expected = catalog_count * len(set(soc_codes))
        hybrid_ok = len(rows) == expected and all(r[2] is not None and math.isfinite(r[2]) and 0 <= r[2] <= 5 for r in rows)
        als_ok = marker(conn, 'spark_als') == training_identity(marker(conn, 'spark_training_fingerprint') or '')
        blended_ok = hybrid_ok and als_ok and marker(conn, 'spark_blend') == BLEND_VERSION and all(all(v is not None and math.isfinite(v) for v in r[3:]) and 0 <= r[4] <= 5 and 0 <= r[5] <= 5 for r in rows)
        if hybrid_ok:
            use_spark = True
            result['scoring_method'] = 'spark_blended' if blended_ok else 'spark_hybrid'
            result['scoring_version'] = SCORING_VERSION + (':' + ALS_TRAINING_VERSION + ':' + BLEND_VERSION if blended_ok else '')
            for code, soc, hybrid, als, normalized, blended in rows:
                spark_scores.setdefault(code,{})[soc] = float(blended if blended_ok else hybrid)
                components.setdefault(code,{})[soc] = dict(zip(
                    ('hybrid_rating','als_score','normalized_als_score','blended_rating'),
                    (hybrid, als if als_ok and als is not None and math.isfinite(als) else None, normalized if blended_ok else None, blended if blended_ok else None)))

    similarity = spark_scores
    if not use_spark:
        embedded = {
            row[0]
            for row in conn.execute(
                """
                SELECT source_key FROM text_chunks
                WHERE source_type = 'occupation' AND source_key = ANY(%s) AND embedding IS NOT NULL
                """,
                (soc_codes,),
            ).fetchall()
        }
        missing = [soc for soc in soc_codes if soc not in embedded]
        if missing:
            raise MissingVectors(f"occupation vectors missing: {', '.join(missing)}")

        # Exact cosine similarity for every (course, occupation) pair. The set is
        # small (tens of courses x at most 5 careers), so no index is involved.
        pairs = conn.execute(
            """
            SELECT c.source_key, o.source_key, 1 - (c.embedding <=> o.embedding)
            FROM text_chunks c
            JOIN text_chunks o
              ON o.source_type = 'occupation' AND o.source_key = ANY(%s)
            WHERE c.source_type = 'course' AND c.source_key = ANY(%s)
              AND c.metadata->>'catalog' = %s
              AND c.embedding IS NOT NULL AND o.embedding IS NOT NULL
            """,
            (soc_codes, matched, catalog),
        ).fetchall()
        similarity: dict[str, dict[str, float]] = {}
        for course, soc, value in pairs:
            similarity.setdefault(course, {})[soc] = round(float(value), 4)
        missing = [code for code in matched if code not in similarity]
        if missing:
            raise MissingVectors(f"course vectors missing: {', '.join(missing)}")

    prerequisites: dict[str, list[str]] = {}
    for course, target in conn.execute(
        """
        SELECT course_code, target_code FROM course_links
        WHERE catalog_name = %s AND kind = 'prerequisite' AND course_code = ANY(%s)
        ORDER BY course_code, target_code
        """,
        (catalog, matched),
    ).fetchall():
        targets = prerequisites.setdefault(course, [])
        if target not in targets:
            targets.append(target)
    satisfied = satisfied_codes(audit)

    ranked = []
    for code in matched:
        by_occupation = similarity[code]
        title, credit_hours = courses[code]
        ranked.append(
            {
                "code": code,
                "title": title,
                "credits": credit_hours,
                "requirement_blocks": candidates[code],
                "score": max(by_occupation.values()),
                "score_by_occupation": by_occupation,
                "score_components_by_occupation": components.get(code, {soc: dict.fromkeys(("hybrid_rating", "als_score", "normalized_als_score", "blended_rating")) for soc in soc_codes}),
                "scoring_method": result["scoring_method"],
                **({"similarity_by_occupation": by_occupation} if not use_spark else {}),
                "prerequisites": [
                    {"code": target, "met": target in satisfied}
                    for target in prerequisites.get(code, [])
                ],
            }
        )
    by_code = {item["code"]: item for item in ranked}
    roles = []
    if plans:
        # Each career's plan, in selection order (required, then choices, then free electives).
        for soc in soc_codes:
            roles.append({"soc_code": soc, "title": titles[soc],
                          "courses": [code for code in plans["roles"].get(soc, []) if code in by_code]})
        if plans["combined"] is not None:
            result["combined"] = {"courses": [code for code in plans["combined"] if code in by_code]}
    else:
        # Each career ranks the still-needed courses by its own score, top `limit`.
        for soc in soc_codes:
            order = sorted(ranked, key=lambda item: (-item["score_by_occupation"].get(soc, 0.0), item["code"]))
            roles.append({"soc_code": soc, "title": titles[soc], "courses": [item["code"] for item in order[:limit]]})
    result["roles"] = roles
    # The recommendations are every course in any role's list, best overall match first.
    union = {code for role in roles for code in role["courses"]}
    result["recommendations"] = sorted((by_code[code] for code in union),
                                       key=lambda item: (-item["score"], item["code"]))
    return result

"""Questions that need several graph links, answered four ways with one model.

  no_rag, text, kg   as in rag_compare.py (kg is the app's POST /explain, unchanged)
  graph              new, not in the app: the model first picks one of four graph queries and the
                     concept it is about, the query walks the graph, and the paths it finds are the
                     evidence. Same prompt and citation filter as text and kg.

The four graph queries (undergraduate courses only, as the app searches the student's own level):
  prerequisite   concept <-prerequisite_for- concept <-covers- course
  subtype        concept <-is_subclass_of- concept <-covers- course
  skill_gap      career -> important O*NET skill not yet covered by the student's courses
                 <- syllabus concept <- remaining course (the app's own /plan coverage rules)
  technology     career -> O*NET technology = syllabus concept <- remaining course

    python tests/eval/graph_compare.py key                                     # answer keys into graph_questions.json
    python tests/eval/graph_compare.py run tests/eval/audits/ai_senior.json --out raw.json

`key` uses the parameters written in the questions file; `run` never reads them or the keys.
Needs a running backend and its environment, like rag_compare.py.
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).parent))
from rag_compare import NO_RAG_PROMPT, open_session, provenance, text_evidence  # noqa: E402

from ai.nlp.explanations.rag import build_messages, check_citations, generate, keep_cited, model_name, student_context
from ai.recommendations.degree_plan import audit_rules, career_view, eligible_options, load_inputs, taken_codes
from ai.recommendations.ranking import catalog_for

HERE = Path(__file__).parent
QUESTIONS = HERE / "graph_questions.json"
UNDERGRAD = r"^[A-Z]{2,5} [1-4]"
PREDICATE = {"prerequisite": "prerequisite_for", "subtype": "is_subclass_of"}
MAX_ITEMS = 10

ROUTER_PROMPT = """Classify a student's question for a course knowledge graph. Reply with JSON only:
{"query": Q, "concept": C}
Q is one of:
  "prerequisite"  courses that teach concepts which are prerequisites for a concept
  "subtype"       courses that teach specific kinds or types of a concept
  "skill_gap"     remaining courses that cover career skills the student has not covered yet
  "technology"    remaining courses that teach technologies used in a career
  "none"          anything else
C is the concept the question is about, as written in the question (null for skill_gap, technology and none)."""


# ---- graph queries (shared by `key` and the graph baseline)


def course_titles(conn, catalog, codes):
    return dict(conn.execute("SELECT code, title FROM courses WHERE catalog_name = %s AND code = ANY(%s)",
                             (catalog, list(codes))).fetchall())


def linked_courses(conn, predicate, concept):
    """{course: [(linked concept, source file, page)]} for courses covering a concept linked to `concept`."""
    rows = conn.execute(
        f"""SELECT DISTINCT c.subject, l.subject, l.filename, l.page_num
            FROM syllabus_triples l
            JOIN syllabus_triples c ON c.predicate = 'covers' AND lower(c.object) = lower(l.subject)
            WHERE l.predicate = %s AND lower(l.object) = lower(%s) AND c.subject ~ '{UNDERGRAD}'
            ORDER BY 1, 2""", (predicate, concept)).fetchall()
    found = {}
    for code, linked, filename, page in rows:
        found.setdefault(code, []).append((linked, filename, page))
    return found


def remaining_courses(conn, audit):
    """Courses that can still fill a requirement on the audit, as /plan reads it."""
    catalog = catalog_for(audit)
    every = {r[0] for r in conn.execute("SELECT code FROM courses WHERE catalog_name = %s", (catalog,))}
    rules, _ = audit_rules(audit)
    return sorted({c for rule in rules for option in eligible_options(rule, every, taken_codes(audit)) for c in option})


def skill_gaps(conn, audit, soc):
    """({course: [(skill, concept)]}, missing skills) using /plan's coverage rules."""
    inputs = load_inputs(conn, audit, catalog_for(audit), [soc])
    courses, needs, _, have = career_view(inputs, [soc])
    missing = sorted(s for s in needs if have.get(s, 0) < needs[s].needed)
    found = {}
    for code in remaining_courses(conn, audit):
        coverage = courses[code].coverage if code in courses else {}
        for skill, (_, concept) in sorted(coverage.items()):
            if skill in missing:
                found.setdefault(code, []).append((skill, concept))
    return found, missing


def technologies(conn, audit, soc):
    """{course: [(technology, concept)]} for remaining courses whose syllabus names a career technology."""
    rows = conn.execute(
        """SELECT DISTINCT course_code, career_term, concept FROM course_career_match_evidence
           WHERE catalog_name = %s AND soc_code = %s AND kind = 'technology' AND course_code = ANY(%s)
           ORDER BY 1, 2""", (catalog_for(audit), soc, remaining_courses(conn, audit))).fetchall()
    found = {}
    for code, term, concept in rows:
        found.setdefault(code, []).append((term, concept))
    return found


def answer(conn, audit, query, concept, soc):
    """(courses found, extra facts) for one graph query."""
    if query in PREDICATE:
        return linked_courses(conn, PREDICATE[query], concept), {}
    if query == "skill_gap":
        found, missing = skill_gaps(conn, audit, soc)
        return found, {"missing": missing}
    if query == "technology":
        return technologies(conn, audit, soc), {}
    return {}, {}


# ---- the graph baseline


def route(question):
    raw = generate([{"role": "system", "content": ROUTER_PROMPT}, {"role": "user", "content": question}])
    match = re.search(r"\{.*\}", raw, re.S)
    try:
        parsed = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        parsed = {}
    query = parsed.get("query") if parsed.get("query") in (*PREDICATE, "skill_gap", "technology") else "none"
    return {"query": query, "concept": parsed.get("concept"), "router_output": raw}


def graph_evidence(conn, audit, question, soc):
    routed = route(question)
    query, concept = routed["query"], routed["concept"]
    if query in PREDICATE and not concept:
        query = "none"
    found, extra = answer(conn, audit, query, concept, soc) if query != "none" else ({}, {})
    career = conn.execute("SELECT title FROM occupations WHERE soc_code = %s", (soc,)).fetchone()[0]
    titles = course_titles(conn, catalog_for(audit), found)
    items = []
    # Courses with the most paths first; the 10-item limit is the same as the other baselines.
    for code, paths in sorted(found.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:MAX_ITEMS - 1]:
        if query == "prerequisite":
            text = "; ".join(f"its syllabus covers \"{c}\", which {f} (page {p or '?'}) lists as a prerequisite for \"{concept}\""
                             for c, f, p in paths[:4])
        elif query == "subtype":
            text = "; ".join(f"its syllabus covers \"{c}\", a kind of \"{concept}\" according to {f}" for c, f, _ in paths[:4])
        elif query == "skill_gap":
            text = "; ".join(f"covers the {career} skill \"{s}\" (syllabus concept \"{c}\"), which the student's "
                             f"completed courses do not cover yet" for s, c in paths)
            text += ". It can still fill one of the student's remaining requirements"
        else:
            text = "; ".join(f"teaches {t} (syllabus concept \"{c}\"), a technology O*NET lists for {career}" for t, c in paths)
            text += ". It can still fill one of the student's remaining requirements"
        items.append({"id": code, "kind": "graph", "text": f"{code} {titles.get(code, '')}: {text}."})
    summary = {"prerequisite": f"Graph search for courses teaching prerequisites of \"{concept}\": {len(found)} undergraduate courses found.",
               "subtype": f"Graph search for courses teaching kinds of \"{concept}\": {len(found)} undergraduate courses found.",
               "skill_gap": f"{career} skills the student has not covered yet: {', '.join(extra.get('missing', [])) or 'none'}. "
                            f"Remaining courses that cover one of them: {len(found)}.",
               "technology": f"Remaining courses that teach a technology O*NET lists for {career}: {len(found)}.",
               "none": "The question did not match a graph query."}[query]
    if query in PREDICATE and not found:
        covering = [r[0] for r in conn.execute(
            "SELECT DISTINCT subject FROM syllabus_triples WHERE predicate = 'covers' AND lower(object) = lower(%s) ORDER BY 1",
            (concept,))]
        summary += f" No syllabus records such a link for \"{concept}\"." + (
            f" Courses whose syllabus covers \"{concept}\" itself: {', '.join(covering)}." if covering else "")
    items.append({"id": f"graph:{query}", "kind": "graph", "text": summary})
    return items, routed


# ---- commands


def make_keys(conn, audit):
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    for item in data["items"]:
        found, extra = answer(conn, audit, item["query"], item.get("concept"), item["soc"])
        item["answer_key"] = {code: [list(p[:2]) for p in paths] for code, paths in sorted(found.items())}
        if "missing" in extra:
            item["missing_skills"] = extra["missing"]
    QUESTIONS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in data["items"]:
        print(item["id"], len(item["answer_key"]), sorted(item["answer_key"])[:12])


def run(args, audit_path):
    items = json.loads(QUESTIONS.read_text(encoding="utf-8"))["items"]
    api = httpx.Client(base_url=args.api, timeout=300)
    session, audit = open_session(api, audit_path)
    context = student_context(audit)
    about = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in context.items())
    results = []

    def record(item, arm, answer, evidence, started, raw=None, routed=None):
        checked = check_citations(answer, evidence) if arm != "no_rag" else {}
        results.append({"id": item["id"], "category": item["category"], "arm": arm, "question": item["question"],
                        "answer": answer, "raw_answer": raw, "evidence": evidence, "route": routed,
                        "unknown_citations": checked.get("unknown_citations"), "seconds": round(time.time() - started, 1)})
        print(f"{item['id']} {arm:6} {answer[:110]!r}", flush=True)

    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            for item in items:
                question = item["question"]
                started = time.time()
                answer_text = generate([{"role": "system", "content": NO_RAG_PROMPT},
                                        {"role": "user", "content": f"Student context: {about}\n\nQuestion: {question}"}])
                record(item, "no_rag", answer_text, [], started)

                started = time.time()
                evidence = text_evidence(conn, question, catalog_for(audit))
                raw = generate(build_messages(question, evidence, context))
                record(item, "text", keep_cited(raw), evidence, started, raw)

                started = time.time()
                body = api.post("/explain", json={"session_id": session, "soc_codes": [item["soc"]],
                                                  "question": question}).raise_for_status().json()
                record(item, "kg", body["answer"], body["evidence"], started)

                started = time.time()
                evidence, routed = graph_evidence(conn, audit, question, item["soc"])
                raw = generate(build_messages(question, evidence, context))
                record(item, "graph", keep_cited(raw), evidence, started, raw, routed)
    finally:
        api.delete(f"/audit/{session}")
    Path(args.out).write_text(json.dumps({"model": model_name(), "temperature": 0.1,
        "provenance": provenance(Path(__file__), QUESTIONS, audit_path), "results": results},
        indent=1, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("key", "run"))
    parser.add_argument("audit", nargs="?", default=str(HERE / "audits" / "ai_senior.json"))
    parser.add_argument("--out")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    if args.command == "key":
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            make_keys(conn, json.loads(Path(args.audit).read_text(encoding="utf-8")))
    else:
        run(args, args.audit)


if __name__ == "__main__":
    main()

"""Save what the app recommends for a few students and careers, with the facts needed to check each one.

Calls POST /recommend and POST /plan as the web page does (15 credits, summer on, finish sooner). Needs
a running backend, like rag_compare.py:

    python tests/eval/career_examples.py --out examples.json
"""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).parent))
from rag_compare import open_session, provenance  # noqa: E402

HERE = Path(__file__).parent
CASES = [  # (id, audit file, career)
    ("cs-software-developer", "cs_sophomore.json", "15-1252.00"),
    ("cs-data-scientist", "cs_sophomore.json", "15-2051.00"),
    ("cs-security-analyst", "cs_sophomore.json", "15-1212.00"),
    ("cs-robotics-engineer", "cs_sophomore.json", "17-2199.08"),
    ("cs-game-designer", "cs_sophomore.json", "15-1255.01"),
    ("ai-senior-software-developer", "ai_senior.json", "15-1252.00"),
    ("ai-senior-data-scientist", "ai_senior.json", "15-2051.00"),
    ("ai-senior-security-analyst", "ai_senior.json", "15-1212.00"),
]


def check_facts(conn, code, soc):
    """Catalog and Spark records for one course, read straight from the database."""
    title, prerequisite, restriction, description = conn.execute(
        "SELECT title, prerequisite_raw, restriction_raw, description FROM courses WHERE code = %s", (code,)).fetchone()
    hybrid, als, blended = conn.execute(
        "SELECT hybrid_rating, als_score, blended_rating FROM course_career_scores WHERE course_code = %s AND soc_code = %s",
        (code, soc)).fetchone()
    matches = conn.execute(
        """SELECT concept, career_term, kind, confidence, round(similarity::numeric, 2)::float, filename
           FROM course_career_match_evidence WHERE course_code = %s AND soc_code = %s
           ORDER BY contribution DESC, id LIMIT 5""", (code, soc)).fetchall()
    syllabus = conn.execute("SELECT count(*) FROM syllabus_triples WHERE subject = %s AND predicate = 'covers'", (code,)).fetchone()[0]
    return {"title": title, "prerequisite": prerequisite, "restriction": restriction, "description": description,
            "hybrid": hybrid, "als": als, "blended": blended, "syllabus_concepts": syllabus,
            "matches": [dict(zip(("concept", "skill", "kind", "confidence", "similarity", "file"), m)) for m in matches]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    api = httpx.Client(base_url=args.api, timeout=120)
    examples = []
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        for name, audit_file, soc in CASES:
            session, audit = open_session(api, str(HERE / "audits" / audit_file))
            recommended = api.post("/recommend", json={"session_id": session, "soc_codes": [soc], "limit": 25}).raise_for_status().json()
            codes = recommended["roles"][0]["courses"]
            plan = api.post("/plan", json={"session_id": session, "soc_codes": [soc], "course_codes": codes, "credits": 15,
                                           "include_summer": True, "priority": "Finish sooner"}).raise_for_status().json()
            api.delete(f"/audit/{session}")
            plan.pop("session_id")
            # Every course a requirement offered, so a pick can be compared with what it beat.
            offered = {c for r in audit["courses_not_taken"] for c in r["course_codes"]} | set(codes)
            known = {row[0] for row in conn.execute("SELECT code FROM courses WHERE code = ANY(%s)", (list(offered),))}
            examples.append({"id": name, "audit": audit_file, "soc": soc, "credits": [audit["credits_applied"], audit["credits_required"]],
                             "requirements": audit["courses_not_taken"], "recommend": recommended, "plan": plan,
                             "facts": {code: check_facts(conn, code, soc) for code in sorted(known)}})
            print(name, codes)
    Path(args.out).write_text(json.dumps({"provenance": provenance(__file__, *(HERE / "audits").glob("*.json")),
                                          "examples": examples}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()

"""Compare three ways of answering tests/eval/rag_questions.json with one model.

  no_rag  the question and student context only
  text    vector search over the catalog, syllabus and O*NET text (text_chunks),
          plus the full catalog entry of any course named in the question
  kg      the app itself: POST /explain (requirements, prerequisite links,
          O*NET skills and syllabus-concept-to-skill matches on top of the text)

The model, temperature, student context and 10-item evidence limit are the same
for all three; text and kg also share the prompt and citation filter. Needs a
running backend and its environment (DATABASE_URL, EXPLAIN_MODEL, ...):

    python tests/eval/rag_compare.py tests/eval/audits/ai_senior.json --out results.json

A .pdf audit goes through POST /audit, as an upload does. A .json audit (already parsed,
no grades) is put in the same session cache. Either is deleted afterwards.
"""

import argparse
import hashlib
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg

from ai.nlp.embeddings.sentence_transformer import encode, to_pgvector
from ai.nlp.explanations.rag import build_messages, check_citations, generate, keep_cited, model_name, student_context
from ai.nlp.explanations.retrieval import MAX_ITEMS, _clip, mentioned_codes
from ai.recommendations.ranking import catalog_for
from backend.storage.cache.redis import save_audit
from backend.storage.database.pgvector import search_text_chunks

NO_RAG_PROMPT = (
    "You answer questions from a student at UNC Charlotte (University of North Carolina at Charlotte) "
    "about courses and careers. Answer in at most 4 sentences. "
    "If you do not know the answer, say that you do not know."
)


def catalog_text(conn, code, catalog):
    """A course's full catalog entry. Prerequisites are catalog prose, so this baseline gets them too."""
    row = conn.execute(
        """SELECT title, description, credit_raw, prerequisite_raw, corequisite_raw, pre_or_corequisite_raw,
                  restriction_raw FROM courses WHERE catalog_name = %s AND code = %s""", (catalog, code)).fetchone()
    if row is None:
        return None
    title, description, *rest = row
    text = f"{code} {title}. {_clip(description)}"
    labels = ("Credits", "Prerequisite(s)", "Corequisite(s)", "Pre- or Corequisite(s)", "Restriction(s)")
    return text + "".join(f" {label}: {' '.join(value.split())}." for label, value in zip(labels, rest) if value)


def text_evidence(conn, question, catalog):
    found = {}
    for code in mentioned_codes(question):
        if text := catalog_text(conn, code, catalog):
            found[code] = [text]
    for hit in search_text_chunks(conn, to_pgvector(encode([question])[0]), top_k=60):
        # Objectives are keyed "ITSC 3160#LO1"; they belong to their course.
        key = hit["source_key"].split("#")[0]
        number = key.split()[-1]
        if hit["source_type"] in ("course", "syllabus_course", "syllabus_objective") and number[:1] in "56789":
            continue  # the app searches an undergraduate's own level only
        if key not in found and len(found) == MAX_ITEMS:
            continue
        text = catalog_text(conn, key, catalog) if hit["source_type"] == "course" else _clip(hit["chunk_text"])
        if text and text not in found.setdefault(key, []):
            found[key].append(text)
    return [{"id": key, "kind": "text", "text": " ".join(texts)} for key, texts in found.items()]


def open_session(api, path):
    """(session id, parsed audit)."""
    if path.endswith(".json"):
        audit, session = json.loads(Path(path).read_text(encoding="utf-8")), uuid.uuid4().hex
        save_audit(session, audit)
        return session, audit
    with open(path, "rb") as handle:
        body = api.post("/audit", files={"file": ("audit.pdf", handle, "application/pdf")}).raise_for_status().json()
    return body["session_id"], body["audit"]


def provenance(*files):
    """What was run, so a result file can be traced to its inputs."""
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        releases = dict(conn.execute("SELECT source, release FROM ingest_runs ORDER BY source").fetchall())
    return {"run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": git,
            # Line endings differ between Windows and Linux checkouts, so they are normalized.
            "sha256": {Path(f).name: hashlib.sha256(Path(f).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for f in files},
            "database_releases": releases}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("audit")
    parser.add_argument("--out", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    items = json.loads((Path(__file__).parent / "rag_questions.json").read_text(encoding="utf-8"))["items"]

    api = httpx.Client(base_url=args.api, timeout=300)
    session, audit = open_session(api, args.audit)
    context = student_context(audit)
    results = []

    def record(item, arm, answer, evidence, started, raw=None):
        checked = check_citations(answer, evidence) if arm != "no_rag" else {}
        results.append({"id": item["id"], "category": item["category"], "arm": arm, "question": item["question"],
                        "answer": answer, "raw_answer": raw, "evidence": evidence,
                        "unknown_citations": checked.get("unknown_citations"), "seconds": round(time.time() - started, 1)})
        print(f"{item['id']} {arm:6} {answer[:110]!r}", flush=True)

    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            for item in items:
                question = item["question"]
                started = time.time()
                about = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in context.items())
                answer = generate([{"role": "system", "content": NO_RAG_PROMPT},
                                   {"role": "user", "content": f"Student context: {about}\n\nQuestion: {question}"}])
                record(item, "no_rag", answer, [], started)

                started = time.time()
                evidence = text_evidence(conn, question, catalog_for(audit))
                raw = generate(build_messages(question, evidence, context))
                record(item, "text", keep_cited(raw), evidence, started, raw)

                started = time.time()
                body = api.post("/explain", json={"session_id": session, "soc_codes": [item["soc"]],
                                                  "question": question}).raise_for_status().json()
                record(item, "kg", body["answer"], body["evidence"], started)
    finally:
        api.delete(f"/audit/{session}")
    Path(args.out).write_text(json.dumps({"model": model_name(), "temperature": 0.1,
        "provenance": provenance(Path(__file__), Path(__file__).parent / "rag_questions.json", args.audit),
        "results": results}, indent=1, ensure_ascii=False),
                              encoding="utf-8")


if __name__ == "__main__":
    main()

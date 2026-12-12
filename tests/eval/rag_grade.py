"""Blind grading for rag_compare.py results.

    python tests/eval/rag_grade.py tidy raw.json results.json       # group a run by question; evidence goes to results_evidence.json
    python tests/eval/rag_grade.py sheet results.json grades.csv    # shuffled answers, baseline hidden
    python tests/eval/rag_grade.py score results.json grades.csv    # tables, after the sheet is filled in
    python tests/eval/rag_grade.py label results.json grades.csv    # after grading: name the baselines, sort by question

sheet and score read tests/eval/rag_questions.json; add a questions file as a last argument for another set
(graph_compare.py results use tests/eval/graph_questions.json).

In the sheet, fill in:
  verdict     correct, partial or wrong, judged against correct_if (refusing an answerable question is wrong)
  fabricated  yes if the answer states something false or invented (a course, prerequisite, fact), else no
  note        why
Give a second person a fresh sheet; `score` on each shows whether the conclusion holds.
"""

import csv
import hashlib
import json
import re
import sys
from math import comb, sqrt
from pathlib import Path

ARMS = {"no_rag": "No RAG", "text": "Text-only RAG", "kg": "KG-grounded RAG", "graph": "KG traversal (new)"}
NEEDS_HUMAN = ["verdict", "fabricated", "note"]


def load(path):
    """Flat list of answers, from a raw rag_compare.py run or a tidied file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "results" in data:
        return data["results"]
    return [{"id": q["id"], "question": q["question"], "arm": arm, "answer": q["answers"][label]["answer"]}
            for q in data["questions"] for arm, label in ARMS.items() if label in q["answers"]]


def tidy(raw, out):
    data = json.loads(Path(raw).read_text(encoding="utf-8"))
    if "results" not in data:
        sys.exit(f"{raw} is already tidied")
    answers = {(r["id"], r["arm"]): r for r in data.pop("results")}
    grouped, evidence = [], []
    for (qid, arm), first in answers.items():
        if arm != "no_rag":
            continue
        group = {}
        for key, label in ARMS.items():
            if (qid, key) not in answers:
                continue
            r = answers[qid, key]
            group[label] = {"answer": r["answer"]}
            if (r["raw_answer"] or r["answer"]).lower().strip(" .") != r["answer"].lower().strip(" ."):
                group[label]["before_citation_filter"] = r["raw_answer"]
            if r.get("route"):
                group[label]["graph_query"] = {k: r["route"][k] for k in ("query", "concept")}
        grouped.append({"id": qid, "category": first["category"], "question": first["question"], "answers": group})
        evidence.append({"id": qid, "question": first["question"],
                         "evidence": {label: answers[qid, key]["evidence"] for key, label in ARMS.items()
                                      if key != "no_rag" and (qid, key) in answers}})
    out = Path(out)
    for path, content in ((out, {"questions": grouped, **data}), (out.with_name(out.stem + "_evidence.json"), {"questions": evidence})):
        path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def label(results, path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        grades = {row["blind_id"]: row for row in csv.DictReader(handle)}
    rows = [{"question_id": r["id"], "baseline": ARMS[r["arm"]], **grades[blind_id(r)]} for r in results]
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, rows[0])
        writer.writeheader()
        writer.writerows(rows)


def blind_id(result):
    return hashlib.sha256(f"{result['id']}|{result['arm']}|blind".encode()).hexdigest()[:8]


def wilson(k, n):
    """95% confidence interval for k of n."""
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / (1 + z * z / n)), min(1.0, (mid + half) / (1 + z * z / n))


def mcnemar(a, b):
    """Exact two-sided p for paired right/wrong lists, and the two disagreement counts."""
    only_a = sum(x and not y for x, y in zip(a, b))
    only_b = sum(y and not x for x, y in zip(a, b))
    n = only_a + only_b
    return only_a, only_b, min(1.0, 2 * sum(comb(n, i) for i in range(min(only_a, only_b) + 1)) / 2 ** n)


def sheet(results, questions, path):
    if Path(path).exists():
        sys.exit(f"{path} exists; not overwriting grades")
    rows = []
    for r in sorted(results, key=blind_id):
        # Course codes stay readable: some answers name their course only in the citation. Other
        # citations (skill and career IDs) would show which baseline it was.
        answer = re.sub(r"\[((?:[A-Z]{2,5} \d{4}[A-Z]?(?:[,;]\s*)?)+)\]", r"(\1)", r["answer"])
        answer = re.sub(r"\s*\[[^\[\]]+\]", "", answer)
        rows.append({"blind_id": blind_id(r), "question": r["question"], "correct_if": correct_if(questions[r["id"]]),
                     "answer": answer, **dict.fromkeys(NEEDS_HUMAN, "")})
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, rows[0])
        writer.writeheader()
        writer.writerows(rows)


def correct_if(question):
    """The written criterion, or for graph_questions.json the answer key the graph gives."""
    if "correct_if" in question:
        return question["correct_if"]
    key = question["answer_key"]
    if not key:
        return "No course is recorded; saying so, or naming real courses that teach the groundwork, is correct."
    return "Courses (via): " + "; ".join(f"{code} ({', '.join(dict.fromkeys(p[0] for p in paths))})" for code, paths in key.items())


def score(results, questions, path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        grades = {row["blind_id"]: row for row in csv.DictReader(handle)}
    for r in results:
        r.update({k: grades[blind_id(r)][k].strip().lower() for k in ("verdict", "fabricated")})
        if r["verdict"] not in ("correct", "partial", "wrong") or r["fabricated"] not in ("yes", "no"):
            sys.exit(f"{blind_id(r)} is not graded")
    by_arm = {arm: [r for r in results if r["arm"] == arm] for arm in ARMS if any(r["arm"] == arm for r in results)}

    print("| Baseline | Correct | 95% CI | Partial | Wrong | Fabricated |\n|:--|:--|:--|:--|:--|:--|")
    for arm, rows in by_arm.items():
        count = lambda v: sum(r["verdict"] == v for r in rows)  # noqa: E731
        low, high = wilson(count("correct"), len(rows))
        print(f"| {ARMS[arm]} | {count('correct')}/{len(rows)} | {low:.0%}-{high:.0%} | {count('partial')} | {count('wrong')} "
              f"| {sum(r['fabricated'] == 'yes' for r in rows)} |")

    print("\n| Correct by question type | " + " | ".join(ARMS[a] for a in by_arm) + " |\n|:--|" + ":--|" * len(by_arm))
    groups = {c: [q for q in questions.values() if q["category"] == c] for c in dict.fromkeys(q["category"] for q in questions.values())}
    groups["(needs the student's audit)"] = [q for q in questions.values() if q.get("needs_audit")]
    groups["(everything else)"] = [q for q in questions.values() if not q.get("needs_audit")]
    for name, members in groups.items():
        if not members or len(members) == len(questions):
            continue
        ids = {q["id"] for q in members}
        cells = [f"{sum(r['verdict'] == 'correct' for r in rows if r['id'] in ids)}/{len(ids)}" for rows in by_arm.values()]
        print(f"| {name} | " + " | ".join(cells) + " |")

    print()
    right = {arm: {r["id"]: r["verdict"] == "correct" for r in rows} for arm, rows in by_arm.items()}
    pairs = (("kg", "no_rag"), ("kg", "text"), ("text", "no_rag"), ("graph", "no_rag"), ("graph", "text"), ("graph", "kg"))
    for a, b in (pair for pair in pairs if set(pair) <= set(by_arm)):
        only_a, only_b, p = mcnemar([right[a][i] for i in questions], [right[b][i] for i in questions])
        print(f"{ARMS[a]} vs {ARMS[b]}: {only_a} questions only the first got right, {only_b} only the second; "
              f"exact McNemar p = {p:.3g}")


if __name__ == "__main__":
    assert mcnemar([1] * 6, [0] * 6)[2] == 2 / 64 and mcnemar([1, 0], [0, 1])[2] == 1.0
    if len(sys.argv) not in (4, 5) or sys.argv[1] not in ("tidy", "sheet", "score", "label"):
        sys.exit(__doc__)
    command, results, path = sys.argv[1:4]
    questions_file = Path(sys.argv[4]) if len(sys.argv) == 5 else Path(__file__).parent / "rag_questions.json"
    if command == "tidy":
        tidy(results, path)
    elif command == "label":
        label(load(results), path)
    else:
        questions = {q["id"]: q for q in json.loads(questions_file.read_text(encoding="utf-8"))["items"]}
        {"sheet": sheet, "score": score}[command](load(results), questions, path)

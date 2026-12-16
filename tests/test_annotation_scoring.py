"""Tests for ai/evaluation/annotation/score.py.

Run from the repo root:
    python -m pytest tests/test_annotation_scoring.py
"""

import csv
import json
import math
import shutil
from pathlib import Path

from ai.evaluation.annotation.score import consensus, kappa, score, stratified, wilson

EVAL = Path(__file__).resolve().parent / "eval" / "annotation"


def test_kappa_matches_worked_example():
    # 150 both correct, 18 A-correct/B-incorrect, 12 the reverse, 20 both incorrect
    pairs = ([("c", "c")] * 150 + [("c", "i")] * 18 + [("i", "c")] * 12 + [("i", "i")] * 20)
    assert abs(kappa(pairs) - 0.4805) < 0.001
    assert kappa([("c", "c"), ("i", "i")]) == 1.0
    assert math.isnan(kappa([("c", "c")] * 5))  # chance agreement is 1: undefined


def test_wilson_contains_point_and_stays_in_range():
    lo, hi = wilson(20, 20)
    assert hi == 1.0 and 0.8 < lo < 1.0
    lo, hi = wilson(10, 20)
    assert lo < 0.5 < hi


def test_stratified_weights_by_population_not_sample():
    labels = {f"a{i}": "correct" for i in range(10)} | {f"b{i}": "incorrect" for i in range(10)}
    strata = {k: k[0] for k in labels}
    res = stratified(labels, strata, {"a": 900, "b": 100})
    assert abs(res["estimate"] - 0.9) < 1e-9  # sample is 50% correct, population 90%
    assert res["ci"][0] < 0.9 < res["ci"][1]


def test_consensus_treats_unsure_as_no_answer():
    a = {"1": {"label": "correct"}, "2": {"label": "correct"}, "3": {"label": "unsure"}, "4": {"label": "unsure"}}
    b = {"1": {"label": "correct"}, "2": {"label": "incorrect"}, "3": {"label": "incorrect"}, "4": {"label": "unsure"}}
    sets = consensus(a, b)
    assert sets["agreed_only"] == {"1": "correct"}
    assert sets["strict"] == {"1": "correct", "2": "incorrect", "3": "incorrect"}
    assert sets["lenient"] == {"1": "correct", "2": "correct", "3": "incorrect"}


def write_sheet(path, items, label_of):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "label", "error_type", "notes"])
        for i in items:
            lab = label_of(i)
            w.writerow([i, lab, "other" if lab == "incorrect" else "", ""])


def test_end_to_end_with_adjudication_round_trip(tmp_path):
    shutil.copytree(EVAL / "samples", tmp_path / "samples")
    returned = tmp_path / "returned"
    returned.mkdir()
    for task in ("triples", "links"):
        items = [r["item_id"] for r in csv.DictReader((tmp_path / "samples" / f"{task}.csv").open(encoding="utf-8-sig"))]
        disagree = set(items[:10])
        write_sheet(returned / f"annotator_A_{task}.csv", items, lambda i: "correct")
        write_sheet(returned / f"annotator_B_{task}.csv", items,
                    lambda i, d=disagree: "incorrect" if i in d else "correct")

    first = score(tmp_path)
    assert not first["triples"]["final"] and len(first["triples"]["adjudication"]["pending"]) == 10
    assert first["triples"]["agreement"]["raw_agreement"] == 0.95
    assert first["triples"]["precision"]["agreed_only"]["sample_judged"] == 190

    # settle every disagreement as incorrect
    for task in ("triples", "links"):
        adj = tmp_path / "results" / f"adjudication_{task}.xlsx"
        from openpyxl import load_workbook
        ws = load_workbook(adj).active
        header = [c.value for c in ws[1]]
        col = header.index("final_label") + 1
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=col, value="incorrect")
        ws.parent.save(adj)

    second = score(tmp_path)
    assert second["triples"]["final"] and second["links"]["final"]
    assert second["triples"]["precision"]["gold"]["sample_judged"] == 200
    assert second["triples"]["precision"]["gold"]["sample_correct"] == 190
    report = json.loads((tmp_path / "results" / "report.json").read_text(encoding="utf-8"))
    assert report["links"]["adjudication"]["state"] == "read"

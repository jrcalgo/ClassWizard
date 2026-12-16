"""Score the returned annotation sheets: agreement (Cohen's kappa) and precision.

Run from the repo root after both annotators return their sheets:

    python -m ai.evaluation.annotation.score

It reads ``tests/eval/annotation/returned/annotator_{A,B}_{triples,links}.xlsx``
(or ``.csv``) and the sample keys and manifest in ``tests/eval/annotation/samples/``, and
writes to ``tests/eval/annotation/results/``:

* ``report.md`` and ``report.json``: the numbers;
* ``adjudication_<task>.xlsx``: every item the annotators did not agree on
  (plus items both marked ``unsure``) with an empty ``final_label`` to fill in.

Fill ``final_label`` (and ``final_error_type`` when incorrect) and run the
script again: an adjudication file that already holds answers is read, never
overwritten, and once every row has a ``final_label`` the report's precision
is final instead of provisional.

Definitions (see GUIDELINES.md):

* Kappa is computed on the annotators' independent labels, before adjudication.
  The headline is the binary kappa over items both labelled correct/incorrect;
  the three-category kappa (``unsure`` as its own category) is also given.
* Precision = correct / (correct + incorrect); ``unsure`` is left out.
  The headline precision weights each stratum by its share of the population
  (``population_N_h`` in manifest.json), so it estimates the whole graph, not
  the sample. Per-stratum and per-group figures are unweighted, with Wilson
  intervals.

Standard library plus openpyxl (only to read and write .xlsx).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter
from pathlib import Path

from .build_samples import ANNOTATORS, LABELS, LINK_ERRORS, TRIPLE_ERRORS, write_csv, write_xlsx

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EVAL = REPO_ROOT / "tests" / "eval" / "annotation"
TASKS = {"triples": TRIPLE_ERRORS, "links": LINK_ERRORS}
DEFINITE = ("correct", "incorrect")
BOOTSTRAP = 2000
BOOT_SEED = 20261217
Z = 1.959964

ALIASES = {"1": "correct", "yes": "correct", "y": "correct", "true": "correct",
           "0": "incorrect", "no": "incorrect", "n": "incorrect", "false": "incorrect",
           "?": "unsure"}


# ---------------------------------------------------------------------------
# Reading and writing tables
# ---------------------------------------------------------------------------


def read_table(path: Path) -> list[dict]:
    """Rows of a .csv or .xlsx (first sheet) as dicts of stripped strings."""
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = [["" if v is None else str(v).strip() for v in r] for r in wb.active.iter_rows(values_only=True)]
        finally:
            wb.close()  # read-only mode keeps the file open (locked on Windows) until closed
    else:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = [[v.strip() for v in r] for r in csv.reader(fh)]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    header = rows[0]
    return [dict(zip(header, r + [""] * (len(header) - len(r)))) for r in rows[1:]]


def find_sheet(folder: Path, stem: str) -> Path | None:
    for suffix in (".xlsx", ".csv"):
        if (folder / f"{stem}{suffix}").exists():
            return folder / f"{stem}{suffix}"
    return None


def norm_label(value: str) -> str:
    value = (value or "").strip().lower()
    return ALIASES.get(value, value)


def read_labels(path: Path) -> dict[str, dict]:
    """item_id -> the sheet row, with label normalised; raises on unknown labels or duplicate ids."""
    out: dict[str, dict] = {}
    for row in read_table(path):
        item = row.get("item_id", "")
        if not item:
            continue
        if item in out:
            raise SystemExit(f"{path.name}: item {item} appears twice")
        label = norm_label(row.get("label", ""))
        if label and label not in LABELS:
            raise SystemExit(f"{path.name}: item {item} has unknown label {row.get('label')!r}")
        out[item] = row | {"label": label, "error_type": row.get("error_type", "").strip().lower(),
                           "notes": row.get("notes", "")}
    return out


def write_adjudication(path: Path, rows: list[dict], columns: list[str], errors: tuple[str, ...]) -> Path:
    """An .xlsx with dropdowns for final_label/final_error_type, or a .csv without openpyxl."""
    dropdowns = {"final_label": LABELS, "final_error_type": errors}
    if write_xlsx(path, rows, columns, dropdowns, title="adjudication"):
        return path
    write_csv(path.with_suffix(".csv"), rows, columns)
    return path.with_suffix(".csv")


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def kappa(pairs: list[tuple[str, str]]) -> float:
    """Cohen's kappa for two raters over any set of categories; nan when undefined."""
    n = len(pairs)
    if not n:
        return math.nan
    p_o = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    p_e = sum(ca[c] * cb[c] for c in set(ca) | set(cb)) / (n * n)
    return math.nan if p_e >= 1 else (p_o - p_e) / (1 - p_e)


def bootstrap_ci(pairs: list[tuple[str, str]], stat=kappa, reps: int = BOOTSTRAP,
                 seed: int = BOOT_SEED) -> tuple[float, float]:
    """95% percentile interval, resampling items with replacement."""
    if len(pairs) < 2:
        return (math.nan, math.nan)
    rng = random.Random(seed)
    values = sorted(v for v in (stat([pairs[rng.randrange(len(pairs))] for _ in pairs]) for _ in range(reps))
                    if not math.isnan(v))
    if not values:
        return (math.nan, math.nan)
    return (values[int(0.025 * (len(values) - 1))], values[int(0.975 * (len(values) - 1))])


def wilson(k: int, n: int) -> tuple[float, float]:
    if not n:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def landis_koch(k: float) -> str:
    if math.isnan(k):
        return "undefined"
    for bound, name in ((0, "poor"), (0.20, "slight"), (0.40, "fair"), (0.60, "moderate"),
                        (0.80, "substantial")):
        if k <= bound:
            return name
    return "almost perfect"


def stratified(labels: dict[str, str], strata: dict[str, str], population: dict[str, int]) -> dict:
    """Population-weighted precision over strata, with a normal 95% interval.

    ``labels`` maps item -> correct/incorrect (other items are ignored). The
    variance uses Agresti-Coull-adjusted proportions (so a stratum at 100% still
    adds uncertainty) and the finite-population correction (1 - n_h/N_h).
    Strata with no judged item are dropped and the weights renormalised.
    """
    per: dict[str, list[int]] = {h: [0, 0] for h in population}
    for item, label in labels.items():
        if label in DEFINITE and strata.get(item) in per:
            per[strata[item]][0] += label == "correct"
            per[strata[item]][1] += 1
    used = {h: N for h, N in population.items() if per[h][1]}
    total = sum(used.values())
    if not total:
        return {"estimate": math.nan, "ci": (math.nan, math.nan), "n": 0, "dropped_strata": sorted(population)}
    estimate = variance = 0.0
    for h, N in used.items():
        k, n = per[h]
        w = N / total
        estimate += w * k / n
        p_adj = (k + 2) / (n + 4)
        variance += w * w * p_adj * (1 - p_adj) / n * max(0.0, 1 - n / N)
    half = Z * math.sqrt(variance)
    return {"estimate": estimate, "ci": (max(0.0, estimate - half), min(1.0, estimate + half)),
            "n": sum(per[h][1] for h in used), "dropped_strata": sorted(set(population) - set(used))}


def group_precision(labels: dict[str, str], groups: dict[str, str]) -> dict[str, dict]:
    """Unweighted precision per group with Wilson intervals."""
    counts: dict[str, list[int]] = {}
    for item, label in labels.items():
        if label in DEFINITE and item in groups:
            c = counts.setdefault(groups[item], [0, 0])
            c[0] += label == "correct"
            c[1] += 1
    return {g: {"correct": k, "judged": n, "precision": k / n, "ci": wilson(k, n)}
            for g, (k, n) in sorted(counts.items())}


# ---------------------------------------------------------------------------
# Scoring one task
# ---------------------------------------------------------------------------


def consensus(a: dict[str, dict], b: dict[str, dict]) -> dict[str, dict[str, str]]:
    """Pre-adjudication label sets: agreed-only, strict and lenient.

    unsure is treated as no answer: strict calls an item correct only when every
    definite answer is correct; lenient when any is.
    """
    agreed, strict, lenient = {}, {}, {}
    for item in a:
        la, lb = a[item]["label"], b[item]["label"]
        definite = [x for x in (la, lb) if x in DEFINITE]
        if la == lb and la in DEFINITE:
            agreed[item] = la
        if definite:
            strict[item] = "correct" if all(x == "correct" for x in definite) else "incorrect"
            lenient[item] = "correct" if any(x == "correct" for x in definite) else "incorrect"
    return {"agreed_only": agreed, "strict": strict, "lenient": lenient}


def needs_adjudication(la: str, lb: str) -> bool:
    return la != lb or la == "unsure"


def item_text(task: str, sheet_row: dict) -> tuple[str, str]:
    if task == "triples":
        return sheet_row.get("statement", ""), sheet_row.get("syllabus_context", "")
    item = f'{sheet_row.get("syllabus_concept", "")} -> {sheet_row.get("onet_term", "")} ({sheet_row.get("onet_kind", "")})'
    context = f'O*NET: {sheet_row.get("onet_description", "")}\nCourses: {sheet_row.get("example_courses", "")}'
    return item, context


def score_task(task: str, eval_dir: Path, returned: Path, out: Path, manifest: dict) -> dict:
    errors = TASKS[task]
    key = {r["item_id"]: r for r in read_table(eval_dir / "samples" / f"{task}.csv")}
    labels = []
    for annotator in ANNOTATORS:
        path = find_sheet(returned, f"{annotator}_{task}")
        if path is None:
            raise SystemExit(f"missing {annotator}_{task}.xlsx/.csv in {returned}")
        got = read_labels(path)
        if set(got) != set(key):
            raise SystemExit(f"{path.name}: items differ from the sample "
                             f"(missing {sorted(set(key) - set(got))[:5]}, extra {sorted(set(got) - set(key))[:5]})")
        labels.append(got)
    a, b = labels
    sheet_rows = a  # the returned sheet keeps the item text and context
    strata = {i: r["stratum"] for i, r in key.items()}
    population = manifest[task]["population_N_h"]

    blank = {ANNOTATORS[0]: sorted(i for i in a if not a[i]["label"]),
             ANNOTATORS[1]: sorted(i for i in b if not b[i]["label"])}
    both = [i for i in key if a[i]["label"] and b[i]["label"]]
    pairs3 = [(a[i]["label"], b[i]["label"]) for i in both]
    pairs2 = [p for p in pairs3 if p[0] in DEFINITE and p[1] in DEFINITE]
    table = Counter(pairs2)
    raw2 = sum(x == y for x, y in pairs2) / len(pairs2) if pairs2 else math.nan
    err_pairs = [(a[i]["error_type"] or "(none)", b[i]["error_type"] or "(none)") for i in both
                 if a[i]["label"] == b[i]["label"] == "incorrect"]
    agreement = {
        "items_both_labelled": len(both),
        "items_both_definite": len(pairs2),
        "raw_agreement_3cat": sum(x == y for x, y in pairs3) / len(pairs3) if pairs3 else math.nan,
        "kappa_3cat": kappa(pairs3),
        "kappa_3cat_ci": bootstrap_ci(pairs3),
        "raw_agreement": raw2,
        "kappa": kappa(pairs2),
        "kappa_ci": bootstrap_ci(pairs2),
        "pabak": 2 * raw2 - 1 if pairs2 else math.nan,
        "table": {f"A_{x}|B_{y}": table[(x, y)] for x in DEFINITE for y in DEFINITE},
        "error_type_items": len(err_pairs),
        "error_type_raw_agreement": (sum(x == y for x, y in err_pairs) / len(err_pairs)) if err_pairs else math.nan,
        "error_type_kappa": kappa(err_pairs),
        "kappa_by_stratum": {},
    }
    agreement["interpretation"] = landis_koch(agreement["kappa"])
    for h in population:
        sub = [(a[i]["label"], b[i]["label"]) for i in both if strata[i] == h
               and a[i]["label"] in DEFINITE and b[i]["label"] in DEFINITE]
        agreement["kappa_by_stratum"][h] = {"n": len(sub), "raw": (sum(x == y for x, y in sub) / len(sub)) if sub else math.nan,
                                            "kappa": kappa(sub)}

    # Adjudication: read answers if the file has any, otherwise (re)write it.
    adj_items = [i for i in sorted(key) if needs_adjudication(a[i]["label"], b[i]["label"])]
    adj_path = find_sheet(out, f"adjudication_{task}")
    final: dict[str, dict] = {}
    if adj_path is not None:
        for row in read_table(adj_path):
            if row.get("item_id") and row.get("final_label", "").strip():
                lab = norm_label(row["final_label"])
                if lab not in LABELS:
                    raise SystemExit(f"{adj_path.name}: item {row['item_id']} has unknown final_label {row['final_label']!r}")
                final[row["item_id"]] = {"label": lab, "error_type": row.get("final_error_type", "").strip().lower()}
    if not final:
        cols = ["item_id", "stratum", "item", "A_label", "A_error_type", "A_notes", "B_label", "B_error_type",
                "B_notes", "final_label", "final_error_type", "adjudication_notes", "context"]
        rows = []
        for i in adj_items:
            text, context = item_text(task, sheet_rows.get(i, {}))
            rows.append({"item_id": i, "stratum": strata[i], "item": text, "context": context,
                         "A_label": a[i]["label"] or "(blank)", "A_error_type": a[i]["error_type"], "A_notes": a[i]["notes"],
                         "B_label": b[i]["label"] or "(blank)", "B_error_type": b[i]["error_type"], "B_notes": b[i]["notes"]})
        adj_path = write_adjudication(out / f"adjudication_{task}.xlsx", rows, cols, errors)
        adj_state = "written"
    else:
        adj_state = "read"
    pending = sorted(i for i in adj_items if i not in final)

    # Gold labels: the agreed label, else the adjudicated one.
    gold, gold_error = {}, {}
    for i in key:
        if not needs_adjudication(a[i]["label"], b[i]["label"]):
            same = a[i]["error_type"] == b[i]["error_type"]
            gold[i], gold_error[i] = a[i]["label"], a[i]["error_type"] if same else "(annotators named different types)"
        elif i in final:
            gold[i], gold_error[i] = final[i]["label"], final[i]["error_type"]
    for i in list(gold):
        if gold[i] not in DEFINITE:
            del gold[i]

    sets = consensus(a, b)
    sets["annotator_A_alone"] = {i: a[i]["label"] for i in a if a[i]["label"] in DEFINITE}
    sets["annotator_B_alone"] = {i: b[i]["label"] for i in b if b[i]["label"] in DEFINITE}
    sets["gold"] = gold
    precision = {name: stratified(lab, strata, population) for name, lab in sets.items()}
    for name, lab in sets.items():
        k = sum(v == "correct" for v in lab.values())
        precision[name]["sample_correct"], precision[name]["sample_judged"] = k, len(lab)

    breakdowns = {"stratum": group_precision(gold, strata)}
    if task == "triples":
        breakdowns["confidence"] = group_precision(gold, {i: r["confidence"] for i, r in key.items()})
        breakdowns["inferred"] = group_precision(gold, {i: r["inferred"] for i, r in key.items()})
    else:
        breakdowns["onet_kind"] = group_precision(gold, {i: sheet_rows.get(i, {}).get("onet_kind", "") for i in key})
    errors_found = Counter(e or "(none)" for i, e in gold_error.items() if gold.get(i) == "incorrect")

    return {
        "items": len(key),
        "blank_labels": blank,
        "label_counts": {ANNOTATORS[0]: dict(Counter(x["label"] or "(blank)" for x in a.values())),
                         ANNOTATORS[1]: dict(Counter(x["label"] or "(blank)" for x in b.values()))},
        "agreement": agreement,
        "adjudication": {"file": adj_path.name, "state": adj_state, "items": len(adj_items),
                         "answered": len(adj_items) - len(pending), "pending": pending},
        "final": not pending,
        "precision": precision,
        "breakdowns": breakdowns,
        "gold_error_types": dict(errors_found.most_common()),
        "population_N_h": population,
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def pct(x: float) -> str:
    return "n/a" if x is None or math.isnan(x) else f"{100 * x:.1f}%"


def num(x: float) -> str:
    return "n/a" if x is None or math.isnan(x) else f"{x:.3f}"


def ci(pair, fmt=pct) -> str:
    return f"[{fmt(pair[0])}, {fmt(pair[1])}]"


TITLES = {"triples": "Syllabus triples", "links": "Concept-to-O*NET links"}
PRECISION_ROWS = [
    ("gold", "Final (agreed + adjudicated)"),
    ("agreed_only", "Items both agree on"),
    ("strict", "Strict: correct only if every definite answer says so"),
    ("lenient", "Lenient: correct if any definite answer says so"),
    ("annotator_A_alone", "Annotator A's labels alone"),
    ("annotator_B_alone", "Annotator B's labels alone"),
]


def render(results: dict, manifest: dict) -> str:
    out = ["# Knowledge-graph annotation results", ""]
    out.append(f"Sample seed {manifest['seed']}; annotators {', '.join(ANNOTATORS)}. "
               "Generated by `python -m ai.evaluation.annotation.score`.")
    out.append("")
    out.append("| Task | Items | Cohen's κ (95% CI) | Raw agreement | PABAK | Precision, population-weighted (95% CI) | Status |")
    out.append("|:--|--:|:--|--:|--:|:--|:--|")
    for task, r in results.items():
        g, ag = r["precision"]["gold"], r["agreement"]
        status = "final" if r["final"] else f"provisional ({len(r['adjudication']['pending'])} to adjudicate)"
        out.append(f"| {TITLES[task]} | {r['items']} | {num(ag['kappa'])} {ci(ag['kappa_ci'], num)} "
                   f"({ag['interpretation']}) | {pct(ag['raw_agreement'])} | {num(ag['pabak'])} | "
                   f"{pct(g['estimate'])} {ci(g['ci'])} | {status} |")
    out.append("")
    for task, r in results.items():
        ag = r["agreement"]
        out += [f"## {TITLES[task]}", ""]
        out.append("Labels returned: " + "; ".join(
            f"{name}: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())) for name, c in r["label_counts"].items()))
        out.append("")
        out += ["### Agreement (independent labels, before adjudication)", ""]
        out.append(f"- Binary κ (items both marked correct/incorrect, n = {ag['items_both_definite']}): "
                   f"**{num(ag['kappa'])}** {ci(ag['kappa_ci'], num)}, {ag['interpretation']}; "
                   f"raw agreement {pct(ag['raw_agreement'])}; PABAK {num(ag['pabak'])}.")
        out.append(f"- Three-category κ (unsure as its own category, n = {ag['items_both_labelled']}): "
                   f"{num(ag['kappa_3cat'])} {ci(ag['kappa_3cat_ci'], num)}; raw agreement {pct(ag['raw_agreement_3cat'])}.")
        out.append(f"- Error type, on the {ag['error_type_items']} items both marked incorrect: raw agreement "
                   f"{pct(ag['error_type_raw_agreement'])}, κ {num(ag['error_type_kappa'])}.")
        out.append("")
        t = ag["table"]
        out += ["| | B correct | B incorrect |", "|:--|--:|--:|",
                f"| **A correct** | {t['A_correct|B_correct']} | {t['A_correct|B_incorrect']} |",
                f"| **A incorrect** | {t['A_incorrect|B_correct']} | {t['A_incorrect|B_incorrect']} |", ""]
        out += ["| Stratum | n | Raw agreement | κ |", "|:--|--:|--:|--:|"]
        for h, s in ag["kappa_by_stratum"].items():
            out.append(f"| {h} | {s['n']} | {pct(s['raw'])} | {num(s['kappa'])} |")
        out.append("")
        adj = r["adjudication"]
        out += ["### Precision", ""]
        out.append(f"Adjudication: {adj['answered']} of {adj['items']} items settled (`{adj['file']}`)."
                   + ("" if r["final"] else " Until all are settled, the final row covers only agreed and settled items; "
                      "strict and lenient bound the answer."))
        out.append("")
        out += ["| Label set | Judged | Correct in sample | Population-weighted precision | 95% CI |",
                "|:--|--:|--:|--:|:--|"]
        for key, name in PRECISION_ROWS:
            p = r["precision"][key]
            raw = p["sample_correct"] / p["sample_judged"] if p["sample_judged"] else math.nan
            out.append(f"| {name} | {p['sample_judged']} | {pct(raw)} | {pct(p['estimate'])} | {ci(p['ci'])} |")
        out.append("")
        for name, groups in r["breakdowns"].items():
            out += [f"Precision by {name} (final labels, unweighted, Wilson 95% CI):", "",
                    f"| {name} | Judged | Precision | 95% CI |", "|:--|--:|--:|:--|"]
            for g, s in groups.items():
                out.append(f"| {g} | {s['judged']} | {pct(s['precision'])} | {ci(s['ci'])} |")
            out.append("")
        if r["gold_error_types"]:
            out.append("Error types among final incorrect items: "
                       + ", ".join(f"{k} {v}" for k, v in r["gold_error_types"].items()) + ".")
            out.append("")
    out += ["## Method", "",
            "- Cohen's κ = (p_o − p_e) / (1 − p_e), computed on the two annotators' independent labels. "
            "Intervals are 95% percentile bootstrap over items (2,000 resamples, fixed seed). "
            "Landis & Koch bands. PABAK = 2 × raw agreement − 1, shown because κ drops when most items are correct.",
            "- Precision = correct / (correct + incorrect); `unsure` is excluded. The headline weights each stratum "
            "by its population share N_h / N; its interval is a normal interval with Agresti-Coull-adjusted "
            "stratum proportions and the finite-population correction.",
            "- Final labels: the shared label when both annotators agree; otherwise the adjudicated `final_label`. "
            "Items both marked `unsure` also go to adjudication.",
            "- Per-stratum and per-group precision are unweighted sample figures with Wilson intervals.",
            "- Limits: precision only (no recall); annotators judged from syllabus records and catalog text, "
            "not full course materials; links are distinct (concept, O*NET term) pairs.", ""]
    return "\n".join(out)


def clean(obj):
    """JSON-safe copy: tuples to lists, nan to None."""
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    return obj


def score(eval_dir: Path = DEFAULT_EVAL, returned: Path | None = None, out: Path | None = None) -> dict:
    returned = returned or eval_dir / "returned"
    out = out or eval_dir / "results"
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((eval_dir / "samples" / "manifest.json").read_text(encoding="utf-8"))
    results = {task: score_task(task, eval_dir, returned, out, manifest) for task in TASKS}
    (out / "report.json").write_text(json.dumps(clean(results), indent=2), encoding="utf-8")
    (out / "report.md").write_text(render(results, manifest), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--eval-dir", type=Path, default=DEFAULT_EVAL, help="holds samples/ and returned/")
    parser.add_argument("--returned", type=Path, help="returned sheets (default: <eval-dir>/returned)")
    parser.add_argument("--out", type=Path, help="results folder (default: <eval-dir>/results)")
    args = parser.parse_args(argv)
    results = score(args.eval_dir, args.returned, args.out)
    for task, r in results.items():
        ag, g = r["agreement"], r["precision"]["gold"]
        print(f"{task}: kappa {num(ag['kappa'])} {ci(ag['kappa_ci'], num)}, raw agreement {pct(ag['raw_agreement'])}, "
              f"precision {pct(g['estimate'])} {ci(g['ci'])}, "
              f"adjudication {r['adjudication']['answered']}/{r['adjudication']['items']} ({r['adjudication']['file']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

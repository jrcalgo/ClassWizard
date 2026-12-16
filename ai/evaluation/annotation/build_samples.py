"""Draw the stratified annotation samples and write one sheet per annotator.

Two populations are sampled (see tests/eval/annotation/GUIDELINES.md):

  triples  data/uncc-courses/syllabi/valid_triples_for_postgres.csv
           stratified by predicate (covers, part_of, prerequisite_for, ...)
  links    data/lake/gold/term_links (written by the Spark Gold step)
           stratified by kind and similarity band

Every stratum is a simple random sample with a fixed seed, so the same inputs
always give the same items. A separate pilot set is drawn from what is left.
Scores the annotators must not see (confidence, similarity, inferred status)
are kept in the master sample files only, never in the annotator sheets.

Outputs (default tests/eval/annotation/):
  samples/triples.csv, samples/links.csv, samples/pilot.csv   master files
  samples/manifest.json   seed, input fingerprints, stratum sizes N_h and n_h
  sheets/<annotator>_{triples,links,pilot}.csv   (and .xlsx if openpyxl exists)

Run from the repo root (needs pyarrow for the Parquet link table):
    python -m ai.evaluation.annotation.build_samples
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import zipfile
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TRIPLES = REPO_ROOT / "data" / "uncc-courses" / "syllabi" / "valid_triples_for_postgres.csv"
# A frozen copy of the four lake tables used here (gold/term_links, gold/career_terms,
# silver/courses, silver/course_concepts). The backend reruns Spark on boot and
# rewrites data/lake in place, so sampling from the live lake is not repeatable.
DEFAULT_LAKE = REPO_ROOT / "data" / "lake" / "annotation_snapshot"
DEFAULT_RECORDS = REPO_ROOT / "data" / "_datasets" / "uncc-courses" / "syllabi" / "syllabus-records.zip"
DEFAULT_ONET = REPO_ROOT / "data" / "_datasets" / "onet" / "raw_onet_data" / "db_31_0_csv"
DEFAULT_OUT = REPO_ROOT / "tests" / "eval" / "annotation"

SEED = 20261217
ANNOTATORS = ("annotator_A", "annotator_B")

# Sample size per stratum (n_h). Strata are reweighted by population size when scoring.
TRIPLE_PLAN = {"covers": 80, "part_of": 30, "prerequisite_for": 30, "used_for": 30, "is_subclass_of": 30}
LINK_PLAN = {"semantic_055_065": 27, "semantic_065_075": 27, "semantic_075_up": 26, "technology_exact": 20}
PILOT_TRIPLE_PLAN = {"covers": 2, "part_of": 2, "prerequisite_for": 2, "used_for": 2, "is_subclass_of": 2}
PILOT_LINK_PLAN = {"semantic_055_065": 3, "semantic_065_075": 3, "semantic_075_up": 2, "technology_exact": 2}

LABELS = ("correct", "incorrect", "unsure")
TRIPLE_ERRORS = ("not_taught", "wrong_relation", "wrong_direction", "junk_concept", "other")
LINK_ERRORS = ("unrelated", "too_weak", "wrong_sense", "other")

VERB = {
    "covers": "covers",
    "prerequisite_for": "is a prerequisite for",
    "part_of": "is part of",
    "is_subclass_of": "is a kind of",
    "used_for": "is used for",
}

MAX_CONTEXT = 3500  # characters of syllabus text per row; the full record is in the zip


# ---------------------------------------------------------------------------
# Sampling
# ---------------------------------------------------------------------------


def link_stratum(similarity: float, course_term: str, onet_term: str, technology_terms: set[str]) -> str:
    """Technology links are exact name matches; everything else is banded by similarity."""
    if course_term == onet_term and onet_term in technology_terms:
        return "technology_exact"
    if similarity < 0.65:
        return "semantic_055_065"
    if similarity < 0.75:
        return "semantic_065_075"
    return "semantic_075_up"


def stratified_sample(rows: list[dict], plan: dict[str, int], seed: str, key) -> list[dict]:
    """Simple random sample of plan[h] rows from each stratum h (all rows if fewer)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["stratum"]].append(row)
    rng = random.Random(seed)
    chosen = []
    for stratum in sorted(plan):
        members = sorted(groups.get(stratum, []), key=key)  # stable order before sampling
        chosen.extend(rng.sample(members, min(plan[stratum], len(members))))
    return chosen


def population_sizes(rows: list[dict]) -> dict[str, int]:
    sizes: dict[str, int] = defaultdict(int)
    for row in rows:
        sizes[row["stratum"]] += 1
    return dict(sorted(sizes.items()))


def assign_ids(rows: list[dict], prefix: str, seed: str) -> None:
    """Ids in shuffled order, so an id never reveals the stratum."""
    order = list(rows)
    random.Random(seed).shuffle(order)
    width = len(str(len(order)))
    for i, row in enumerate(order, 1):
        row["item_id"] = f"{prefix}{i:0{width}d}"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def display(path: Path) -> str:
    """Repo-relative when possible, so the manifest carries no home folder."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    paths = sorted(p for p in path.rglob("*.parquet")) if path.is_dir() else [path]
    for p in paths:
        digest.update(p.read_bytes())
    return digest.hexdigest()


def load_triples(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["stratum"] = row["predicate"]
        row["course_key"] = row["filename"].removesuffix(".pdf")  # ACCT_2121
        row["inferred"] = "nferred" in row["evidence"]  # build_triples marks inferred ends in evidence
    return rows


def read_parquet(path: Path) -> list[dict]:
    import pyarrow.parquet as pq  # only needed here; keeps the module importable without it

    return pq.read_table(path).to_pylist()


def load_links(lake: Path) -> tuple[list[dict], dict[str, dict]]:
    terms: dict[str, dict] = {}
    for row in read_parquet(lake / "gold" / "career_terms"):
        entry = terms.setdefault(row["term_key"], {"term": row["term"], "kinds": set()})
        entry["kinds"].add(row["kind"])
    technology = {k for k, v in terms.items() if "technology" in v["kinds"]}
    rows = read_parquet(lake / "gold" / "term_links")
    if not rows or not terms:
        raise SystemExit(f"No links or career terms under {lake}; was the lake being rewritten?")
    for row in rows:
        row["stratum"] = link_stratum(row["similarity"], row["course_term"], row["onet_term"], technology)
    return rows, terms


KIND_PREFIX = {"skill": ("2.A", "2.B"), "knowledge": ("2.C",)}  # O*NET content-model element ids


def load_onet_descriptions(onet_dir: Path) -> tuple[dict[tuple[str, str], str], dict[str, str]]:
    """(name, skill|knowledge) -> official description; technology name -> O*NET category.

    Some names are shared ("Mathematics" is both a skill and a knowledge area;
    "Engineering and Technology" is a heading and an element), so the kind picks
    the element and the most specific (longest) id wins.
    """
    described: dict[tuple[str, str], tuple[str, str]] = {}
    with (onet_dir / "content_model_reference.csv").open(newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            element_id = r["Element ID"].strip()
            for kind, prefixes in KIND_PREFIX.items():
                key = (r["Element Name"].strip().lower(), kind)
                if element_id.startswith(prefixes) and len(element_id) >= len(described.get(key, ("",))[0]):
                    described[key] = (element_id, r["Description"].strip())
    categories: dict[str, str] = {}
    with (onet_dir / "software_skills.csv").open(newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            categories.setdefault(r["Workplace Example"].strip().lower(), r["Element Name"].strip())
    return {key: value[1] for key, value in described.items()}, categories


def load_courses(lake: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Course code -> catalog title; concept term_key -> courses whose syllabus covers it."""
    titles = {r["course_code"]: r["title"] or "" for r in read_parquet(lake / "silver" / "courses")}
    courses_for: dict[str, set[str]] = defaultdict(set)
    for r in read_parquet(lake / "silver" / "course_concepts"):
        courses_for[r["term_key"]].add(r["course_code"])
    return titles, {k: sorted(v) for k, v in courses_for.items()}


# ---------------------------------------------------------------------------
# What the annotators see
# ---------------------------------------------------------------------------


def syllabus_context(record: dict | None, title: str = "") -> str:
    """Syllabus text an annotator can check a triple against.

    The record's per-unit "concepts" lists are left out: they are the extractor's
    own output, so checking a triple against them would check it against itself.
    Unit titles the extractor invented are marked [AI-inferred unit].
    """
    if record is None:
        return "NO SYLLABUS RECORD FOUND for this course. Label 'unsure' unless the triple is clearly wrong."
    parts = []
    if title:
        parts.append(f"TITLE: {title}")
    if record.get("description"):
        parts.append(f"DESCRIPTION: {record['description']}")
    objectives = [o.get("text", "") for o in record.get("objectives") or [] if o.get("text")]
    if objectives:
        parts.append("OBJECTIVES: " + " | ".join(objectives))
    topics = [t if isinstance(t, str) else json.dumps(t) for t in
              (record.get("description_topics") or []) + (record.get("course_level_topics") or [])]
    if topics:
        parts.append("TOPICS: " + "; ".join(topics))
    units = []
    for unit in record.get("units") or []:
        text = f"{unit.get('number', '')}. {unit.get('title') or ''}".strip()
        if str(unit.get("source", "")).startswith("llm"):
            text += " [AI-inferred unit]"
        extra = [str(x) for x in (unit.get("syllabus_topics") or []) + (unit.get("readings") or [])]
        if extra:
            text += " (" + "; ".join(extra) + ")"
        units.append(text)
    if units:
        parts.append("UNITS: " + " | ".join(units))
    events = [f"{e.get('when', '')}: {e.get('event', '')}" for e in record.get("schedule_events") or []]
    if events:
        parts.append("SCHEDULE: " + " | ".join(events))
    text = "\n".join(parts) or "Syllabus record has no usable text. Label 'unsure' unless the triple is clearly wrong."
    return text if len(text) <= MAX_CONTEXT else text[:MAX_CONTEXT] + " ...[cut; see the full record]"


def triple_view(row: dict, records: zipfile.ZipFile, titles: dict[str, str]) -> dict:
    code = row["course_key"].replace("_", " ")
    name = f"prepped_hpc/{row['course_key']}/{row['course_key']}.json"
    record = json.loads(records.read(name)) if name in records.namelist() else None
    return {
        "item_id": row["item_id"],
        "course": code,
        "statement": f"{row['subject']} {VERB[row['predicate']]} {row['object']}",
        "subject": row["subject"],
        "relation": row["predicate"],
        "object": row["object"],
        "object_type": row["object_type"],
        "syllabus_context": syllabus_context(record, titles.get(code, "")),
        "label": "", "error_type": "", "notes": "",
    }


def link_view(row: dict, terms: dict[str, dict], described: dict[tuple[str, str], str], categories: dict[str, str],
              titles: dict[str, str], courses_for: dict[str, list[str]]) -> dict:
    term = terms.get(row["onet_term"], {"term": row["onet_term"], "kinds": set()})
    kinds = sorted(term["kinds"])
    if "technology" in kinds and row["stratum"] == "technology_exact":
        kind = "technology"
        category = categories.get(row["onet_term"], "")
        description = f"Software or technology named in O*NET job data (category: {category or 'unknown'})."
    else:
        kind = "/".join(k for k in kinds if k != "technology") or "skill"
        description = " / ".join(d for k in kind.split("/") if (d := described.get((row["onet_term"], k))))
    examples = courses_for.get(row["course_term"], [])[:3]
    return {
        "item_id": row["item_id"],
        "syllabus_concept": row["course_term"],
        "example_courses": "; ".join(f"{c} ({titles.get(c, '')})".replace(" ()", "") for c in examples),
        "onet_term": term["term"],
        "onet_kind": kind,
        "onet_description": description,
        "label": "", "error_type": "", "notes": "",
    }


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel shows accents and dashes correctly when the file is opened directly
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


WIDE_COLUMNS = {"syllabus_context": 90, "context": 90, "onet_description": 60, "statement": 50, "item": 55,
                "example_courses": 45, "A_notes": 35, "B_notes": 35, "adjudication_notes": 35}


def write_xlsx(path: Path, rows: list[dict], columns: list[str], dropdowns: dict[str, tuple[str, ...]],
               title: str = "items") -> bool:
    """The rows as one sheet, with a dropdown per column in ``dropdowns``. False without openpyxl."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        return False
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(columns)
    for row in rows:
        ws.append([row.get(c, "") for c in columns])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "B2"
    last = max(len(rows) + 1, 2)
    for name, values in dropdowns.items():
        letter = ws.cell(row=1, column=columns.index(name) + 1).column_letter
        rule = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True)
        ws.add_data_validation(rule)
        rule.add(f"{letter}2:{letter}{last}")
    for i, name in enumerate(columns, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = WIDE_COLUMNS.get(name, 18)
    for line in ws.iter_rows(min_row=2):
        for cell in line:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)
    return True


TRIPLE_SHEET = ["item_id", "course", "statement", "subject", "relation", "object", "object_type",
                "syllabus_context", "label", "error_type", "notes"]
LINK_SHEET = ["item_id", "syllabus_concept", "example_courses", "onet_term", "onet_kind",
              "onet_description", "label", "error_type", "notes"]
TRIPLE_MASTER = ["item_id", "stratum", "triple_id", "course_key", "subject", "subject_type", "predicate",
                 "object", "object_type", "confidence", "inferred", "evidence", "filename"]
LINK_MASTER = ["item_id", "stratum", "course_term", "onet_term", "similarity"]


def write_sheets(out: Path, name: str, views: list[dict], columns: list[str],
                 errors: tuple[str, ...], seed: str) -> list[str]:
    written = []
    for annotator in ANNOTATORS:
        order = list(views)
        random.Random(f"{seed}:{annotator}").shuffle(order)  # each annotator gets their own order
        base = out / "sheets" / f"{annotator}_{name}"
        write_csv(base.with_suffix(".csv"), order, columns)
        written.append(base.with_suffix(".csv").name)
        if write_xlsx(base.with_suffix(".xlsx"), order, columns, {"label": LABELS, "error_type": errors}):
            written.append(base.with_suffix(".xlsx").name)
    return written


def build(triples_path: Path, lake: Path, records_path: Path, onet_dir: Path, out: Path, seed: int = SEED) -> dict:
    triples = load_triples(triples_path)
    links, terms = load_links(lake)
    described, categories = load_onet_descriptions(onet_dir)
    titles, courses_for = load_courses(lake)

    triple_key = lambda r: (r["triple_id"], r["filename"])
    link_key = lambda r: (r["course_term"], r["onet_term"])
    main_triples = stratified_sample(triples, TRIPLE_PLAN, f"{seed}:triples", triple_key)
    main_links = stratified_sample(links, LINK_PLAN, f"{seed}:links", link_key)
    taken_t = {triple_key(r) for r in main_triples}
    taken_l = {link_key(r) for r in main_links}
    pilot_triples = stratified_sample([r for r in triples if triple_key(r) not in taken_t],
                                      PILOT_TRIPLE_PLAN, f"{seed}:pilot-triples", triple_key)
    pilot_links = stratified_sample([r for r in links if link_key(r) not in taken_l],
                                    PILOT_LINK_PLAN, f"{seed}:pilot-links", link_key)

    assign_ids(main_triples, "T", f"{seed}:ids-triples")
    assign_ids(main_links, "L", f"{seed}:ids-links")
    assign_ids(pilot_triples, "PT", f"{seed}:ids-pilot-triples")
    assign_ids(pilot_links, "PL", f"{seed}:ids-pilot-links")
    by_id = lambda rows: sorted(rows, key=lambda r: r["item_id"])

    samples = out / "samples"
    write_csv(samples / "triples.csv", by_id(main_triples), TRIPLE_MASTER)
    write_csv(samples / "links.csv", by_id(main_links), LINK_MASTER)
    write_csv(samples / "pilot.csv",
              [{"kind": "triple", **r} for r in by_id(pilot_triples)] +
              [{"kind": "link", **r} for r in by_id(pilot_links)],
              ["kind"] + TRIPLE_MASTER + ["course_term", "onet_term", "similarity"])

    with zipfile.ZipFile(records_path) as records:
        t_views = [triple_view(r, records, titles) for r in by_id(main_triples)]
        p_views = [triple_view(r, records, titles) for r in by_id(pilot_triples)]
    l_views = [link_view(r, terms, described, categories, titles, courses_for) for r in by_id(main_links)]
    pl_views = [link_view(r, terms, described, categories, titles, courses_for) for r in by_id(pilot_links)]
    # Pilot: one sheet; link rows leave the triple-only columns empty and vice versa.
    pilot_columns = ["item_id", "course", "statement", "syllabus_context", "syllabus_concept",
                     "example_courses", "onet_term", "onet_kind", "onet_description", "label", "error_type", "notes"]

    written = []
    written += write_sheets(out, "triples", t_views, TRIPLE_SHEET, TRIPLE_ERRORS, f"{seed}:order-triples")
    written += write_sheets(out, "links", l_views, LINK_SHEET, LINK_ERRORS, f"{seed}:order-links")
    written += write_sheets(out, "pilot", p_views + pl_views, pilot_columns,
                            TRIPLE_ERRORS[:-1] + LINK_ERRORS, f"{seed}:order-pilot")

    manifest = {
        "seed": seed,
        "inputs": {
            "triples_csv": {"path": display(triples_path), "sha256": sha256(triples_path)},
            "term_links": {"path": display(lake / "gold" / "term_links"),
                           "rows": len(links), "sha256_of_parquet_parts": sha256(lake / "gold" / "term_links")},
            "syllabus_records": {"path": display(records_path), "sha256": sha256(records_path)},
        },
        "triples": {"population_N_h": population_sizes(triples), "sample_n_h": population_sizes(main_triples),
                    "population_total": len(triples)},
        "links": {"population_N_h": population_sizes(links), "sample_n_h": population_sizes(main_links),
                  "population_total": len(links)},
        "pilot": {"triples": population_sizes(pilot_triples), "links": population_sizes(pilot_links)},
        "annotators": list(ANNOTATORS),
        "labels": list(LABELS),
        "sheets": written,
    }
    (samples / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--triples", type=Path, default=DEFAULT_TRIPLES)
    p.add_argument("--lake", type=Path, default=DEFAULT_LAKE)
    p.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    p.add_argument("--onet", type=Path, default=DEFAULT_ONET)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--seed", type=int, default=SEED)
    args = p.parse_args(argv)
    manifest = build(args.triples, args.lake, args.records, args.onet, args.out, args.seed)
    for kind in ("triples", "links"):
        print(f"{kind}: N_h={manifest[kind]['population_N_h']}  n_h={manifest[kind]['sample_n_h']}")
    print(f"pilot: {manifest['pilot']}")
    print("sheets:", ", ".join(manifest["sheets"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

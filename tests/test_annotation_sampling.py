"""Tests for ai/evaluation/annotation/build_samples.py (no lake or Parquet needed).

Run from the repo root:
    python -m pytest tests/test_annotation_sampling.py
"""

from ai.evaluation.annotation.build_samples import (
    assign_ids, link_stratum, population_sizes, stratified_sample, syllabus_context,
)


def rows(counts):
    return [{"stratum": s, "key": f"{s}-{i}"} for s, n in counts.items() for i in range(n)]


def test_stratified_sample_takes_n_per_stratum_and_caps_small_strata():
    population = rows({"big": 500, "small": 4})
    sample = stratified_sample(population, {"big": 30, "small": 10}, "seed", key=lambda r: r["key"])
    assert population_sizes(sample) == {"big": 30, "small": 4}
    assert len({r["key"] for r in sample}) == len(sample)  # without replacement


def test_stratified_sample_is_repeatable_and_ignores_input_order():
    population = rows({"a": 100, "b": 100})
    first = stratified_sample(population, {"a": 5, "b": 5}, "seed", key=lambda r: r["key"])
    again = stratified_sample(list(reversed(population)), {"a": 5, "b": 5}, "seed", key=lambda r: r["key"])
    other = stratified_sample(population, {"a": 5, "b": 5}, "other", key=lambda r: r["key"])
    assert [r["key"] for r in first] == [r["key"] for r in again]
    assert [r["key"] for r in first] != [r["key"] for r in other]


def test_link_stratum_bands_and_technology():
    tech = {"python", "r"}
    assert link_stratum(1.0, "python", "python", tech) == "technology_exact"
    # identical name but a skill, not a technology: banded like any semantic link
    assert link_stratum(1.0, "mathematics", "mathematics", tech) == "semantic_075_up"
    assert link_stratum(0.55, "a", "b", tech) == "semantic_055_065"
    assert link_stratum(0.65, "a", "b", tech) == "semantic_065_075"
    assert link_stratum(0.7499, "a", "b", tech) == "semantic_065_075"
    assert link_stratum(0.75, "a", "b", tech) == "semantic_075_up"


def test_ids_do_not_follow_strata():
    sample = rows({"a": 50, "b": 50})
    assign_ids(sample, "T", "seed")
    ids = sorted(sample, key=lambda r: r["item_id"])
    assert ids[0]["item_id"] == "T001" and ids[-1]["item_id"] == "T100"
    assert {r["stratum"] for r in ids[:50]} == {"a", "b"}


def test_syllabus_context_hides_extractor_concepts_and_marks_ai_units():
    record = {
        "description": "Intro to accounting.",
        "objectives": [{"text": "Record journal entries."}],
        "units": [
            {"number": 1, "title": "Ledgers", "source": "syllabus", "syllabus_topics": ["T-accounts"],
             "concepts": [{"label": "SECRET EXTRACTOR CONCEPT", "source": "llm"}]},
            {"number": 2, "title": "Guessed unit", "source": "llm-inferred"},
        ],
    }
    text = syllabus_context(record, "Principles of Accounting I")
    assert "Intro to accounting." in text and "Record journal entries." in text
    assert "T-accounts" in text
    assert "SECRET EXTRACTOR CONCEPT" not in text
    assert "Guessed unit [AI-inferred unit]" in text and "Ledgers [AI-inferred unit]" not in text
    assert "NO SYLLABUS RECORD" in syllabus_context(None)

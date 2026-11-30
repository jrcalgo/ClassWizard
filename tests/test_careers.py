"""Career picker groups: every O*NET occupation, grouped by SOC job family."""
import csv
import os
from pathlib import Path

import pytest

from backend import careers

ONET = Path(__file__).resolve().parents[1] / "data/_datasets/onet/raw_onet_data/db_31_0_csv/occupation_data.csv"


@pytest.fixture(scope="module")
def rows():
    if not ONET.exists():
        pytest.skip("O*NET dataset not present")
    with ONET.open(newline="", encoding="utf-8") as handle:
        return [(r["O*NET-SOC Code"], r["Title"]) for r in csv.DictReader(handle)]


def _all_codes(groups):
    for group in groups:
        for occ in group.get("occupations", []):
            yield occ["soc_code"]
        for sub in group.get("subgroups", []):
            for occ in sub["occupations"]:
                yield occ["soc_code"]


def test_every_occupation_appears_exactly_once(rows):
    groups = careers.build_groups(rows)
    codes = list(_all_codes(groups))
    assert len(codes) == len(set(codes)) == len(rows)


def test_job_families_and_computing_subgroups(rows):
    groups = careers.build_groups(rows)
    names = [g["name"] for g in groups]
    assert len(groups) == 23 and names == list(careers.SOC_MAJOR_GROUPS.values())
    computing = next(g for g in groups if g["name"] == "Computer and Mathematical")
    assert "occupations" not in computing
    sub_names = [s["name"] for s in computing["subgroups"]]
    assert sub_names == [n for n, _ in careers.COMPUTING_SUBGROUPS] + [careers.OTHER_COMPUTING]
    # The IT-management code from the Management family stays with the computing roles.
    management = next(g for g in groups if g["name"] == "Management")
    assert "11-3021.00" not in {o["soc_code"] for o in management["occupations"]}
    it_mgmt = next(s for s in computing["subgroups"] if s["name"] == "IT management and analysis")
    assert "11-3021.00" in {o["soc_code"] for o in it_mgmt["occupations"]}
    # Non-computing careers are present, sorted by title.
    healthcare = next(g for g in groups if g["name"] == "Healthcare Practitioners and Technical")
    titles = [o["title"] for o in healthcare["occupations"]]
    assert "Registered Nurses" in titles and titles == sorted(titles)


def test_known_soc_codes_reads_the_database(monkeypatch):
    url = os.environ.get("ACCOUNTS_TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("a test database is required")
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS occupations (soc_code text, title text)")
        conn.execute("INSERT INTO occupations VALUES ('29-1141.00', 'Registered Nurses'), ('15-1252.00', 'Software Developers')")
        monkeypatch.setattr(careers.psycopg, "connect", lambda *_a, **_k: _Reuse(conn))
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setattr(careers, "_cache", (0.0, frozenset()))
        assert careers.known_soc_codes() == {"29-1141.00", "15-1252.00"}


class _Reuse:
    """Context manager that hands back an open connection without closing it."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False

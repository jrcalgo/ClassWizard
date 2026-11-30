"""Career picker groups: degree careers (job zones 4-5 + hand-picked computing), by SOC job family."""
import csv
import os
from pathlib import Path

import pytest

from ai.recommendations.career_set import ALWAYS_INCLUDED, is_degree_career
from backend import careers

ONET_DIR = Path(__file__).resolve().parents[1] / "data/_datasets/onet/raw_onet_data/db_31_0_csv"


def _read(name):
    with (ONET_DIR / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def all_rows():
    if not (ONET_DIR / "occupation_data.csv").exists():
        pytest.skip("O*NET dataset not present")
    return [(r["O*NET-SOC Code"], r["Title"]) for r in _read("occupation_data.csv")]


@pytest.fixture(scope="module")
def rows(all_rows):
    """The degree careers, selected exactly as backend.careers.DEGREE_CAREERS_SQL does."""
    zones = {r["O*NET-SOC Code"]: int(r["Job Zone"]) for r in _read("job_zones.csv")}
    return [(soc, title) for soc, title in all_rows if is_degree_career(soc, zones.get(soc))]


def test_degree_rule():
    assert is_degree_career("15-2051.00", 5) and is_degree_career("17-2051.00", 4)
    assert not is_degree_career("41-2011.00", 1) and not is_degree_career("11-9199.00", None)
    assert is_degree_career("15-1254.00", 3)  # Web Developers: hand-picked, kept despite zone 3


def test_degree_careers_are_the_382(rows):
    titles = {title for _, title in rows}
    assert len(rows) == 382
    assert "Web Developers" in titles and "Data Scientists" in titles and "Registered Nurses" in titles
    assert "Cashiers" not in titles and "Fast Food and Counter Workers" not in titles
    assert ALWAYS_INCLUDED <= {soc for soc, _ in rows}


def _all_codes(groups):
    for group in groups:
        for occ in group.get("occupations", []):
            yield occ["soc_code"]
        for sub in group.get("subgroups", []):
            for occ in sub["occupations"]:
                yield occ["soc_code"]


def test_every_degree_career_appears_exactly_once(rows):
    groups = careers.build_groups(rows)
    codes = list(_all_codes(groups))
    assert len(codes) == len(set(codes)) == len(rows)


def test_job_families_and_computing_subgroups(rows):
    groups = careers.build_groups(rows)
    names = [g["name"] for g in groups]
    # Families with no degree careers (e.g. Food Preparation) are left out; order is kept.
    assert len(groups) == 15 and names == [n for n in careers.SOC_MAJOR_GROUPS.values() if n in names]
    assert "Food Preparation and Serving Related" not in names
    computing = next(g for g in groups if g["name"] == "Computer and Mathematical")
    assert "occupations" not in computing
    sub_names = [s["name"] for s in computing["subgroups"]]
    assert sub_names == [n for n, _ in careers.COMPUTING_SUBGROUPS] + [careers.OTHER_COMPUTING]
    for sub, codes in careers.COMPUTING_SUBGROUPS:
        listed = next(s for s in computing["subgroups"] if s["name"] == sub)["occupations"]
        assert {o["soc_code"] for o in listed} == set(codes)
    # The IT-management code from the Management family stays with the computing roles.
    management = next(g for g in groups if g["name"] == "Management")
    assert "11-3021.00" not in {o["soc_code"] for o in management["occupations"]}
    it_mgmt = next(s for s in computing["subgroups"] if s["name"] == "IT management and analysis")
    assert "11-3021.00" in {o["soc_code"] for o in it_mgmt["occupations"]}
    # Non-computing careers are present, sorted by title.
    healthcare = next(g for g in groups if g["name"] == "Healthcare Practitioners and Technical")
    titles = [o["title"] for o in healthcare["occupations"]]
    assert "Registered Nurses" in titles and titles == sorted(titles)


def test_known_soc_codes_offer_only_degree_careers(monkeypatch):
    url = os.environ.get("ACCOUNTS_TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("a test database is required")
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE occupations (soc_code text PRIMARY KEY, title text)")
        conn.execute("CREATE TEMP TABLE occupation_job_zones (soc_code text, job_zone smallint)")
        conn.execute("""INSERT INTO occupations VALUES ('29-1141.00', 'Registered Nurses'),
            ('15-1254.00', 'Web Developers'), ('41-2011.00', 'Cashiers'), ('11-9199.00', 'Managers, All Other')""")
        monkeypatch.setattr(careers.psycopg, "connect", lambda *_a, **_k: _Reuse(conn))
        monkeypatch.setenv("DATABASE_URL", url)
        # Before job zones are loaded, every occupation is offered.
        monkeypatch.setattr(careers, "_cache", (0.0, frozenset()))
        assert len(careers.known_soc_codes()) == 4
        conn.execute("INSERT INTO occupation_job_zones VALUES ('29-1141.00', 4), ('15-1254.00', 3), ('41-2011.00', 1)")
        monkeypatch.setattr(careers, "_cache", (0.0, frozenset()))
        assert careers.known_soc_codes() == {"29-1141.00", "15-1254.00"}


class _Reuse:
    """Context manager that hands back an open connection without closing it."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False

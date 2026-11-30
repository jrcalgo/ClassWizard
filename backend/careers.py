"""The careers students can pick, grouped by SOC job family for the career picker.

Only careers that need a bachelor's or graduate degree are offered (O*NET job
zones 4-5, plus the hand-picked computing careers; see
ai/recommendations/career_set.py). Spark scores exactly the same set.

The 23 SOC major groups form the top level. "Computer and Mathematical" is split
further into the hand-picked computing sub-groups the app started with, plus
"Other computer & math" for the remaining 15-xxxx occupations. Each occupation
appears exactly once.
"""

from __future__ import annotations

import os
import time

import sys

import psycopg

from ai.recommendations.career_set import ALWAYS_INCLUDED, COMPUTING_SUBGROUPS, DEGREE_JOB_ZONES

SOC_MAJOR_GROUPS = {
    "11": "Management",
    "13": "Business and Financial Operations",
    "15": "Computer and Mathematical",
    "17": "Architecture and Engineering",
    "19": "Life, Physical, and Social Science",
    "21": "Community and Social Service",
    "23": "Legal",
    "25": "Educational Instruction and Library",
    "27": "Arts, Design, Entertainment, Sports, and Media",
    "29": "Healthcare Practitioners and Technical",
    "31": "Healthcare Support",
    "33": "Protective Service",
    "35": "Food Preparation and Serving Related",
    "37": "Building and Grounds Cleaning and Maintenance",
    "39": "Personal Care and Service",
    "41": "Sales and Related",
    "43": "Office and Administrative Support",
    "45": "Farming, Fishing, and Forestry",
    "47": "Construction and Extraction",
    "49": "Installation, Maintenance, and Repair",
    "51": "Production",
    "53": "Transportation and Material Moving",
    "55": "Military Specific",
}

COMPUTING_FAMILY = "15"

OTHER_COMPUTING = "Other computer & math"


def build_groups(rows: list[tuple[str, str]]) -> list[dict]:
    """rows: (soc_code, title) for every occupation."""
    titles = dict(rows)
    curated = {code for _, codes in COMPUTING_SUBGROUPS for code in codes}

    def items(codes) -> list[dict]:
        found = [{"soc_code": code, "title": titles[code]} for code in codes if code in titles]
        return sorted(found, key=lambda item: item["title"])

    groups = []
    for prefix, name in SOC_MAJOR_GROUPS.items():
        if prefix == COMPUTING_FAMILY:
            subgroups = [{"name": sub, "occupations": items(codes)} for sub, codes in COMPUTING_SUBGROUPS]
            other = [code for code in titles if code.startswith(prefix + "-") and code not in curated]
            subgroups.append({"name": OTHER_COMPUTING, "occupations": items(other)})
            subgroups = [s for s in subgroups if s["occupations"]]
            if subgroups:
                groups.append({"name": name, "subgroups": subgroups})
            continue
        codes = [code for code in titles if code.startswith(prefix + "-") and code not in curated]
        if codes:
            groups.append({"name": name, "occupations": items(codes)})
    return groups


DEGREE_CAREERS_SQL = """
    SELECT o.soc_code, o.title
    FROM occupations o
    LEFT JOIN occupation_job_zones z ON z.soc_code = o.soc_code
    WHERE z.job_zone = ANY(%s) OR o.soc_code = ANY(%s)
"""


def degree_careers(conn) -> list[tuple[str, str]]:
    """(soc_code, title) for every career offered. Falls back to all occupations,
    with a warning, while the job-zone table has not been loaded yet."""
    if conn.execute("SELECT EXISTS (SELECT 1 FROM occupation_job_zones)").fetchone()[0]:
        rows = conn.execute(DEGREE_CAREERS_SQL, (list(DEGREE_JOB_ZONES), sorted(ALWAYS_INCLUDED))).fetchall()
    else:
        print("occupation_job_zones is empty; offering every occupation", file=sys.stderr)
        rows = conn.execute("SELECT soc_code, title FROM occupations").fetchall()
    return [(soc, title) for soc, title in rows]


_cache: tuple[float, frozenset[str]] = (0.0, frozenset())
_TTL = 300


def known_soc_codes() -> frozenset[str]:
    """SOC codes students may choose (the degree careers), cached for five minutes."""
    global _cache
    loaded, codes = _cache
    if codes and time.monotonic() - loaded < _TTL:
        return codes
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        codes = frozenset(soc for soc, _ in degree_careers(conn))
    _cache = (time.monotonic(), codes)
    return codes

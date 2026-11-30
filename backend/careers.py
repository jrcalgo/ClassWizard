"""Every O*NET career, grouped by SOC job family for the career picker.

The 23 SOC major groups form the top level. "Computer and Mathematical" is split
further into the hand-picked computing sub-groups the app started with, plus
"Other computer & math" for the remaining 15-xxxx occupations. Each occupation
appears exactly once.
"""

from __future__ import annotations

import os
import time

import psycopg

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

# Computer science and IT sub-groups. Order is the menu order. 11-3021.00 is a
# management code but lives here, next to the other IT roles.
COMPUTING_SUBGROUPS = [
    ("Software and programming", ["15-1251.00", "15-1252.00", "15-1253.00", "15-1299.08"]),
    ("Web and interface", ["15-1254.00", "15-1255.00", "15-1255.01", "15-1299.01"]),
    ("Data and databases", ["15-1242.00", "15-1243.00", "15-1243.01", "15-2051.00", "15-2051.01"]),
    ("Networks and systems", ["15-1231.00", "15-1232.00", "15-1241.00", "15-1244.00"]),
    ("Security", ["15-1212.00", "15-1299.04", "15-1299.05", "15-1299.06"]),
    ("IT management and analysis", ["11-3021.00", "15-1211.00", "15-1221.00", "15-1299.09"]),
]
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


_cache: tuple[float, frozenset[str]] = (0.0, frozenset())
_TTL = 300


def known_soc_codes() -> frozenset[str]:
    """SOC codes present in the database, cached for five minutes."""
    global _cache
    loaded, codes = _cache
    if codes and time.monotonic() - loaded < _TTL:
        return codes
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        codes = frozenset(row[0] for row in conn.execute("SELECT soc_code FROM occupations").fetchall())
    _cache = (time.monotonic(), codes)
    return codes

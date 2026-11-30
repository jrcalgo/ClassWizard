"""Which careers ClassWizard offers and scores, shared by Spark and the API.

Careers that need a bachelor's or graduate degree: O*NET job zones 4-5 (zone 4
"most need a bachelor's degree", zone 5 "most need graduate school"), plus the
hand-picked computing careers below, which stay even where O*NET puts them in
zone 3 (e.g. Web Developers). No Spark or database imports, so both sides can
use it.
"""

from __future__ import annotations

DEGREE_JOB_ZONES = (4, 5)

# Computer science and IT sub-groups shown in the career picker. Order is the
# menu order. 11-3021.00 is a management code but lives with the IT roles.
COMPUTING_SUBGROUPS = [
    ("Software and programming", ["15-1251.00", "15-1252.00", "15-1253.00", "15-1299.08"]),
    ("Web and interface", ["15-1254.00", "15-1255.00", "15-1255.01", "15-1299.01"]),
    ("Data and databases", ["15-1242.00", "15-1243.00", "15-1243.01", "15-2051.00", "15-2051.01"]),
    ("Networks and systems", ["15-1231.00", "15-1232.00", "15-1241.00", "15-1244.00"]),
    ("Security", ["15-1212.00", "15-1299.04", "15-1299.05", "15-1299.06"]),
    ("IT management and analysis", ["11-3021.00", "15-1211.00", "15-1221.00", "15-1299.09"]),
]

ALWAYS_INCLUDED = frozenset(code for _, codes in COMPUTING_SUBGROUPS for code in codes)


def is_degree_career(soc_code: str, job_zone: int | None) -> bool:
    return job_zone in DEGREE_JOB_ZONES or soc_code in ALWAYS_INCLUDED

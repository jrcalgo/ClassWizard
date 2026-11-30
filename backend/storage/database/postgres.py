"""Load catalog JSON, raw O*NET CSVs, and program SQL into Postgres."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

ONET_RELEASE = "db_31_0"
PDF_PATTERN = re.compile(r"pg\d+\.pdf$", re.IGNORECASE)

DATASET_DIR = Path(os.environ.get("CATALOG_DATASET_DIR", "/data/dataset"))
# Every catalog print-out zip in DATASET_DIR is loaded as its own catalog:
#   undergraduate-catalog-2026-2027.zip -> "Undergraduate 2026-2027"
#   graduate-catalog-2026-2027.zip      -> "Graduate 2026-2027"
CATALOG_ZIP_RE = re.compile(r"^(undergraduate|graduate)-catalog-(\d{4}-\d{4})\.zip$", re.IGNORECASE)
OUT_DIR = Path(os.environ.get("CATALOG_OUT_DIR", "/data/out"))
PDF_ROOT = OUT_DIR / "pdfs"
ONET_DIR = Path(os.environ.get("ONET_DIR", "/data/onet/raw_onet_data/db_31_0_csv"))
ONET_FILES = (
    ONET_DIR / "occupation_data.csv",
    ONET_DIR / "essential_skills.csv",
    ONET_DIR / "knowledge.csv",
    ONET_DIR / "education.csv",
    ONET_DIR / "software_skills.csv",
)
SQL_DIR = Path(os.environ.get("PROGRAM_SQL_DIR", "/app/sql"))
PROGRAM_FILES = (
    SQL_DIR / "major_requirements.sql",
    SQL_DIR / "classes.sql",
)
SCHEMA_SQL = Path(__file__).resolve().parents[2] / "schema.sql"
LEGACY_ACCOUNTS_DROP_SQL = Path(__file__).resolve().parents[2] / "legacy_accounts_drop.sql"
# Bump when valid_triples_for_postgres.csv changes, so the next boot reloads it.
SYLLABI_RELEASE = "v3"
SYLLABI_DIR = Path(os.environ.get("SYLLABI_DIR", "/data/syllabi"))
SYLLABI_CSV = "valid_triples_for_postgres.csv"
SYLLABUS_RECORDS_ZIP = Path(
    os.environ.get("SYLLABUS_RECORDS_ZIP", "/data/syllabus_records/syllabus-records.zip")
)


@dataclass(frozen=True)
class CatalogSource:
    """One catalog print-out zip and where its PDFs and JSON go."""

    release: str  # "Undergraduate 2026-2027", stored as courses.catalog_name
    zip_path: Path
    slug: str  # "undergraduate-2026-2027"

    @property
    def pdf_root(self) -> Path:
        return PDF_ROOT / self.slug

    @property
    def out_dir(self) -> Path:
        return OUT_DIR / self.slug


def discover_catalogs(dataset_dir: Path = DATASET_DIR) -> list[CatalogSource]:
    """Catalog zips in dataset_dir, undergraduate first."""
    sources = []
    if dataset_dir.is_dir():
        for path in dataset_dir.glob("*.zip"):
            match = CATALOG_ZIP_RE.match(path.name)
            if match:
                level, year = match.group(1).capitalize(), match.group(2)
                sources.append(CatalogSource(f"{level} {year}", path, f"{level.lower()}-{year}"))
    return sorted(sources, key=lambda s: (s.release.startswith("Graduate"), s.release))

REQUISITE_KIND = {
    "Prerequisite(s)": "prerequisite",
    "Corequisite(s)": "corequisite",
    "Pre- or Corequisite(s)": "pre_or_corequisite",
}


def main() -> None:
    ensure_pgpassword()
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.autocommit = True
        run_psql(SCHEMA_SQL)
        run_psql(LEGACY_ACCOUNTS_DROP_SQL)
        migrate_course_career_scores(conn)
        load_catalogs(conn)
        load_onet(conn)
        load_job_zones(conn)
        load_transferable_skills(conn)
        load_programs(conn)
        # Syllabus triples are optional enrichment: a bad triples file must
        # not stop the API from starting. load_syllabi runs in its own
        # transaction, so a failure rolls back cleanly and leaves the other
        # tables intact.
        try:
            load_syllabi(conn)
        except psycopg.Error as exc:
            print(f"syllabi load failed, continuing without triples: {exc}", file=sys.stderr)
        try:
            load_syllabus_records(conn)
        except (psycopg.Error, OSError, zipfile.BadZipFile) as exc:
            print(f"syllabus records load failed, continuing without them: {exc}", file=sys.stderr)
        # Embeddings power semantic search, but relational queries (courses,
        # prerequisites, programs, O*NET) still work without them. A failure
        # here is reported loudly and the API still starts; the next boot
        # retries only the rows that are still missing a vector.
        try:
            embed_text_chunks(conn)
        except Exception as exc:  # model files, memory, or database errors
            print(f"text_chunks embedding failed, semantic search unavailable: {exc!r}", file=sys.stderr)
        # Same pattern for syllabus triples: the first boot after a new
        # release embeds every row (a few minutes on CPU); later boots find
        # nothing missing, and an interrupted run resumes.
        try:
            embed_syllabus_triples(conn)
        except Exception as exc:
            print(f"syllabus_triples embedding failed, /chat retrieval limited: {exc!r}", file=sys.stderr)
        print_counts(conn)


def migrate_course_career_scores(conn) -> None:
    """Upgrade the legacy derived score cache to catalog-qualified identities.

    Legacy scores cannot be attributed to a catalog reliably. Invalidate them
    rather than guessing; the catalog-aware Spark publisher must rebuild them.
    The transaction makes this safe to retry after an interrupted startup.
    """
    with conn.transaction():
        conn.execute(
            """
            DO $$
            BEGIN
              IF NOT EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid = 'course_career_scores'::regclass
                  AND attname = 'catalog_name' AND NOT attisdropped
              ) THEN
                LOCK TABLE course_career_scores IN ACCESS EXCLUSIVE MODE;
                TRUNCATE course_career_scores;
                ALTER TABLE course_career_scores ADD COLUMN catalog_name text NOT NULL;
                ALTER TABLE course_career_scores DROP CONSTRAINT course_career_scores_pkey;
                ALTER TABLE course_career_scores
                  ADD PRIMARY KEY (catalog_name, soc_code, course_code);
                DELETE FROM ingest_runs WHERE source = 'spark_als';
              END IF;
            END $$;
            """
        )

        conn.execute("""
            ALTER TABLE course_career_scores ALTER COLUMN als_score DROP NOT NULL;
            ALTER TABLE course_career_scores ALTER COLUMN als_score TYPE double precision;
            ALTER TABLE course_career_scores ADD COLUMN IF NOT EXISTS normalized_als_score double precision;
            ALTER TABLE course_career_scores ADD COLUMN IF NOT EXISTS blended_rating double precision;
            DELETE FROM ingest_runs WHERE source IN ('spark_als', 'spark_als_count')
              AND NOT EXISTS (SELECT 1 FROM ingest_runs WHERE source='spark_training_fingerprint');
        """)


def ensure_pgpassword() -> None:
    if os.environ.get("PGPASSWORD"):
        return
    parsed = urlparse(os.environ["DATABASE_URL"])
    if parsed.password:
        os.environ["PGPASSWORD"] = unquote(parsed.password)


def run_psql(sql_path: Path) -> None:
    parsed = urlparse(os.environ["DATABASE_URL"])
    subprocess.run(
        [
            "psql",
            "-h",
            parsed.hostname or "127.0.0.1",
            "-p",
            str(parsed.port or 5432),
            "-U",
            os.environ.get("POSTGRES_USER", "classwizard"),
            "-d",
            os.environ.get("POSTGRES_DB", "classwizard"),
            "-v",
            "ON_ERROR_STOP=1",
            "-f",
            str(sql_path),
        ],
        check=True,
        env=os.environ,
    )


def already_loaded(conn, source: str, release: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ingest_runs WHERE source = %s AND release = %s",
        (source, release),
    ).fetchone()
    return row is not None


def replace_ingest_run(conn, source: str, release: str) -> None:
    conn.execute("DELETE FROM ingest_runs WHERE source = %s", (source,))
    conn.execute(
        "INSERT INTO ingest_runs (source, release) VALUES (%s, %s)",
        (source, release),
    )


def file_fingerprint(path: Path) -> str:
    """SHA-256 of one file. A replaced or edited file gets a new hash."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def files_fingerprint(paths: tuple[Path, ...]) -> str:
    """SHA-256 of each path's name and bytes, in the given order."""
    digest = hashlib.sha256()
    for path in paths:
        if not path.is_file():
            raise SystemExit(f"missing source file: {path}")
        digest.update(path.name.encode())
        digest.update(b"\0")
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def copy_rows(conn, sql: str, rows: list[tuple]) -> None:
    if not rows:
        return
    with conn.cursor() as cur:
        with cur.copy(sql) as copy:
            for row in rows:
                copy.write_row(row)


def catalog_ingest_key(source: CatalogSource) -> str:
    """One ingest_runs source per catalog, so replacing one never touches another."""
    return f"catalog:{source.release}"


def load_catalogs(conn) -> None:
    """Load every catalog zip found (undergraduate, graduate, ...)."""
    sources = discover_catalogs()
    if not sources:
        loaded = conn.execute(
            "SELECT 1 FROM ingest_runs WHERE source LIKE 'catalog:%' LIMIT 1"
        ).fetchone()
        if loaded:
            print(f"no catalog zips in {DATASET_DIR}; keeping the catalogs already loaded")
            return
        raise SystemExit(
            f"no catalog zip found in {DATASET_DIR} "
            "(expected undergraduate-catalog-YYYY-YYYY.zip and/or graduate-catalog-YYYY-YYYY.zip)"
        )
    print("catalogs found: " + ", ".join(s.release for s in sources))
    for source in sources:
        load_catalog(conn, source)


# Bump when load_catalog() stores something new, so existing databases reload
# the catalog from its already-built JSON (the PDFs are not re-parsed).
CATALOG_LOADER_VERSION = 2


def load_catalog(conn, source: CatalogSource) -> None:
    digest = file_fingerprint(source.zip_path)
    run_key = f"{digest}:loader{CATALOG_LOADER_VERSION}"
    if already_loaded(conn, catalog_ingest_key(source), run_key):
        print(f"catalog {source.release} unchanged ({digest[:12]})")
        return
    if not _stamp_matches(source, digest):
        # The zip changed (or was never built here): rebuild its pages and JSON.
        clear_catalog_outputs(source)
    pdf_dir = ensure_pdf_dir(source)
    courses_path, edges_path = ensure_catalog_json(source, pdf_dir, digest)
    courses_doc = json.loads(courses_path.read_text(encoding="utf-8"))
    edges_doc = json.loads(edges_path.read_text(encoding="utf-8"))
    catalog_name = courses_doc.get("catalog") or source.release
    course_rows = []
    chunk_rows = []
    for course in courses_doc["courses"]:
        code = course["code"]
        title = course["title"]
        description = course.get("description") or ""
        credit = course.get("credit_hours") or {}
        requisites = course.get("requisites") or {}
        course_rows.append(
            (
                catalog_name,
                code,
                course["subject"],
                course["number"],
                title,
                course.get("section"),
                description,
                credit.get("min") if credit else None,
                credit.get("max") if credit else None,
                credit.get("raw") if credit else None,
                requisite_raw(requisites, "prerequisite"),
                requisite_raw(requisites, "corequisite"),
                requisite_raw(requisites, "pre_or_corequisite"),
                (course.get("restrictions") or {}).get("raw") or None,
            )
        )
        chunk_rows.append(
            (
                "course",
                code,
                f"{code} {title} {description}".strip(),
                json.dumps({"catalog": catalog_name, "code": code}),
            )
        )
    link_rows = []
    for edge in edges_doc.get("edges", []):
        kind = link_kind(edge)
        if kind is None:
            continue
        link_rows.append(
            (
                catalog_name,
                edge["source"],
                edge["target"],
                kind,
                edge.get("timing"),
                edge.get("evidence"),
                bool(edge.get("advisory_only")),
                edge.get("target_resolved"),
            )
        )
    with conn.transaction():
        # Scoped to this catalog: loading the graduate catalog must not drop the undergraduate rows.
        conn.execute(
            "DELETE FROM text_chunks WHERE source_type = 'course' AND metadata->>'catalog' = %s",
            (catalog_name,),
        )
        conn.execute("DELETE FROM course_links WHERE catalog_name = %s", (catalog_name,))
        conn.execute("DELETE FROM courses WHERE catalog_name = %s", (catalog_name,))
        copy_rows(
            conn,
            """
            COPY courses (
              catalog_name, code, subject, number, title, section, description,
              credit_min, credit_max, credit_raw, prerequisite_raw, corequisite_raw,
              pre_or_corequisite_raw, restriction_raw
            ) FROM STDIN
            """,
            course_rows,
        )
        copy_rows(
            conn,
            """
            COPY course_links (
              catalog_name, course_code, target_code, kind, timing, evidence,
              advisory_only, target_resolved
            ) FROM STDIN
            """,
            link_rows,
        )
        copy_rows(
            conn,
            """
            COPY text_chunks (source_type, source_key, chunk_text, metadata)
            FROM STDIN
            """,
            chunk_rows,
        )
        replace_ingest_run(conn, catalog_ingest_key(source), run_key)
    print(f"loaded catalog {catalog_name}: {len(course_rows)} courses, {len(link_rows)} links")


def requisite_raw(requisites: dict, key: str) -> str | None:
    item = requisites.get(key) or {}
    raw = item.get("raw") if isinstance(item, dict) else None
    return raw or None


def link_kind(edge: dict) -> str | None:
    edge_type = edge.get("type")
    if edge_type == "requisite":
        return REQUISITE_KIND.get(edge.get("field") or "")
    if edge_type in ("crosslist", "exclusion"):
        return edge_type
    return None


def _stamp_matches(source: CatalogSource, digest: str) -> bool:
    stamp = source.out_dir / "catalog.sha256"
    return stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == digest


def clear_catalog_outputs(source: CatalogSource) -> None:
    """Drop one catalog's pages and JSON. Only this catalog's folders are touched."""
    for folder in (source.pdf_root, source.out_dir):
        if folder.exists():
            shutil.rmtree(folder)


def ensure_pdf_dir(source: CatalogSource) -> Path:
    """Unzip one catalog into its own folder, so two catalogs never mix pages."""
    found = find_pdf_dir(source.pdf_root)
    if found is not None:
        return found
    if not source.zip_path.is_file():
        raise SystemExit(f"catalog zip not found: {source.zip_path}")
    source.pdf_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source.zip_path) as archive:
        safe_extract(archive, source.pdf_root)
    found = find_pdf_dir(source.pdf_root)
    if found is None:
        raise SystemExit(f"no pgN.pdf files after unzipping {source.zip_path}")
    print(f"unzipped {source.release} pages to {found}")
    return found


def safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    root = dest.resolve()
    for info in archive.infolist():
        target = (dest / info.filename).resolve()
        if root != target and root not in target.parents:
            raise SystemExit(f"unsafe path in catalog zip: {info.filename}")
    archive.extractall(dest)


def find_pdf_dir(root: Path) -> Path | None:
    if not root.exists():
        return None
    counts: Counter[Path] = Counter()
    for path in root.rglob("*"):
        if path.is_file() and PDF_PATTERN.search(path.name):
            counts[path.parent] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def _json_pair(folder: Path) -> tuple[Path, Path] | None:
    courses_path, edges_path = folder / "courses.json", folder / "edges.json"
    if courses_path.is_file() and edges_path.is_file():
        return courses_path, edges_path
    return None


def ensure_catalog_json(source: CatalogSource, pdf_dir: Path, digest: str) -> tuple[Path, Path]:
    """courses.json + edges.json for one catalog, building them if needed.

    Each catalog builds into OUT_DIR/<slug>/, with the zip's SHA-256 written
    beside them once the build succeeds. Pre-multi-catalog JSON directly in
    OUT_DIR is not reused: it has no digest, so it could come from an older zip.
    """
    pair = _json_pair(source.out_dir)
    if pair and _stamp_matches(source, digest):
        return pair
    print(f"building {source.release} catalog JSON from {pdf_dir}")
    source.out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "python3",
            "-m",
            "catalog_pipeline",
            "build",
            "--pdf-dir",
            str(pdf_dir),
            "--catalog",
            source.release,
            "--out",
            str(source.out_dir),
        ],
        check=True,
        env=os.environ,
    )
    pair = _json_pair(source.out_dir)
    if pair is None:
        raise SystemExit(f"{source.release} build did not write courses.json and edges.json")
    (source.out_dir / "catalog.sha256").write_text(digest + "\n", encoding="utf-8")
    return pair


def load_onet(conn) -> None:
    digest = files_fingerprint(ONET_FILES)
    if already_loaded(conn, "onet", digest):
        print(f"onet unchanged ({digest[:12]})")
        return
    occupations = read_occupations()
    skills = read_scored(ONET_DIR / "essential_skills.csv")
    knowledge = read_scored(ONET_DIR / "knowledge.csv")
    education = read_education()
    technologies = read_technologies()
    skill_names = sorted({name for _, _, name, _, _ in skills + knowledge})
    known_socs = {soc for soc, _, _ in occupations}
    skills = [row for row in skills if row[0] in known_socs]
    knowledge = [row for row in knowledge if row[0] in known_socs]
    education = [row for row in education if row[0] in known_socs]
    technologies = [row for row in technologies if row[0] in known_socs]
    with conn.transaction():
        conn.execute(
            "DELETE FROM text_chunks WHERE source_type IN ('occupation', 'skill')"
        )
        conn.execute("DELETE FROM occupation_skills")
        conn.execute("DELETE FROM occupation_knowledge")
        conn.execute("DELETE FROM occupation_education")
        conn.execute("DELETE FROM occupation_technologies")
        conn.execute("DELETE FROM skill_terms")
        conn.execute("DELETE FROM occupations")
        copy_rows(
            conn,
            "COPY occupations (soc_code, title, description) FROM STDIN",
            occupations,
        )
        copy_rows(
            conn,
            """
            COPY occupation_skills (soc_code, element_id, element_name, scale_id, score)
            FROM STDIN
            """,
            skills,
        )
        copy_rows(
            conn,
            """
            COPY occupation_knowledge (soc_code, element_id, element_name, scale_id, score)
            FROM STDIN
            """,
            knowledge,
        )
        copy_rows(
            conn,
            """
            COPY occupation_education (soc_code, element_id, category, percentage)
            FROM STDIN
            """,
            education,
        )
        copy_rows(
            conn,
            "COPY occupation_technologies (soc_code, name, hot_technology) FROM STDIN",
            technologies,
        )
        copy_rows(conn, "COPY skill_terms (name) FROM STDIN", [(name,) for name in skill_names])
        occupation_chunks = [
            (
                "occupation",
                soc,
                f"{title} {description}".strip(),
                json.dumps({"soc_code": soc}),
            )
            for soc, title, description in occupations
        ]
        skill_chunks = [
            ("skill", name, name, json.dumps({"name": name})) for name in skill_names
        ]
        copy_rows(
            conn,
            "COPY text_chunks (source_type, source_key, chunk_text, metadata) FROM STDIN",
            occupation_chunks + skill_chunks,
        )
        replace_ingest_run(conn, "onet", digest)
    print(
        f"loaded onet {ONET_RELEASE}: {len(occupations)} occupations, "
        f"{len(skills)} skill scores, {len(skill_names)} skill names"
    )


JOB_ZONES_FILE = ONET_DIR / "job_zones.csv"
TRANSFERABLE_SKILLS_FILE = ONET_DIR / "transferable_skills.csv"


def load_job_zones(conn) -> None:
    """O*NET job zones, which decide the careers offered (zones 4-5 need a degree).

    A source of its own ("onet_job_zones"), outside the Spark release inputs, so
    loading it never invalidates scores by itself. Reloads when the file changes
    or when an O*NET reload cleared the table (rows cascade from occupations).
    """
    if not JOB_ZONES_FILE.is_file():
        print(f"missing {JOB_ZONES_FILE}: every occupation will be offered", file=sys.stderr)
        return
    digest = files_fingerprint((JOB_ZONES_FILE,))
    present = conn.execute("SELECT EXISTS (SELECT 1 FROM occupation_job_zones)").fetchone()[0]
    if present and already_loaded(conn, "onet_job_zones", digest):
        print(f"job zones unchanged ({digest[:12]})")
        return
    known = {row[0] for row in conn.execute("SELECT soc_code FROM occupations").fetchall()}
    zones = {}
    for record in read_csv(JOB_ZONES_FILE):
        soc = (record.get("O*NET-SOC Code") or "").strip()
        zone = number(record.get("Job Zone"))
        if soc in known and zone is not None and 1 <= zone <= 5:
            zones[soc] = (soc, int(zone))
    with conn.transaction():
        conn.execute("DELETE FROM occupation_job_zones")
        copy_rows(conn, "COPY occupation_job_zones (soc_code, job_zone) FROM STDIN", list(zones.values()))
        replace_ingest_run(conn, "onet_job_zones", digest)
    print(f"job zones loaded: {len(zones)} occupations")


def load_transferable_skills(conn) -> None:
    """O*NET transferable skills (Programming, Systems Analysis, ...) for skill gaps.

    occupation_skills holds only the essential skills (Reading Comprehension,
    Writing, ...); Spark's skill evidence uses both files. A source of its own
    ("onet_transferable_skills"), outside the Spark release inputs, reloaded
    when the file changes or an O*NET reload cleared the table.
    """
    if not TRANSFERABLE_SKILLS_FILE.is_file():
        print(f"missing {TRANSFERABLE_SKILLS_FILE}: skill gaps use essential skills only", file=sys.stderr)
        return
    digest = files_fingerprint((TRANSFERABLE_SKILLS_FILE,))
    present = conn.execute("SELECT EXISTS (SELECT 1 FROM occupation_transferable_skills)").fetchone()[0]
    if present and already_loaded(conn, "onet_transferable_skills", digest):
        print(f"transferable skills unchanged ({digest[:12]})")
        return
    known = {row[0] for row in conn.execute("SELECT soc_code FROM occupations").fetchall()}
    rows = {}
    for record in read_csv(TRANSFERABLE_SKILLS_FILE):
        if (record.get("Recommend Suppress") or "").strip() == "Y":
            continue  # O*NET flags the estimate as unreliable, as Spark does
        soc = (record.get("O*NET-SOC Code") or "").strip()
        element_id = (record.get("Element ID") or "").strip()
        name = (record.get("Element Name") or "").strip()
        scale = (record.get("Scale ID") or "").strip()
        score = number(record.get("Data Value"))
        if soc in known and element_id and name and scale in ("IM", "LV") and score is not None:
            rows[(soc, element_id, scale)] = (soc, element_id, name, scale, score)
    with conn.transaction():
        conn.execute("DELETE FROM occupation_transferable_skills")
        copy_rows(
            conn,
            "COPY occupation_transferable_skills (soc_code, element_id, element_name, scale_id, score) FROM STDIN",
            list(rows.values()),
        )
        replace_ingest_run(conn, "onet_transferable_skills", digest)
    print(f"transferable skills loaded: {len(rows)} rows")


def read_occupations() -> list[tuple]:
    path = ONET_DIR / "occupation_data.csv"
    rows = {}
    for record in read_csv(path):
        soc = (record.get("O*NET-SOC Code") or record.get("onetsoc_code") or "").strip()
        title = (record.get("Title") or record.get("title") or "").strip()
        if not soc or not title:
            continue
        description = (record.get("Description") or record.get("description") or "").strip()
        rows[soc] = (soc, title, description)
    if not rows:
        raise SystemExit(f"no occupations in {path}")
    return list(rows.values())


def read_scored(path: Path) -> list[tuple]:
    rows = []
    for record in read_csv(path):
        soc = (record.get("O*NET-SOC Code") or "").strip()
        element_id = (record.get("Element ID") or "").strip()
        name = (record.get("Element Name") or element_id).strip()
        scale = (record.get("Scale ID") or "").strip()
        score = number(record.get("Data Value"))
        if not soc or not element_id or not name or not scale or score is None:
            continue
        rows.append((soc, element_id, name, scale, score))
    if not rows:
        raise SystemExit(f"no scored rows in {path}")
    return rows


def read_education() -> list[tuple]:
    path = ONET_DIR / "education.csv"
    rows = []
    for record in read_csv(path):
        element_id = (record.get("Element ID") or "").strip()
        if not element_id.startswith(("2.D", "2.E")):
            continue
        soc = (record.get("O*NET-SOC Code") or "").strip()
        category = (record.get("Category") or "").strip()
        if not category:
            category = (record.get("Element Name") or element_id).strip()
        percentage = number(record.get("Data Value"))
        if not soc or percentage is None:
            continue
        rows.append((soc, element_id, category, percentage))
    if not rows:
        raise SystemExit(f"no education rows in {path}")
    return rows


def read_technologies() -> list[tuple]:
    path = ONET_DIR / "software_skills.csv"
    rows = []
    for record in read_csv(path):
        soc = (record.get("O*NET-SOC Code") or "").strip()
        name = (record.get("Workplace Example") or record.get("Example") or "").strip()
        if not soc or not name:
            continue
        hot = (record.get("Hot Technology") or "").strip().upper() == "Y"
        rows.append((soc, name, hot))
    if not rows:
        raise SystemExit(f"no technology rows in {path}")
    return rows


def read_csv(path: Path):
    if not path.is_file():
        raise SystemExit(f"missing O*NET file: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        yield from csv.DictReader(handle)


def number(value: str | None) -> float | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_programs(conn) -> None:
    digest = files_fingerprint(PROGRAM_FILES)
    if already_loaded(conn, "programs", digest):
        print(f"programs unchanged ({digest[:12]})")
        return
    run_psql(SQL_DIR / "major_requirements.sql")
    run_psql(SQL_DIR / "classes.sql")
    with conn.transaction():
        conn.execute("DELETE FROM program_courses")
        conn.execute("DELETE FROM programs")
        conn.execute(
            """
            INSERT INTO programs (name, min_gpa, credit_requirement)
            SELECT DISTINCT ON (major) major, minimum_gpa, credit_requirement
            FROM major_requirements
            WHERE major IS NOT NULL AND btrim(major) <> ''
            ORDER BY major, (minimum_gpa IS NULL), (credit_requirement IS NULL), id
            ON CONFLICT (name) DO NOTHING
            """
        )
        conn.execute(
            """
            INSERT INTO programs (name)
            SELECT DISTINCT major
            FROM classes
            WHERE major IS NOT NULL AND btrim(major) <> ''
            ON CONFLICT (name) DO NOTHING
            """
        )
        conn.execute(
            """
            INSERT INTO program_courses (program_name, course_code, course_title, credits)
            SELECT major, NULLIF(btrim(class_number), ''), class_name, credits
            FROM classes
            WHERE major IS NOT NULL AND btrim(major) <> ''
              AND class_name IS NOT NULL AND btrim(class_name) <> ''
            """
        )
        replace_ingest_run(conn, "programs", digest)
    print("loaded programs from Major&courses SQL")


def find_syllabi_csv() -> Path | None:
    candidates = [
        SYLLABI_DIR / SYLLABI_CSV,
        Path(__file__).resolve().parents[3] / "data" / "uncc-courses" / "syllabi" / SYLLABI_CSV,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def syllabi_rows(csv_path: Path) -> list[tuple]:
    """Rows for COPY, one per (triple_id, filename); embeddings are added later."""
    rows = []
    seen = set()
    for r in read_csv(csv_path):
        key = (r.get("triple_id", ""), r.get("filename") or None)
        if key in seen:  # (triple_id, filename) is UNIQUE in syllabus_triples
            continue
        seen.add(key)
        rows.append(
            (
                r.get("triple_id", ""),
                r.get("subject", ""),
                r.get("subject_type", ""),
                r.get("subject_canonical_id") or None,
                r.get("predicate", ""),
                r.get("object", ""),
                r.get("object_type", ""),
                r.get("object_canonical_id") or None,
                float(r.get("confidence") or 0.9),
                r.get("evidence", ""),
                r.get("filename") or None,
                int(r["page_num"]) if r.get("page_num") else None,
                r.get("section_heading") or None,
            )
        )
    return rows


def load_syllabi(conn) -> None:
    """Load the triples CSV without vectors; embed_syllabus_triples fills them in.

    The CSV (~15 MB) is what the repo ships. Vectors are computed here on the
    first boot of each release rather than committed, since a full release
    with vectors runs to hundreds of MB.
    """
    if already_loaded(conn, "syllabi", SYLLABI_RELEASE):
        print(f"syllabi {SYLLABI_RELEASE} already loaded")
        return
    csv_path = find_syllabi_csv()
    if not csv_path:
        print(f"{SYLLABI_CSV} not found, skipping syllabi load")
        return
    rows = syllabi_rows(csv_path)
    with conn.transaction():
        conn.execute("DELETE FROM syllabus_triples")
        copy_rows(
            conn,
            """
            COPY syllabus_triples (
              triple_id, subject, subject_type, subject_canonical_id,
              predicate, object, object_type, object_canonical_id,
              confidence, evidence, filename, page_num, section_heading
            ) FROM STDIN
            """,
            rows,
        )
        replace_ingest_run(conn, "syllabi", SYLLABI_RELEASE)
    print(f"loaded syllabi {SYLLABI_RELEASE}: {len(rows)} triples (vectors pending)")


def load_syllabus_records(conn) -> None:
    """Structured syllabus records: courses, units, concepts, objectives.

    Reloaded when the zip's SHA-256 changes. Their text chunks are embedded
    afterwards by embed_text_chunks.
    """
    if not SYLLABUS_RECORDS_ZIP.is_file():
        print(f"{SYLLABUS_RECORDS_ZIP.name} not found, skipping syllabus records")
        return
    from backend.storage.database.operations.syllabus_records import PARSER_VERSION

    # The parser version is part of the key, so a parser fix reloads the records.
    digest = f"{file_fingerprint(SYLLABUS_RECORDS_ZIP)}:p{PARSER_VERSION}"
    if already_loaded(conn, "syllabus_records", digest):
        print(f"syllabus records unchanged ({digest[:12]})")
        return
    from backend.storage.database.operations.syllabus_records import read_zip

    records = read_zip(SYLLABUS_RECORDS_ZIP)
    rows = {key: [row for r in records for row in r[key]]
            for key in ("units", "concepts", "objectives", "prerequisites", "chunks")}
    with conn.transaction():
        conn.execute(
            "DELETE FROM text_chunks WHERE source_type IN ('syllabus_course', 'syllabus_objective')"
        )
        for table in ("syllabus_prerequisites", "syllabus_objectives", "syllabus_concepts",
                      "syllabus_units", "syllabus_courses"):
            conn.execute(f"DELETE FROM {table}")
        copy_rows(
            conn,
            """
            COPY syllabus_courses (course_code, title, description, level, prerequisites,
                                   cross_listed, source_file) FROM STDIN
            """,
            [r["course"] for r in records],
        )
        copy_rows(conn, "COPY syllabus_units (course_code, unit_number, title, inferred) FROM STDIN",
                  rows["units"])
        copy_rows(conn, "COPY syllabus_concepts (course_code, unit_number, label) FROM STDIN",
                  rows["concepts"])
        copy_rows(conn, "COPY syllabus_objectives (course_code, objective_id, text, bloom) FROM STDIN",
                  rows["objectives"])
        copy_rows(conn, "COPY syllabus_prerequisites (course_code, target_code) FROM STDIN",
                  rows["prerequisites"])
        copy_rows(conn, "COPY text_chunks (source_type, source_key, chunk_text, metadata) FROM STDIN",
                  rows["chunks"])
        replace_ingest_run(conn, "syllabus_records", digest)
    print(
        f"loaded syllabus records: {len(records)} courses, {len(rows['units'])} units, "
        f"{len(rows['objectives'])} objectives (vectors pending)"
    )


EMBED_BATCH_SIZE = 256


def embed_text_chunks(conn) -> None:
    """Fill text_chunks.embedding for every row that has no vector yet.

    A catalog or O*NET reload inserts chunks without vectors, so this step
    re-embeds exactly what was replaced. An unchanged catalog or O*NET keeps
    its vectors. On a boot where those rows already have vectors, the query
    returns at once for them.
    Each batch commits on its own, so an interrupted run resumes where it
    stopped instead of starting over.
    """
    pending = conn.execute(
        "SELECT id, chunk_text FROM text_chunks WHERE embedding IS NULL ORDER BY id"
    ).fetchall()
    if not pending:
        print("text_chunks: all rows already embedded")
        return

    # Imported here, not at module top, so the loader still runs (and the
    # API still starts) on a machine without the model installed.
    from ai.nlp.embeddings.sentence_transformer import MODEL_NAME, encode, to_pgvector

    print(f"embedding {len(pending)} text_chunks with {MODEL_NAME} ...")
    done = 0
    for start in range(0, len(pending), EMBED_BATCH_SIZE):
        batch = pending[start : start + EMBED_BATCH_SIZE]
        vectors = encode([text for _, text in batch])
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE text_chunks SET embedding = %s::vector WHERE id = %s",
                    [(to_pgvector(vec), row_id) for (row_id, _), vec in zip(batch, vectors)],
                )
        done += len(batch)
        print(f"  embedded {done}/{len(pending)}")
    print(f"embedded {done} text_chunks")


def embed_syllabus_triples(conn) -> None:
    """Fill syllabus_triples.embedding for every row that has none.

    Mirrors embed_text_chunks: per-batch commits, so a stopped container
    resumes where it left off, and a boot with nothing missing returns at once.
    """
    pending = conn.execute(
        """
        SELECT id, subject, predicate, object, evidence
        FROM syllabus_triples WHERE embedding IS NULL ORDER BY id
        """
    ).fetchall()
    if not pending:
        print("syllabus_triples: all rows already embedded")
        return

    from ai.nlp.embeddings.sentence_transformer import MODEL_NAME, encode, to_pgvector, triple_embed_text

    print(f"embedding {len(pending)} syllabus_triples with {MODEL_NAME} (first boot of this release) ...")
    done = 0
    for start in range(0, len(pending), EMBED_BATCH_SIZE):
        batch = pending[start : start + EMBED_BATCH_SIZE]
        vectors = encode([triple_embed_text(s, p, o, e) for _, s, p, o, e in batch])
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE syllabus_triples SET embedding = %s::vector WHERE id = %s",
                    [(to_pgvector(vec), row[0]) for row, vec in zip(batch, vectors)],
                )
        done += len(batch)
        if done % (EMBED_BATCH_SIZE * 20) == 0 or done == len(pending):
            print(f"  embedded {done}/{len(pending)}")
    print(f"embedded {done} syllabus_triples")


def print_counts(conn) -> None:
    tables = (
        "courses",
        "course_links",
        "programs",
        "program_courses",
        "occupations",
        "occupation_skills",
        "occupation_knowledge",
        "occupation_education",
        "occupation_technologies",
        "skill_terms",
        "text_chunks",
        "syllabus_triples",
        "syllabus_courses",
        "syllabus_objectives",
        "course_career_scores",
    )
    for table in tables:
        count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"{table}: {count}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(f"ingest command failed: {exc.cmd}", file=sys.stderr)
        raise SystemExit(exc.returncode or 1) from exc

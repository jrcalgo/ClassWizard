"""Run the real backend without Docker, for the evaluations in this folder.

Starts PostgreSQL 16 + pgvector (from the pixeltable-pgserver wheel), loads it with the app's
own loader, publishes the Spark results saved in data/lake through the app's own validation,
then serves backend.main:app on port 8000 with an in-memory Redis. Nothing in the app is changed.

    python -m venv .venv-eval
    .venv-eval/Scripts/pip install -r tests/eval/requirements.txt
    .venv-eval/Scripts/python tests/eval/run_without_docker.py --work DIR                  # serve
    .venv-eval/Scripts/python tests/eval/run_without_docker.py --work DIR -- COMMAND ...   # serve, run one command, stop

Needs .env, data/lake (Spark output, git-ignored), data/catalog_out and `psql` on PATH. The
first run embeds about 80,000 texts (roughly 15 minutes on CPU); DIR keeps the database.
With Docker, use `docker compose up` instead and run the same commands in the backend container.
"""

import argparse
import atexit
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]
PG_PORT, REDIS_PORT, API_PORT = 55432, 56379, 8000


def configure(work):
    """The container's environment: .env as compose loads it, with local paths and ports."""
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
    data = ROOT / "data"
    os.environ.update(
        POSTGRES_USER="classwizard", POSTGRES_DB="classwizard", PGPASSWORD="classwizard", PGCLIENTENCODING="UTF8",
        DATABASE_URL=f"postgresql://classwizard:classwizard@127.0.0.1:{PG_PORT}/classwizard",
        REDIS_URL=f"redis://127.0.0.1:{REDIS_PORT}/0", AUDIT_TTL_SECONDS="86400", PYTHONUTF8="1",
        CATALOG_DATASET_DIR=str(data / "_datasets/uncc-courses/catalog/dataset"), CATALOG_OUT_DIR=str(work / "catalog_out"),
        ONET_DIR=str(data / "_datasets/onet/raw_onet_data/db_31_0_csv"), PROGRAM_SQL_DIR=str(work / "sql"),
        SYLLABI_DIR=str(data / "uncc-courses/syllabi"), LAKE_DIR=str(data / "lake"), SYLLAB_MAP_DIR=str(data / "syllabCMap"),
        SYLLABUS_RECORDS_ZIP=str(data / "_datasets/uncc-courses/syllabi/syllabus-records.zip"), PYTHONPATH=str(ROOT))
    sys.path.insert(0, str(ROOT))
    if sys.platform == "win32":
        # Antivirus HTTPS scanning signs with a certificate only the Windows store trusts.
        import certifi
        pem = Path(certifi.where()).read_text(encoding="utf-8")
        pem += "".join(ssl.DER_cert_to_PEM_cert(der) for der, kind, _ in ssl.enum_certificates("ROOT") if kind == "x509_asn")
        bundle = work / "ca.pem"
        bundle.write_text(pem, encoding="utf-8")
        os.environ["SSL_CERT_FILE"] = os.environ["REQUESTS_CA_BUNDLE"] = str(bundle)
    # The loader deletes a catalog build whose checksum is stale, so give it a copy.
    if not (work / "catalog_out").exists():
        shutil.copytree(data / "catalog_out", work / "catalog_out")
    (work / "sql").mkdir(exist_ok=True)
    for path in (ROOT / "docs/Major&courses").glob("*.sql"):
        shutil.copy(path, work / "sql")


def start_postgres(work):
    import pixeltable_pgserver
    tools = Path(pixeltable_pgserver.__file__).parent / "pginstall/bin"
    tool = lambda name, *args: subprocess.run([str(tools / name), *args], stdout=subprocess.DEVNULL)  # noqa: E731
    if not (work / "pgdata").exists():
        tool("initdb", "-D", str(work / "pgdata"), "-U", "classwizard", "-A", "trust", "-E", "UTF8", "--locale=C").check_returncode()
    if tool("pg_ctl", "-D", str(work / "pgdata"), "status").returncode:
        tool("pg_ctl", "-D", str(work / "pgdata"), "-l", str(work / "pg.log"), "-w", "-o",
             f"-p {PG_PORT} -c listen_addresses=127.0.0.1", "start").check_returncode()
    atexit.register(tool, "pg_ctl", "-D", str(work / "pgdata"), "-m", "fast", "stop")
    import psycopg
    admin = os.environ["DATABASE_URL"].rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'classwizard'").fetchone():
            conn.execute("CREATE DATABASE classwizard")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")


def publish_saved_scores():
    """What refresh.py and worker.py publish, from Spark's saved files. Stale or partial files are rejected."""
    for name in ("pyspark", "pyspark.sql", "pyspark.sql.functions", "pyspark.sql.window", "pyspark.ml", "pyspark.ml.feature"):
        sys.modules[name] = MagicMock()  # imported by these modules, not used by what is called here
    import pandas as pd
    import psycopg
    from ai.recommendations.scoring import training_fingerprint, training_identity
    from ai.recommendations.skill_evidence import SCHEMA_SQL
    from ai.recommendations.spark_jobs import match_evidence, publish

    lake = publish.LAKE_DIR
    release = json.loads((lake / "gold_manifest.json").read_text())["release"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        if publish.marker(conn, "spark_als"):
            return print("scores already published")
        if release != publish.inputs_key(conn):
            raise SystemExit("data/lake was built from different inputs; rerun Spark")
        publish.load_export(conn, lake / "export/hybrid", "catalog_name, soc_code, course_code, hybrid_rating")
        publish.validate(conn, "score_stage", pd.read_parquet(lake / "silver/careers").soc_code.tolist())
        rows = conn.execute("SELECT catalog_name, soc_code, course_code, hybrid_rating FROM score_stage").fetchall()
        identity = training_fingerprint(rows)
        conn.execute("DELETE FROM course_career_scores")
        conn.execute("INSERT INTO course_career_scores SELECT * FROM score_stage")
        publish.record(conn, "spark_hybrid", release)
        publish.record(conn, "spark_hybrid_count", str(len(rows)))
        publish.record(conn, "spark_training_fingerprint", identity)
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(SCHEMA_SQL)
        match_evidence.publish_exports(conn, lake / "export/match_evidence", lake / "export/match_evidence_scores",
                                       match_evidence.score_batch(conn))
    # Only an ALS job trained on exactly these ratings is used; otherwise the app stays on hybrid scores.
    identity = training_identity(identity)
    for manifest in lake.glob("jobs/*/manifest.json"):
        if json.loads(manifest.read_text())["training_identity"] == identity and (manifest.parent / "predictions").exists():
            rows = pd.read_parquet(manifest.parent / "predictions")[["catalog_name", "soc_code", "course_code", "als_score"]]
            with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
                print("ALS published:", publish.publish_predictions(conn, rows.itertuples(index=False, name=None), identity))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    configure(work)
    start_postgres(work)
    from backend.storage.database.postgres import main as load
    load()
    publish_saved_scores()

    import fakeredis
    import httpx
    import uvicorn
    redis_server = fakeredis.TcpFakeServer(("127.0.0.1", REDIS_PORT), server_type="redis")
    threading.Thread(target=redis_server.serve_forever, daemon=True).start()
    server = uvicorn.Server(uvicorn.Config("backend.main:app", port=API_PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while thread.is_alive():
        try:
            if httpx.get(f"http://127.0.0.1:{API_PORT}/health", timeout=5).text == "OK":
                break
        except httpx.HTTPError:
            pass
        time.sleep(1)
    else:
        raise SystemExit("the backend did not start")
    print(f"serving on http://127.0.0.1:{API_PORT}", flush=True)
    command = [part for part in args.command if part != "--"]
    if command:
        code = subprocess.run([sys.executable, *command], cwd=ROOT).returncode
        server.should_exit = True
        raise SystemExit(code)
    thread.join()


if __name__ == "__main__":
    main()

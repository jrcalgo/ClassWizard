# ClassWizard
Career-aware course recommendations for UNC Charlotte students.

**[Demo video](presentation/ClassWizard_Demo.mp4)** · **[Poster](presentation/ClassWizard_Poster.pdf)** · [Deployment guide](DEPLOYMENT.md) · [Schema](docs/schema.md) · [Sprint docs](docs/sprints/)

**Team 3:** Akshat Kumar (akshuoo7) · Caleb Richardson (CalebRichardson0307) · Jackson Redman (jrcalgo) · Scott Do (Reshlynt). Mentor: Qiong Cheng.

# Project Overview

**Problem.** DegreeWorks shows what a student still needs to graduate, but not which of their remaining courses fit their career goals. Students choose courses every semester, and comparing courses by hand takes time and can mean missing career-relevant ones.

**Target users.** UNC Charlotte students exploring career paths. Advisors are supporting stakeholders.

**What it does.** A student uploads their DegreeWorks audit and picks up to five careers. ClassWizard ranks the courses that still count toward their degree by how well they teach each career's O*NET skills. It then builds a term-by-term degree plan per career, shows which skill gaps remain, and answers questions with citations to the catalog, syllabi and O*NET data.

# System Architecture

```mermaid
flowchart LR
    subgraph DATA["Shared Data Pipeline"]
        direction TB
        A["<b>SOURCES</b><br>Catalog • Syllabi • O*NET"]
        B["<b>INGESTION</b><br>Clean • Fingerprint • Embed"]
        C[("<b>STORAGE</b><br>PostgreSQL + pgvector<br>Parquet Lake")]
        D["<b>SPARK</b><br>Bronze → Silver → Gold<br>Degree-level careers"]
        A --> B --> C --> D
    end

    subgraph SCORES["Independent Publication"]
        direction TB
        H["<b>HYBRID + EVIDENCE</b><br>Publish without waiting for ALS"]
        W["<b>ALS WORKER</b><br>Rating snapshot • Retries<br>Retrain only when needed"]
        S[("<b>PUBLISHED SCORES</b><br>70% Hybrid + 30% Normalized ALS")]
        H -->|"Snapshot"| W
        H --> S
        W -->|"Compatible predictions"| S
    end

    subgraph APP["Student Application"]
        direction TB
        U["<b>REACT + FASTAPI</b><br>nginx • Upload audit • Choose careers<br>Skill graph • Concept maps"]
        Q[("<b>REDIS SESSION</b><br>Parsed audit • PII removed")]
        R["<b>RECOMMEND + PLAN</b><br>Blended → Hybrid → Cosine<br>Per-career degree plans • Skill gaps"]
        E["<b>EXPLAIN</b><br>SQL + vector retrieval<br>Local Ollama • Checked citations"]
        K[("<b>ACCOUNTS (optional)</b><br>Separate encrypted Postgres<br>Searches • Chat • No audits")]
        U --> Q --> R --> E
        E -->|"Cited answers"| U
        U -.-> K
    end

    DATA -->|"Gold ratings"| SCORES
    SCORES -->|"Scores + hybrid skill evidence"| APP
    DATA -->|"Course and syllabus evidence"| APP

    G["<b>LOCAL DOCKER COMPOSE</b><br>PostgreSQL • Accounts DB • Redis • Mailpit<br>Backend workers • nginx frontend • Ollama"]
    G -.-> DATA
    G -.-> SCORES
    G -.-> APP

    classDef source fill:#e8f0fe,stroke:#4285d4,color:#174ea6
    classDef storage fill:#e5f4e8,stroke:#39965a,color:#175b30
    classDef processing fill:#f0e8ff,stroke:#8960c5,color:#512b86
    classDef ai fill:#ffe8ed,stroke:#d45b79,color:#8c2440
    classDef application fill:#e4f5f5,stroke:#399a9a,color:#155e5e
    classDef deployment fill:#eeeeee,stroke:#777777,color:#333333

    class A source
    class C,S,Q,K storage
    class B,D,H,W processing
    class R,E ai
    class U application
    class G deployment

    style DATA fill:#005035,stroke:#005035,color:#FFFFFF
    style SCORES fill:#005035,stroke:#005035,color:#FFFFFF
    style APP fill:#005035,stroke:#005035,color:#FFFFFF
```

Source: [docs/architecture.mmd](docs/architecture.mmd) · image: [docs/architecture.png](docs/architecture.png).

| Layer | Components |
|:--|:--|
| Data sources | UNC Charlotte course catalog, course syllabi, DegreeWorks PDF, O*NET career database |
| Storage | PostgreSQL + pgvector (catalog, programs, careers, skills, syllabi, embeddings, career-course scores); Redis (DegreeWorks session data); separate encrypted accounts PostgreSQL |
| Processing | Spark Bronze / Silver / Gold Parquet tables in `data/lake` |
| AI & planning | Semantic skill matching, ALS career-course recommender, rule-based recommender, constraint-based degree planner, LLM explanation layer |
| User application | React web app: upload DegreeWorks, choose careers, set term preferences, explore the skill graph and concept maps, chat, optional accounts |
| Outputs | Recommended courses, per-career degree plans, skill-gap view, cited explanations |

**Data flow.** On first boot the backend loads the catalog, O*NET, programs and syllabi into PostgreSQL and embeds the text. Spark then rates every career × course pair. The hybrid ratings and their evidence are published right away, and a separate ALS worker blends in its predictions once training finishes. When a student uploads an audit, it is parsed with PII removed and kept in Redis. `/recommend` and `/plan` rank and schedule the remaining courses, and `/explain` answers questions from retrieved evidence.

### Web app

The frontend is a React + TypeScript single-page app in `new_frontend/` (Vite, Tailwind, Radix/shadcn-style components, React Flow, TanStack Query). In Docker, nginx builds and serves it and proxies `/api/*` to the backend, so the page and the API share one origin. The original Streamlit MVP is still in `frontend/` but is no longer started.

- **Search preferences** (audit upload, careers, credits, summer terms, priority) are in the left menu. It closes when a search finishes, and the hamburger reopens it.
- **Careers:** any career needing a bachelor's or graduate degree can be chosen (O*NET job zones 4-5, about 380), plus a few hand-picked computing careers such as Web Developers. Careers are grouped by SOC job family, searchable, and up to 5 can be chosen. Spark scores exactly this set (`ai/recommendations/career_set.py`).
- **Skill graph:** on the left are your taken courses that are prerequisites of the most recommended courses (up to 8), with one node per career.
  - Each career gets its own degree plan. The audit's remaining requirements (named courses, choices, and elective pools such as "6 Credits in ITSC 4@") are filled with the eligible courses that close the most of that career's important O*NET skill gaps. Missing prerequisites are pulled in, then free electives up to the credits still needed.
  - Click a career to expand it into a term-by-term timeline with prerequisite lines; several careers can be open at once. Click a course to open its interactive concept map.
- **Results panel:** recommendations, the term **sequence** (within your credit cap, summer optional at 9 credits max) and **skill gaps**. Skill gaps lists each important O*NET skill as missing (with a swap that stays within your degree requirements), covered by recommended courses, or already covered by your completed courses' syllabi. Both are built per request from the session audit (`POST /plan`) and never saved.
- **Plan assistant chat** sits under the graph. The theme menu (Light, Dark, System) is next to **Sign in**.
- **Accounts are optional.** With an account (email + password, or Google), careers, preferences, recommended courses, chat and an activity log are kept encrypted in the separate accounts database. The DegreeWorks audit is never stored. Accounts can be deleted along with all their data.

# Data and Database

| Source | Type | Size | Access |
|:--|:--|:--|:--|
| DegreeWorks audit | PDF | Per upload | User upload; Redis session cache |
| UNCC course catalog | PDF → JSON | 38 PDFs; 16.14 MB | Repository dataset (`data/_datasets/uncc-courses/catalog/`) |
| Syllabus records | JSON | 2,371 records; 4.55 MB | Repository dataset (`syllabus-records.zip`) |
| Syllabus triples | CSV | 62,274 rows; 14.68 MB | Repository dataset (`valid_triples_for_postgres.csv`) |
| O*NET | CSV | 169,015 rows; 22.29 MB | Local dataset files (`data/_datasets/onet`) |

**Why these databases.**
- **PostgreSQL** holds the relational data: courses and their prerequisite links, programs, and careers with their skills.
- **pgvector** keeps the 384-dimension embeddings in that same database with an HNSW cosine index, so one query can combine SQL filters with semantic search.
- **Redis** holds the parsed audit with a TTL, so student data expires on its own and is never written to disk.
- **Accounts** live in a separate PostgreSQL service with per-user encryption, so a leak of the course database exposes no user data.
- **Spark** writes Parquet so each Bronze/Silver/Gold layer can be rebuilt and checked on its own.

**Schema.** See [docs/schema.md](docs/schema.md) for the table groups. The main tables are `courses`, `course_links`, `occupations` and `occupation_skills`, the `syllabus_*` tables, `text_chunks` (embeddings) and `course_career_scores` (Spark output). Sample rows are in [docs/db-samples/](docs/db-samples/).

**Handling.**
- Course codes are normalized and each catalog keeps its own identity (`Undergraduate 2026-2027`, `Graduate 2026-2027`).
- Every load is fingerprinted by SHA-256 in `ingest_runs`, so reboots skip unchanged sources.
- Student names, IDs and advisor names are removed when the audit is parsed.

# AI Integration

| Component | Model / service | Connected data |
|:--|:--|:--|
| Embeddings | `all-MiniLM-L6-v2` (sentence-transformers, 384 dims) | Courses, syllabus summaries/objectives/triples, careers and skills, in pgvector |
| Career-course ratings | Spark: text similarity + matched O*NET skills → 0-5 hybrid rating | Silver catalog, syllabus and O*NET tables |
| Recommender | Spark MLlib ALS (career = user, course = item) | Gold hybrid ratings |
| Explanations (RAG) | Local Ollama (`EXPLAIN_MODEL`, default `qwen3:8b`); OpenRouter optional | Retrieved catalog, syllabus, career and score evidence |

### Recommendation scoring

`/recommend` ranks by `0.70 × hybrid_rating + 0.30 × normalized_als_score` when complete, current blended scores exist. Otherwise it uses complete hybrid ratings, and otherwise cosine similarity for the whole request. ALS normalization is `5 × PERCENT_RANK()` over each catalog/career partition. Responses report `scoring_method` (`spark_blended`, `spark_hybrid` or `cosine_similarity`), the scoring version, and per-career scores. Scores are relative ranking signals, not probabilities.

Publishing checks that every loaded catalog course is covered for every degree-level career. It rejects missing, extra, duplicate or non-finite scores, and swaps scores and release metadata in atomically. A change to the input release or scoring version triggers a rebuild.

### Chatbot (RAG)

Questions are embedded and searched in pgvector by cosine similarity. `CHAT_MODE` in `.env` picks the path:

- `explain` (default): `/explain` retrieves courses matching the question through syllabus summaries, learning objectives and catalog descriptions, plus related courses from the student's remaining requirements and careers. The local Ollama model answers in at most four sentences and cites evidence IDs, such as `[ITSC 3160]`.
- `chat`: `/chat` retrieves the five closest syllabus triples at the student's level and answers through `LLM_MODE` / `LLM_MODEL`.

`/explain` can also cite the syllabus concepts behind Spark's skill matches, with the source statement, filename and page. Only matches with confidence ≥ 0.80 and similarity ≥ 0.70 are used, at most three per answer and two per course. These statements come from extraction records and are not verified word for word against the PDFs.

### Handling incorrect or unsupported responses

- Every citation is checked against the retrieved evidence, and the sources are shown under the answer.
- When the evidence does not answer the question, the reply is "not found in the data".
- Missing or stale blended scores fall back to hybrid ratings, then cosine similarity.
- Invalid or unreadable audits ask for a valid upload. An expired session asks for a re-upload. If Redis or Ollama is down, the API returns a clear 503 and recovers when the service is back.
- Student names, IDs and advisor names never reach either model. Remote models are off unless `EXPLAIN_ALLOW_REMOTE=1`.

# Evaluation and Results

*Preliminary results, as shown on the poster.*

| Evidence | Result | How measured |
|:--|:--|:--|
| Tests | 77/77 targeted tests passed | `pytest` suite in `tests/` |
| Functional | 51/51 API checks | Mock DegreeWorks audit |
| AI quality | ALS RMSE **0.49** vs 0.97 (course average) / 1.44 (overall average) baselines | 80/20 split of the Gold ratings (`spark_jobs/model.py`) |
| Latency | 2.2 s median | API response time |
| Reliability | Bad PDFs → clear errors; Redis or Ollama down → 503, then recovery | Fault injection, malformed audits |

**RAG vs. no RAG** (same model):

| Question | Without RAG | With RAG |
|:--|:--|:--|
| Which courses teach SQL and database design? | Named a course that does not exist ("ITIS 3136") | ITSC 3160, describing data models, design and relational (SQL) databases |
| Does ITSC 3160 cover NoSQL? | "I am not aware… check the syllabus" | Yes, quoting "non-relational databases" from the course description |
| **Total** | 0/2 correct, 1 made up | 2/2 correct and cited |

**What worked.** Grounding removed the made-up courses. ALS beat both baselines by a wide margin. The API stays usable while Spark runs in the background.

**What didn't.** About 30-40% of courses have no syllabus, so their evidence is weaker. CPU-only answers from the local LLM can be slow. RMSE only shows that ALS reproduces our own hybrid ratings, not that the recommendations are good for students (see Future Work).

An end-to-end `/explain` evaluation set is in `tests/eval/explain_eval.json` (`tests/test_explain_eval.py`).

# Setup and Deployment

**Requirements:** Docker Desktop with 8 GB+ memory (less with a smaller `EXPLAIN_MODEL`). Nothing else is needed on the host.

```bash
cp .env.example .env      # defaults work locally; change the passwords
docker compose up
```

| Service | Address |
|:--|:--|
| Web app | http://localhost:8501 (must match `PUBLIC_BASE_URL`, so Google sign-in and email links work) |
| API health | http://127.0.0.1:8000/health |
| Mail inbox (verification and password-reset emails) | http://127.0.0.1:8025 |
| Spark UI (while the pipeline runs) | http://localhost:4041 |

**Environment variables** (all documented in [.env.example](.env.example)):
- `POSTGRES_*`, `ACCOUNTS_DB_*`: database credentials.
- `EXPLAIN_MODEL`, `OLLAMA_URL`, `EXPLAIN_TIMEOUT`: local LLM settings.
- `CHAT_MODE`, `LLM_*`: chat path and provider.
- `PUBLIC_BASE_URL`, `FRONTEND_PORT`: web address.
- `GOOGLE_CLIENT_ID`/`SECRET` (optional): Google sign-in.
- `SMTP_*`: email.

Account encryption keys are generated on first boot into the `accounts-keys` volume. See [DEPLOYMENT.md](DEPLOYMENT.md) for Google sign-in, smaller models, GPU use, and using an Ollama already running on the host.

**First boot (15-20 minutes).**
- The backend image includes PyTorch, Java 17 and PySpark.
- It unzips each catalog zip in `data/_datasets/uncc-courses/catalog/dataset/` (`undergraduate-catalog-YYYY-YYYY.zip`, `graduate-catalog-YYYY-YYYY.zip`). Each zip becomes its own catalog, and each audit is ranked against the catalog for its level.
  - Only the undergraduate zip is in the repo, so graduate audits get a "catalog is not loaded yet" message.
  - The folder inside that zip is spelled `undegraduate-catalog-2026-2027` (missing an r).
- It embeds the syllabus triples and syllabus records and loads PostgreSQL.
- Then it starts the Spark pipeline in the background. The API works right away, and the career-course scores arrive later (follow with `docker compose logs -f backend`).
- The frontend waits until the backend is healthy.

**Persistence and rebuilds.**
- The database lives in the `pgdata` volume. `docker compose down` keeps it; `docker compose down -v` drops it, so the next boot reloads everything.
- Later boots skip the catalog, O*NET and programs when their SHA-256 is already in `ingest_runs`.
- Syllabi reload only when `SYLLABI_RELEASE` in `backend/storage/database/postgres.py` changes.
- To clear the image and build cache (this keeps the database): `docker compose down --rmi local && docker builder prune --all`.

**Frontend development** (with the stack running):

```bash
cd new_frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to the backend on :8000
npm test             # vitest
npm run lint && npm run typecheck
```

### Optional: hosted model (OpenRouter)

Set these in `.env` and restart with `docker compose up -d`. Prompts then leave your machine. `EXPLAIN_ALLOW_REMOTE=0` returns `/explain` to Ollama only.

```bash
LLM_MODEL=openrouter/meta-llama/llama-3.1-70b-instruct
LLM_API_KEY=<your OpenRouter key>
EXPLAIN_MODEL=openrouter/meta-llama/llama-3.1-70b-instruct
EXPLAIN_ALLOW_REMOTE=1
```

### Spark pipeline (ALS recommender)

`ai/recommendations/spark_jobs/` rates how well every course fits every career, then trains a Spark MLlib ALS model on those ratings. The verified local run spent about 19 minutes in Gold scoring alone. To run it by hand:

```bash
docker compose exec backend sh -c "python3 -m ai.recommendations.spark_jobs.run_all | tee /data/lake/sprint4_results.txt"
```

| Step | What it does |
|:--|:--|
| bronze | Loads the catalog (from Postgres), the syllabus triples CSV and 6 O*NET CSVs into Parquet as-is |
| silver | Cleans course codes, removes nulls and duplicates, joins catalog and syllabus courses, keeps degree-level careers (job zones 4-5) plus the hand-picked computing careers |
| gold | Rates every career × course pair 0-5 from text similarity and matched O*NET skills |
| queries | Two Spark SQL queries: best courses for Data Scientists, and subjects covering the most in-demand technologies |
| publish_hybrid | Atomically publishes Gold ratings, independently of ALS |
| evidence | Publishes source-linked support for the hybrid component |

- `python3 -m ai.recommendations.spark_jobs.worker --once` trains and publishes ALS once. On startup a retrying supervisor runs it automatically.
- `run_all --steps evidence` refreshes evidence from already-built artifacts, without embeddings or ALS training. It rejects incompatible artifacts instead of retraining.
- After a schema or scoring change, run `run_all` in full.
- Tables go to `data/lake/` (git-ignored).

Check the scores:

```bash
docker compose exec backend psql -h postgres -U classwizard -d classwizard -c "SELECT course_code, als_score FROM course_career_scores WHERE soc_code = '13-2011.00' ORDER BY als_score DESC LIMIT 5;"
```

Or query the lake from `docker compose exec backend python3`:

```python
from ai.recommendations.spark_jobs.session import get_spark, read_table
spark = get_spark()
read_table(spark, "gold", "ratings").createOrReplaceTempView("ratings")
read_table(spark, "silver", "courses").createOrReplaceTempView("courses")
spark.sql("""
    SELECT r.course_code, c.title, r.rating
    FROM ratings r JOIN courses c ON c.course_code = r.course_code
    WHERE r.soc_code = '15-1252.00'
    ORDER BY r.rating DESC LIMIT 10
""").show(truncate=False)
```

To prepare six before/after explanation samples and a review rubric (uses only the configured local Ollama; marked pending if it is unavailable):

```sh
docker compose exec backend python3 -m ai.nlp.explanations.review_skill_matches --output /data/lake/skill_match_review.json
```

### Data tools

- **catalog-scrape** (`data/uncc-courses/catalog`): turns the UNC Charlotte "Course Descriptions" print-outs into validated JSON. It needs Python 3.10+ and poppler's `pdftotext` on PATH.
  ```bash
  pip install -e ".[dev]"
  python -m catalog_pipeline build --pdf-dir path/to/pdfs --catalog "Undergraduate 2026-2027" --out out/
  ```
- **syllabi_pipeline**: turns syllabus concept extractions into `data/uncc-courses/syllabi/valid_triples_for_postgres.csv`.

# Limitations and Future Work

**Current limitations (implemented system):**
- About 30-40% of courses have no syllabus, so their recommendations rest on catalog text and their evidence is weaker.
- Only the undergraduate 2026-2027 catalog is loaded, and the data covers UNC Charlotte only.
- The first boot takes 15-20 minutes on CPU, and local LLM answers can be slow.
- It runs on local Docker Compose only; there is no cloud deployment.
- Results are preliminary. ALS RMSE measures agreement with our own hybrid ratings, not real student outcomes.
- Syllabus skill-match quotes come from extraction records and are not verified against the PDFs.

**Industry panel feedback.** Reviewers valued:
- connecting academic planning to career goals;
- combining DegreeWorks, syllabi and O*NET data;
- comparing the recommender against baselines.

They saw uses beyond higher education, such as hiring and job search. Their recommendations shape the plan below.

**Planned (not implemented):**
- **Validate beyond RMSE:** review recommendations with academic advisors and students for academic feasibility and career relevance.
- **Less manual data collection:** gather syllabi for missing courses automatically, falling back to the catalog, and make ingestion reusable across universities.
- **Goal-oriented planning:** constraints such as "graduate within three years".
- **User experience:** more value beyond document search and summarization; more thorough health checks.
- **Scale:** cloud deployment and GPU embedding.
- **Pilot and market:** a pilot with students and advisors, and a look at competing tools and commercialization.

# Team Contributions

**Akshat Kumar**
- Graph and concept-map visualizations
- Streamlit UI and styling
- Collected syllabus files

**Caleb Richardson**
- Course and major-requirement SQL data
- pgvector setup and the syllabus-triple embedding pipeline (`syllabi_pipeline/`)
- First Spark Bronze/Silver/Gold pipeline and ALS recommender
- Structured syllabus records loaded into Postgres and RAG retrieval
- Concept-map fixes, test updates, sprint documents

**Jackson Redman**
- Docker build and deployment (DEPLOYMENT.md)
- Catalog scraper; catalog, programs and O*NET loaded into Postgres
- Hybrid + ALS blended scoring, independent publication, ALS worker, skill evidence for RAG
- React/TypeScript frontend, encrypted accounts, Google sign-in
- Per-career degree plans, term sequence, skill gaps

**Scott Do**
- DegreeWorks PDF parser with PII removal
- Recommendation pipeline and the `/explain` RAG pipeline with citation checks
- Ollama in Docker
- End-to-end `/explain` evaluation harness and hallucination fixes

# Technologies

PostgreSQL, pgvector, Redis · Python, FastAPI · React, TypeScript, Vite, Tailwind CSS, React Flow, TanStack Query, nginx · sentence-transformers, spaCy, Ollama, LiteLLM · pdfplumber, poppler · Apache Spark (PySpark 3.5, Spark SQL, MLlib ALS), Java 17 · Docker Compose

# Database schema

Full DDL: [backend/schema.sql](../backend/schema.sql) (main database) and [backend/accounts/schema.sql](../backend/accounts/schema.sql) (accounts database). Sample rows: [db-samples/](db-samples/).

## Main database (PostgreSQL 16 + pgvector)

| Group | Tables | Key |
|:--|:--|:--|
| Load tracking | `ingest_runs` | `(source, release)`: SHA-256 of each loaded source, so reboots skip unchanged data |
| Catalog | `courses`, `course_links` | `(catalog_name, code)`; links hold prerequisite/corequisite edges |
| Programs | `programs`, `program_courses` | `program_name` |
| O*NET careers | `occupations`, `occupation_job_zones`, `occupation_skills`, `occupation_knowledge`, `occupation_transferable_skills`, `occupation_education`, `occupation_technologies`, `skill_terms` | `soc_code` |
| Syllabi | `syllabus_courses`, `syllabus_units`, `syllabus_concepts`, `syllabus_objectives`, `syllabus_prerequisites`, `syllabus_triples` | `course_code`; triples keyed by `(triple_id, filename)` |
| Vectors | `text_chunks.embedding`, `syllabus_triples.embedding` | `vector(384)`, HNSW cosine index |
| Spark output | `course_career_scores` | `(catalog_name, soc_code, course_code)`: `hybrid_rating`, `als_score`, `normalized_als_score`, `blended_rating` |
| Match evidence | `course_career_match_evidence`, `course_career_match_publication` | Syllabus concepts behind each career-course skill match |

DegreeWorks audits are never written here. They are parsed (names, IDs and advisors removed) and kept in Redis for the page session only.

## Accounts database (separate `accounts-db` service)

`users`, `user_sessions`, `email_tokens`, `searches`, `chat_messages`, `activity_log`.
Every stored value is AES-256-GCM encrypted under a per-user key (`*_enc`), and lookups use HMAC hashes (`*_hash`). Only IDs, foreign keys and timestamps are plaintext. Deleting a user cascades to all of their rows.

## Data lake (Parquet, `data/lake/`)

Spark writes Bronze (raw), Silver (cleaned, joined, degree-level careers only) and Gold (career x course ratings, ALS predictions) tables. See the Spark section of the [README](../README.md#spark-pipeline-als-recommender).

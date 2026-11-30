# Deployment

ClassWizard runs with Docker Compose. Docker is the only thing you need to install; the chatbot's language model (Ollama) runs in its own container.

## First time

1. Create your settings file and set `POSTGRES_PASSWORD`:
   ```bash
   cp .env.example .env
   ```
   Accounts need no keys in `.env`: they are generated on first boot (see [Accounts and email](#accounts-and-email)). Set `ACCOUNTS_DB_PASSWORD` for the accounts database.
2. Give Docker Desktop 8 GB of memory or more (Settings > Resources) for the default `qwen3:8b` model. With less, pick a smaller model (see [Chatbot model](#chatbot-model)).

To use a hosted model (OpenRouter) instead, see "Optional: hosted model" in the README.

3. Build and start everything:
   ```bash
   docker compose up --build
   ```

The first build takes ~10-15 minutes. The first start takes several more minutes while the catalog loads, syllabi, and syllabus records are embedded.

On the first start, the `ollama-pull` container also downloads the chatbot model (`qwen3:8b`, about 5 GB) into the `ollama` volume and then exits. The rest of the app works while it downloads; the chat panel answers once it finishes. Watch it with `docker compose logs -f ollama-pull`. Later starts skip the download.

When it's ready, `curl http://127.0.0.1:8000/health` returns `OK`. Then open http://127.0.0.1:8501. Verification and password-reset emails land in Mailpit at http://127.0.0.1:8025.

## Accounts and email

- **Public address.** Set `PUBLIC_BASE_URL` to the address people open, e.g. `https://classwizard.example.edu`. It is used for email links and the Google redirect, and it decides whether the session cookie is `Secure`. State-changing requests from any other origin are refused. Add extra origins to `ALLOWED_ORIGINS` if you need them.
- **Google sign-in.** See [Google sign-in](#google-sign-in) below.
- **Real email.** Point `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM` at your mail server. Set `SMTP_STARTTLS=1` (port 587) or `SMTP_SSL=1` (port 465), and skip the dev inbox with `--scale mailpit=0`.
- **Separate database.** Accounts live in their own Postgres service, `accounts-db`, in the `accountsdata` volume. The course database holds no account data. Its old account tables are dropped on boot.
- **No audits.** DegreeWorks audits are never stored, for anyone. A saved search keeps the careers, preferences, recommended courses (without which prerequisites were met or which requirement each satisfies) and the conversation. The first chat message is saved without the file name or audit summary.
- **Encryption.**
  - Each user has a random salt, and their data key is derived from it with HKDF-SHA256 and a master key.
  - Every stored value is encrypted with AES-256-GCM, with a fresh nonce: email, display name, searches, chat, activity, IP addresses and user agents.
  - Values that must be looked up (email, Google account id, session and email tokens) are stored only as HMAC-SHA256 under a separate secret key.
  - Passwords are hashed with scrypt and a per-password salt.
  - Only row ids, links between rows, and timestamps are plaintext.
- **Keys.** The keys are generated on first boot into the `accounts-keys` volume, in `keys.json` with mode 600: the master key, the lookup key, and the Google sign-in state key.
  - Back up `accounts-keys` together with `accountsdata`. Without the keys, the database is unreadable.
  - `docker compose down -v` deletes both, which removes every account.
- **If storage is down.** If the accounts database or the keys are unavailable, the app keeps working anonymously and hides **Sign in**.

## Google sign-in

Google sign-in needs an OAuth client from your own Google Cloud project. For local use, register `http://localhost:8501`. Add a deployed domain the same way, with its own `PUBLIC_BASE_URL`.

1. Open <https://console.cloud.google.com/>, sign in, and create a project (for example "ClassWizard").
2. Go to **APIs & Services → OAuth consent screen**:
   1. Choose **External**.
   2. Fill in the app name and the support and developer emails.
   3. Keep the scopes `openid`, `email` and `profile` (the defaults are enough).
   4. Under **Test users**, add every Gmail address that should be able to sign in while the app is in Testing mode.
3. Go to **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - **Application type:** Web application.
   - **Authorized JavaScript origins:** `http://localhost:8501`.
   - **Authorized redirect URIs:** `http://localhost:8501/api/auth/google/callback`.
4. Copy the client ID and secret into `.env`:
   ```
   GOOGLE_CLIENT_ID=....apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   ```
5. Run `docker compose up -d backend`. `curl -s localhost:8501/api/config` should then report `"google_enabled": true`, and **Continue with Google** appears on the sign-in and sign-up screens.

If Google shows `redirect_uri_mismatch`, the URI in step 3 must match `PUBLIC_BASE_URL` + `/api/auth/google/callback` exactly. That includes `localhost` vs `127.0.0.1` and the port.

Independent background refresh and ALS supervisors publish hybrid ratings and then blended scores in `course_career_scores`. Compatible rating matrices reuse saved ALS predictions.

## Chatbot model

`EXPLAIN_MODEL` in `.env` picks the model. Only Ollama models are allowed (`ollama_chat/...` or `ollama/...`), so student data never leaves your machine. EXPLAIN_ALLOW_REMOTE=1 permits a hosted model; see the README.

| Model | Download | Docker memory |
|:--|:--|:--|
| `ollama_chat/qwen3:8b` (default) | ~5 GB | 8 GB+ |
| `ollama_chat/qwen3:4b` | ~2.5 GB | 6 GB+ |
| `ollama_chat/qwen3:1.7b` | ~1.4 GB | 4 GB+ |

After changing it, run `docker compose up -d` again to pull the new model.

On CPU an answer usually takes 10-60 seconds with `qwen3:8b`. qwen3's "thinking" pass is turned off (`EXPLAIN_THINK=false`), because it made answers about 5x slower and its reasoning is discarded before the answer is shown. The backend gives up after `EXPLAIN_TIMEOUT` seconds (default 180, keep it below 240) and shows the retrieved facts instead. An uploaded audit is kept for `AUDIT_TTL_SECONDS` (default 600) after the page last touched it; keep that longer than `EXPLAIN_TIMEOUT`.

### Use an NVIDIA GPU

Much faster. Needs an NVIDIA driver plus Docker Desktop with WSL 2 (Windows) or the NVIDIA Container Toolkit (Linux):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

### Use Ollama on your own machine

If you already run Ollama outside Docker and have pulled the model, set this in `.env`:

```
OLLAMA_URL=http://host.docker.internal:11434
```

Then skip the bundled containers:

```bash
docker compose up -d --scale ollama=0 --scale ollama-pull=0
```

### Free the disk space

The model stays in the `ollama` volume. `docker compose down -v` deletes it along with the database.

## Redeploy after a code change

```bash
docker compose up -d --build
```

Your database is kept, and only changed parts rebuild. Rebuilds take substantially less time than the initial build.

## Restart

```bash
docker compose down
docker compose up -d
```

## Start over with an empty database

This deletes all loaded data, then loads it again on the next start. It also deletes the downloaded chatbot model, which is downloaded again.

```bash
docker compose down -v
docker compose up -d --build
```

## Clear the build cache

```bash
docker compose down --rmi local
docker builder prune --all
```

## See the logs

```bash
docker compose logs -f backend
```

Spark publishes catalog-qualified scores only after validating complete coverage and finite ratings. The release fingerprint includes the scoring version and loaded input releases; the published row count and timestamp are recorded in `ingest_runs`. Follow the rebuild with `docker compose logs -f backend`. Publication reports the verified score count; failures keep the previous batch intact. The API uses Spark hybrid ratings only when the requested course–career pairs are complete and current, otherwise it uses cosine similarity for the entire request.

Skill-match evidence is refreshed separately from scores. `--check-evidence` uses the same exit convention as `--check`: 0 means refresh needed, 1 means current. On restart, current scores with stale evidence trigger only `--steps evidence`; incompatible artifacts produce an explicit error and ordinary RAG continues without scoring-match claims. Evidence and metadata are replaced together, and each explanation reads scores and evidence in one repeatable-read snapshot.

When catalog-loader or syllabus-parser versions change, startup reloads their records and invalidates the previous score/evidence fingerprints. This can trigger a full Spark rebuild; ordinary cosine ranking remains the fallback while current hybrid scores are unavailable, and stale skill-match citations are withheld. Merging code alone does not reload data. Plan for the reload before restarting a deployed backend; runtime depends on hardware (a recent local run spent about 19 minutes in Gold scoring alone).

### Independent hybrid and ALS publication

Startup launches the hybrid/evidence refresher and a separate ALS supervisor before
starting the API. Hybrid ratings become available as soon as Gold publication
commits; evidence errors and ALS training failures do not delay recommendations.
Both supervisors retry after 30 seconds, doubling to a 15 minute maximum. Successful
supervisors check freshness every 30 seconds; the frontend does not poll.

For an explicit refresh using compatible saved Gold artifacts:

```sh
docker compose exec backend python3 -m ai.recommendations.spark_jobs.run_all --steps publish_hybrid,evidence
```

For a complete hybrid rebuild, use `--steps bronze,silver,gold,publish_hybrid,evidence`.
For one-shot ALS training and atomic publication:

```sh
docker compose exec backend python3 -m ai.recommendations.spark_jobs.worker --once
```

Jobs retain their immutable rating snapshot, predictions, model and training identity
under `/data/lake/jobs/<job-id>`. Retry publication of a saved job with
`python3 -m ai.recommendations.spark_jobs.worker --publish-job /data/lake/jobs/<job-id>`.
Superseded jobs are rejected. A nonblocking `.als.lock` prevents duplicate workers;
the hybrid publisher uses a separate pipeline lock.

`SCORING_VERSION` versions hybrid rules; `ALS_TRAINING_VERSION` versions ALS settings
and training behavior; `BLEND_VERSION` and `HYBRID_WEIGHT` version the 70/30 blend.
Change the relevant version whenever its rules change. Blend-only changes reuse raw
predictions without training. Training fingerprints include catalog, career, course
and rating thousandths, excluding ingest timestamps and evidence provenance.

The API chooses complete current blended scores, then complete hybrid ratings,
then cosine similarity for the whole request. `score_components_by_occupation`
exposes compatible component values, with unavailable components set to null.

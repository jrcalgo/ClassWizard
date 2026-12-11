# Evaluation

Two evaluations of the running app: a three-way RAG comparison (below) and [career recommendation examples](career_examples.md).

## RAG comparison: results

40 questions, the same model for every baseline (Llama 3.1 70B through OpenRouter to simulate a local model, since my laptop is not strong enough for even smaller ones, temperature 0.1), run once on 2026-12-11.

| Baseline | Correct | 95% CI | Partial | Wrong | Fabricated |
|:--|:--|:--|:--|:--|:--|
| No RAG | 11/40 | 16%-43% | 2 | 27 | 27 |
| Text-only RAG | 27/40 | 52%-80% | 2 | 11 | 2 |
| KG-grounded RAG (the app) | **30/40** | 60%-86% | 5 | 5 | 1 |

"Fabricated" counts answers with something false or invented. It overlaps the other columns.

| Correct by question type | No RAG | Text-only RAG | KG-grounded RAG |
|:--|:--|:--|:--|
| Course facts | 1/10 | 8/10 | 7/10 |
| Prerequisites | 0/5 | 3/5 | 4/5 |
| Degree requirements | 0/5 | 0/5 | 4/5 |
| Career skills | 3/10 | 6/10 | 6/10 |
| Unanswerable, fake course or prompt injection | 7/10 | 10/10 | 9/10 |

**What this shows**
- **Retrieval clearly helps.** Both RAG baselines beat no RAG (exact McNemar p < 0.001), and fabricated answers fall from 27 to 2 (text-only) and 1 (KG).
- **KG-grounded RAG scores slightly above text-only, but the gap is not statistically significant** (5 questions won, 2 lost, p = 0.45).
- **The gap is the student's record, not the graph.** Four of the five wins need the student's audit, which the text baseline never sees. Without the eight audit questions, KG scores 26/32 and text-only 27/32. The fifth win is luck: the citation filter cut a correct sentence from the text-only answer.
- **The syllabus-to-O\*NET skill links did not decide any question.** Four KG answers cited one, and none of those four did better than text-only.

**Failures worth fixing in the app**
- **The citation filter can remove the answer itself.** It deletes any sentence without a citation, so students can get a reply starting "This course covers..." with the course never named. It removed at least one sentence from 20 of the 40 text-only answers, and the app uses the same filter.
- **Search misses obvious courses.** "Which courses teach SQL and database design?" is refused, because ITSC 3160 ranks 31st among courses for that wording. The main README shows this question as a success, and that no longer reproduces.
- **"Technologies" are listed alphabetically.** Asked what software developers use, the app answers with AJAX and Adobe products. (`_career_items` in `ai/nlp/explanations/retrieval.py`)

## How it was done

| Baseline | What the model was given |
|:--|:--|
| No RAG | The question and basic student context (level, major, catalog year, credits) |
| Text-only | Plus 10 text items: vector search over the catalog, syllabi and O\*NET, and the full catalog entry, prerequisites included, of any course named |
| KG-grounded | The app's real `POST /explain`: text plus the student's requirements and course status, prerequisite links, O\*NET skills, and syllabus-to-skill matches |

- **Real app:** PostgreSQL 16 with pgvector, loaded by the app's own loader, with the published blended scores. Docker was replaced by a script, and Redis by an in-memory copy. Application code is unchanged.
- **Questions first:** the questions and what counts as correct ([rag_questions.json](../../tests/eval/rag_questions.json)) were written before any answer was generated.
- **Blind grading:** answers were shuffled with the baseline hidden, then judged against the written criteria.
- **Recheck:** every answer was then read again with the baseline visible, asking whether it actually says the relevant information. Nine grades changed. This includes K01, whose criterion only the KG baseline could meet, so any answer with real data science skills now counts.
- **Student data:** [ai_senior.json](../../tests/eval/audits/ai_senior.json) is a real audit with name, ID and grades removed. It gave the same `/recommend` response as the original PDF.

**Limits**
- Blinding was imperfect: no-RAG answers are recognizable by style, "not found in the data" only appears with RAG, and the grader saw a few labeled answers in the run log.
- One student, one model, one run. The model is not fully repeatable: one refused question was answered well when asked again.
- The text-only baseline is our design. A weaker or stronger one would change the gap.

## Check it yourself

**Recompute the tables** from the saved answers and grades. Needs only Python:

```bash
python tests/eval/rag_grade.py score docs/evaluation/rag_results.json docs/evaluation/rag_grades_rechecked.csv
```

**Grade it yourself.** This makes a blank blind sheet; fill in `verdict`, `fabricated` and `note`, then run `score` on it:

```bash
python tests/eval/rag_grade.py sheet docs/evaluation/rag_results.json my_grades.csv
```

**Rerun everything** (Windows, Python 3.13, no Docker). Needs `.env` with the OpenRouter key, `psql` on PATH, and two folders that are not in git: `data/lake` from a Spark run and `data/catalog_out`. The first start takes about 20 minutes.

```bash
python -m venv .venv-eval
.venv-eval/Scripts/pip install -r tests/eval/requirements.txt
.venv-eval/Scripts/python tests/eval/run_without_docker.py --work ../eval_work -- tests/eval/career_examples.py --out examples.json
.venv-eval/Scripts/python tests/eval/run_without_docker.py --work ../eval_work -- tests/eval/rag_compare.py tests/eval/audits/ai_senior.json --out raw.json
python tests/eval/rag_grade.py tidy raw.json results.json
```

The career examples should match exactly. RAG answers will vary slightly between runs.

| File | What it proves |
|:--|:--|
| [rag_results.json](rag_results.json) | All 40 questions, each with its three answers labeled by baseline, plus the git commit, input checksums and database release |
| [rag_results_evidence.json](rag_results_evidence.json) | The exact evidence the model was given for each RAG answer |
| [rag_grades_rechecked.csv](rag_grades_rechecked.csv) | Every final grade, with a reason for those that are not plainly correct |
| [rag_scores.md](rag_scores.md) | Output of the `score` command |
| [career_examples.json](career_examples.json) | `/recommend` and `/plan` responses for eight student and career pairs (session IDs and repeated fields removed) |

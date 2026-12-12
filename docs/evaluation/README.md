# Evaluation

Evaluations of the running app: a three-way RAG comparison and a follow-up on multi-hop graph questions (below), and [career recommendation examples](career_examples.md).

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

## Multi-hop graph questions

The 40 questions above are mostly single lookups, which text search handles well. These 20 need two or three links in the graph ([graph_questions.json](../../tests/eval/graph_questions.json)), five of each kind:

| Kind | Example | Path in the graph |
|:--|:--|:--|
| Prerequisite chain | Which courses teach concepts that are prerequisites for PySpark? | concept ← prerequisite_for ← concept ← covers ← course |
| Subtype | Which courses teach specific types of machine learning? | concept ← is_subclass_of ← concept ← covers ← course |
| Skill gap | Which of my remaining courses cover skills a Data Engineer needs that I haven't covered yet? | career → O\*NET skill not yet covered → syllabus concept → remaining course |
| Career technology | Which of my remaining courses teach technologies that data scientists use? | career → O\*NET technology = syllabus concept → remaining course |

Same student, model and settings as above, run once on 2026-12-11, with a fourth baseline:

| Baseline | Correct | 95% CI | Partial | Wrong | Fabricated |
|:--|:--|:--|:--|:--|:--|
| No RAG | 0/20 | 0%-16% | 2 | 18 | 20 |
| Text-only RAG | 7/20 | 18%-57% | 3 | 10 | 0 |
| KG-grounded RAG (the app) | 6/20 | 15%-52% | 5 | 9 | 0 |
| KG traversal (new, not in the app) | **19/20** | 76%-99% | 0 | 1 | 0 |

| Correct by kind | No RAG | Text-only RAG | KG-grounded RAG | KG traversal |
|:--|:--|:--|:--|:--|
| Prerequisite chain | 0/5 | 2/5 | 1/5 | 5/5 |
| Subtype | 0/5 | 5/5 | 5/5 | 5/5 |
| Skill gap | 0/5 | 0/5 | 0/5 | 5/5 |
| Career technology | 0/5 | 0/5 | 0/5 | 4/5 |

**What this shows**
- **Following the graph's links answers what retrieval alone cannot.** KG traversal beats text-only on 12 questions and loses none (p < 0.001), and beats the app's `/explain` on 13 (p < 0.001).
- **The app does not use these links yet.** `/explain` never follows concept-to-concept edges and does not receive the skill gaps that `/plan` computes, so it scores like text-only.
- **The difference is in combining the student's record with the graph.** Skill-gap and technology questions need "which courses can still fill a requirement" and "which skills are already covered". Text-only and the app named real, relevant courses the student cannot take for a remaining requirement.
- **Subtype questions behave like lookups.** All three RAG baselines got 5/5; course descriptions already list the kinds of machine learning or regression. For identity and access management, text-only and the app found ITIS 4210 Introduction to Identity & Access Management, a better answer than the graph's.
- **Graph quality limits the answers.** The graph lists MUPF 1122 (Men's Chorus) as teaching time series analysis, and decision trees as a prerequisite of logistic regression. PySpark has no prerequisite edge at all, so the expected answer to P01 was to say so.

**How it was done**
- **KG traversal:** the model first picks one of the four graph queries and the concept the question is about (it chose correctly for all 20), then the query's paths become the evidence, with the same prompt, 10-item limit and citation filter as the other RAG baselines. Code: [graph_compare.py](../../tests/eval/graph_compare.py).
- **Answer keys first:** each question's expected courses were computed from the graph and saved before any answer was generated. "Remaining courses" and "already covered" use the app's own `/plan` rules.
- **Grading:** blind, as above. An answer was correct if it named at least two expected courses (one when the key has one or two) for the right reason, *or* named real courses that genuinely answer the question (checked against the 2026-27 catalog). The second rule kept text-only and the app from being marked wrong just for disagreeing with the graph.

**Limits**
- The answer keys and KG traversal use the same queries, so KG traversal's score mostly shows that the model reports the paths it is given. It shows what the links make possible, not that the links are right; that needs the triple annotation (task 1).
- 20 questions, written by us for the four link types the graph supports. Technology answers for all five careers are the same three courses.
- The citation filter cost KG traversal its one miss: it removed the sentence that named the courses (T04).

## Check it yourself

**Recompute the tables** from the saved answers and grades. Needs only Python:

```bash
python tests/eval/rag_grade.py score docs/evaluation/rag_results.json docs/evaluation/rag_grades_rechecked.csv
python tests/eval/rag_grade.py score docs/evaluation/graph_results.json docs/evaluation/graph_grades.csv tests/eval/graph_questions.json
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
.venv-eval/Scripts/python tests/eval/run_without_docker.py --work ../eval_work -- tests/eval/graph_compare.py run tests/eval/audits/ai_senior.json --out graph_raw.json
python tests/eval/rag_grade.py tidy graph_raw.json graph_results.json
```

`graph_compare.py key` rewrites the answer keys from the loaded database; run it the same way to check them.

The career examples should match exactly. RAG answers will vary slightly between runs.

| File | What it proves |
|:--|:--|
| [rag_results.json](rag_results.json) | All 40 questions, each with its three answers labeled by baseline, plus the git commit, input checksums and database release |
| [rag_results_evidence.json](rag_results_evidence.json) | The exact evidence the model was given for each RAG answer |
| [rag_grades_rechecked.csv](rag_grades_rechecked.csv) | Every final grade, with a reason for those that are not plainly correct |
| [rag_scores.md](rag_scores.md) | Output of the `score` command |
| [graph_results.json](graph_results.json), [graph_results_evidence.json](graph_results_evidence.json), [graph_grades.csv](graph_grades.csv), [graph_scores.md](graph_scores.md) | The same for the 20 multi-hop questions, with the query KG traversal chose for each |
| [career_examples.json](career_examples.json) | `/recommend` and `/plan` responses for eight student and career pairs (session IDs and repeated fields removed) |

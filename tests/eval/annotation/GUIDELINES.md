# Annotation guidelines: syllabus triples and concept-to-O\*NET links

These guidelines are for the two annotators who check a random sample of
ClassWizard's output. We measure two things:

- **Precision**: how often the system is right (share of items labeled `correct`).
- **Agreement** (Cohen's kappa): how consistently two people apply these rules.
  If we disagree a lot, the precision number cannot be trusted.

Kappa only means something if you **work alone**: do not discuss items, look at
the other person's sheet, or change your labels after seeing theirs. Questions
about the *rules* (not specific items) are fine; write them down and settle
them together before starting.

## What you get

One copy of each sheet, in your own shuffled order:

| Sheet | Items | What you judge |
|---|---|---|
| `annotator_X_triples.csv` | 200 | is this fact about the course true? |
| `annotator_X_links.csv` | 100 | does this syllabus concept match this O\*NET skill? |

Fill in three columns and **change nothing else** (no sorting, deleting or
editing other cells):

- `label` (required): `correct`, `incorrect` or `unsure` (spelled exactly so).
- `error_type` (only when `incorrect`): one value from the lists below.
- `notes` (optional): a few words on why, especially for `unsure` or a close call.

The system's own scores (confidence, similarity, whether a concept was
"inferred") are deliberately hidden so they do not sway you.

## Part 1: triples

A triple is one fact: **subject → relation → object**. The `statement` column
spells it out in plain English.

### Where to look

`syllabus_context` holds the parts of the course's syllabus written by the
instructor: title, catalog description, learning objectives, topics, unit
titles and the schedule. Two warnings:

- Unit titles marked **[AI-inferred unit]** were made up by the extraction AI,
  not written by the instructor. They are weak evidence: do not mark a triple
  `correct` *only* because an AI-inferred unit mentions it.
- Long context is cut at about 3,500 characters (`...[cut; see the full record]`).
  The full record is `prepped_hpc/<COURSE>/<COURSE>.json` inside
  `data/_datasets/uncc-courses/syllabi/syllabus-records.zip`.

The syllabus tells you whether a concept **is in the course**. Whether a
*relation* between two concepts is true (A is part of B, A comes before B) is
usually general subject knowledge. Use your own knowledge or a quick search for
that, read in the context of this course.

### Two checks for every triple

1. **Are both ends real course content?** Not course logistics (grading, office
   hours, attendance, dates, room numbers, people's names), and not so vague
   that it means nothing ("concepts", "topics", "skills"). If an end is junk,
   the triple is `incorrect` with `junk_concept`.
2. **Is the relation true?** Rules per relation below.

### `covers`: "COURSE covers X"

`correct` if the syllabus shows the course **teaches** X. X does not need to
appear word for word: a clear synonym, or a clear part of a listed topic,
counts.

`incorrect` (`not_taught`) if X is not taught: only mentioned in a policy or
prerequisite, from a different subject, or more specific than anything the
syllabus supports.

Example: *ACCT 2121 covers Journal Entries* is `correct`, because journal
entries are core financial-accounting content and the course is financial
accounting.

### `prerequisite_for`: "A is a prerequisite for B"

`correct` if a student needs to understand A **before** they can properly learn B.

- Test: *could a student reasonably learn B without A?* If yes, it is not a prerequisite.
- The arrow matters. If B is actually needed for A, the triple is `incorrect`
  with `wrong_direction`.
- If they are related but neither depends on the other, use `wrong_relation`.

Example: *Financial Accounting Principles is a prerequisite for Journal Entries*
is `correct`, because the principles explain why entries are made.

### `part_of`: "A is part of B"

`correct` if A is a component or sub-topic of B. Test: *is A one of the pieces B
is made of?* Example: "T-Accounts is part of Double-Entry Bookkeeping" is correct.

### `is_subclass_of`: "A is a kind of B"

`correct` if every A is a B. Test: *"A is a type of B" sounds right, and "B is
a type of A" does not.* Part-of is not kind-of: a wheel is part of a car but not
a kind of car. If it is really part-of, use `wrong_relation`.

### `used_for`: "A is used for B"

`correct` if A is a tool, method or technique that people apply **to do or
achieve** B. Example: "Regression Analysis is used for Forecasting" is correct.
Merely appearing together in the same course is not enough.

## Part 2: concept-to-O\*NET links

The system matched a syllabus concept to an O\*NET skill, knowledge area or
technology by comparing meanings with an AI model (or, for technologies, by
exact name). You judge whether the match is real.

### The question

> Would learning this concept **build or directly use** this O\*NET skill or
> knowledge area, **as O\*NET defines it** in `onet_description`?

Judge the **concept itself**. `example_courses` only shows where it appears, to
tell you what it means. The same link is used for every course with that concept.

- `correct`: the concept is the same thing as the O\*NET element, a clear part
  of it, or a direct application of it.
- `incorrect`:
  - `unrelated`: no real connection.
  - `too_weak`: they share a topic or a word, but learning the concept does not
    really build this element.
  - `wrong_sense`: a word matches but the meaning is different.
  - `other`: anything else; explain in `notes`.

Always read the description: O\*NET names are short, and the description is
what counts.

| Concept → O\*NET term | Label | Why |
|---|---|---|
| judiciary → Law and Government | correct | courts are a core part of that knowledge area |
| geographic patterns → Geography | correct | same subject |
| writing for academic publication → Writing | correct | direct application of the skill |
| job design → Design | incorrect, `wrong_sense` | O\*NET "Design" means technical design (blueprints, drawings, models) |
| job design → Technology Design | incorrect, `wrong_sense` | that is designing equipment and technology, not jobs |

### Technology links (`onet_kind` = technology)

These matched by exact name, so the question is whether the concept means
**the same product**. Use the example courses to decide.
For example, *R → R* is `correct` if the courses are statistics or data courses,
where R is the programming language. If a short or common word (Word, Access,
Excel, Go) clearly means something else in those courses, it is `incorrect`
with `wrong_sense`.

## When to use `unsure`

Only when you truly cannot decide, for example when the syllabus text is empty
or only AI-inferred, *and* general knowledge does not settle it. Add a note.
If you are about 70% sure, pick the label you lean to. Aim for under 10% `unsure`.
(Scoring leaves `unsure` out of precision and out of the headline kappa, and
sends it to adjudication, so overusing it hides real problems.)

## Process

1. **Calibrate.** Both read these guidelines and talk through the worked
   examples (not items from the sheets).
2. **Label (300 items).** Label `annotator_X_triples.csv` and
   `annotator_X_links.csv` alone, with no discussion until both are done.
   Expect 3–5 hours in total; links are quicker than triples.
3. **Return the files** under the same names into `returned/`. Save as CSV
   (in Excel: *CSV UTF-8*) or keep the .xlsx. Do not rename columns.
4. **Score:** `python -m ai.evaluation.annotation.score`. Kappa is computed on
   your independent labels, and every disagreement (or shared `unsure`) is
   listed in `results/adjudication_<task>.xlsx`.
5. **Adjudicate.** Go through that list together and fill in `final_label`
   (and `final_error_type`). Rerun the score: precision on the final labels
   goes to `results/report.md`.

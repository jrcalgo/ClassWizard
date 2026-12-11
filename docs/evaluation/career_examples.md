# Career recommendation examples

Five recommendations that hold up on both career relevance and feasibility, and one that does not. All come from the running app (`POST /recommend` and `POST /plan`, blended scoring, 15 credits per term, summer included). The responses are in [career_examples.json](career_examples.json).

These are the strongest of eight student and career pairs, chosen by hand, so they show what the app can do, not how often it does it. 

**Students**
- **A:** Artificial Intelligence BS senior, 116 of 120 credits. A real audit with name, ID and grades removed.
- **B:** Computer Science BS sophomore, 54 of 120 credits. The mock audit used in the `/explain` tests.

**Score** is 0-5: 70% hybrid rating (text similarity plus skill matches) and 30% ALS. It ranks courses and is not a probability. **Source check** means we opened the original syllabus and looked for the evidence the app used.

| # | Student → career | Course | Score | Feasible because |
|:--|:--|:--|:--|:--|
| 1 | A → Data Scientist | ITCS 3156 Introduction to Machine Learning | 4.97 | Required; both prerequisites in progress |
| 2 | A → Software Developer | ITSC 3155 Software Engineering | 4.77 | Required; prerequisite in progress |
| 3 | B → Software Developer | ITCS 3112 Object-Oriented Systems | 4.98 | Free elective; prerequisite complete |
| 4 | B → Information Security Analyst | ITIS 4261 Secured Cloud Computing | 4.82 | Free elective; prerequisite in progress |
| 5 | B → Video Game Designer | ITCS 4230, then ITCS 4231 (Game Design) | 4.28, 5.00 | Together fill a two-course requirement, in the right order |

## 1. Data Scientist: ITCS 3156 Introduction to Machine Learning

- **Relevance:** covers the machine learning pipeline, from data collection to evaluation. Python matches O*NET's technology list for Data Scientists.
- **Feasibility:** the only course that fills the "Introduction to Machine Learning" requirement. It needs a C in ITSC 2214 and MATH 2112, both in progress, so Spring 2027 is possible.
- **Source check:** partly confirmed. Python is listed as a course skill. The TensorFlow, scikit-learn and GitHub matches come only from an optional textbook's citation.
- **Caveat:** the app schedules it for Fall 2027, after two math courses the student does not need

## 2. Software Developer: ITSC 3155 Software Engineering

- **Relevance:** "Software Engineering" matches O*NET's Programming skill (similarity 0.66).
- **Feasibility:** the only course that fills the "Software Engineering" requirement. It needs a C in ITSC 2214, in progress. Scheduled for Spring 2027.
- **Source check:** confirmed, from different evidence. The syllabus lists version control, testing, project management, REST services and relational databases, but not the object-oriented programming or design patterns the app matched.

## 3. Software Developer: ITCS 3112 Design and Implementation of Object-Oriented Systems

- **Relevance:** C# matches O*NET's technology list. Helps close two skill gaps, Systems Analysis and Systems Evaluation.
- **Feasibility:** counts as a free elective. Its only prerequisite, ITSC 2214, is complete. Scheduled for Spring 2028.
- **Source check:** confirmed. The syllabus lists C#, object-oriented design, and use case, class and activity diagrams.

## 4. Information Security Analyst: ITIS 4261 Introduction to Secured Cloud Computing

- **Relevance:** hands-on cloud security, credited with two skill gaps, Monitoring and Operations Monitoring.
- **Feasibility:** counts as a free elective. It needs ITSC 3146 (in progress) or ITIS 3261. Scheduled for Summer 2028.
- **Source check:** confirmed, and stronger than the app's reason. The syllabus covers identity management, encryption, DDoS prevention, intrusion detection and incident response; the app matched only "monitoring" and "computing".

## 5. Video Game Designer: ITCS 4230, then ITCS 4231

- **Relevance:** game design, then a project course in graphics, physics and game programming.
- **Feasibility:** together they fill "2 Classes in ITCS 4150 or 4152 or 4230 or 4231". ITCS 4230 needs ITSC 2214 (complete) and is placed in Summer 2027, before ITCS 4231 in Spring 2028, which needs it.
- **Source check:** confirmed for ITCS 4230 (game design, scripting and programming). ITCS 4231 has no syllabus, so its score rests on catalog text.

## Counterexample: Robotics Engineer

For the same two-course requirement, student B choosing **Robotics Engineer** also gets the two game design courses. **ITCS 4150 Mobile Robotics is left out**, though its prerequisites (ITSC 2214 and MATH 2164) are complete.

| Course | Text similarity to career | Syllabus | Hybrid | Score shown |
|:--|:--|:--|:--|:--|
| ITCS 4231 Advanced Game Design (picked) | 0.22 | None | **4.72** | 4.70 |
| ITCS 4150 Mobile Robotics (not picked) | **0.39** | 2 skill matches | 4.71 | **4.78** |

The planner breaks ties on the hybrid rating, where having no syllabus helped the game course. The score shown to students points the other way.


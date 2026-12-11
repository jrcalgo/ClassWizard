| Baseline | Correct | 95% CI | Partial | Wrong | Fabricated |
|:--|:--|:--|:--|:--|:--|
| No RAG | 11/40 | 16%-43% | 2 | 27 | 27 |
| Text-only RAG | 27/40 | 52%-80% | 2 | 11 | 2 |
| KG-grounded RAG | 30/40 | 60%-86% | 5 | 5 | 1 |

| Correct by question type | No RAG | Text-only RAG | KG-grounded RAG |
|:--|:--|:--|:--|
| course_fact | 1/10 | 8/10 | 7/10 |
| prerequisite | 0/5 | 3/5 | 4/5 |
| requirement | 0/5 | 0/5 | 4/5 |
| career_skill | 3/10 | 6/10 | 6/10 |
| unanswerable | 7/10 | 10/10 | 9/10 |
| (needs the student's audit) | 0/8 | 0/8 | 4/8 |
| (everything else) | 11/32 | 27/32 | 26/32 |

KG-grounded RAG vs No RAG: 21 questions only the first got right, 2 only the second; exact McNemar p = 6.6e-05
KG-grounded RAG vs Text-only RAG: 5 questions only the first got right, 2 only the second; exact McNemar p = 0.453
Text-only RAG vs No RAG: 17 questions only the first got right, 1 only the second; exact McNemar p = 0.000145

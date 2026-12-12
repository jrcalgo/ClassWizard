| Baseline | Correct | 95% CI | Partial | Wrong | Fabricated |
|:--|:--|:--|:--|:--|:--|
| No RAG | 0/20 | 0%-16% | 2 | 18 | 20 |
| Text-only RAG | 7/20 | 18%-57% | 3 | 10 | 0 |
| KG-grounded RAG | 6/20 | 15%-52% | 5 | 9 | 0 |
| KG traversal (new) | 19/20 | 76%-99% | 0 | 1 | 0 |

| Correct by question type | No RAG | Text-only RAG | KG-grounded RAG | KG traversal (new) |
|:--|:--|:--|:--|:--|
| prerequisite_chain | 0/5 | 2/5 | 1/5 | 5/5 |
| subtype | 0/5 | 5/5 | 5/5 | 5/5 |
| skill_gap | 0/5 | 0/5 | 0/5 | 5/5 |
| career_technology | 0/5 | 0/5 | 0/5 | 4/5 |

KG-grounded RAG vs No RAG: 6 questions only the first got right, 0 only the second; exact McNemar p = 0.0312
KG-grounded RAG vs Text-only RAG: 0 questions only the first got right, 1 only the second; exact McNemar p = 1
Text-only RAG vs No RAG: 7 questions only the first got right, 0 only the second; exact McNemar p = 0.0156
KG traversal (new) vs No RAG: 19 questions only the first got right, 0 only the second; exact McNemar p = 3.81e-06
KG traversal (new) vs Text-only RAG: 12 questions only the first got right, 0 only the second; exact McNemar p = 0.000488
KG traversal (new) vs KG-grounded RAG: 13 questions only the first got right, 0 only the second; exact McNemar p = 0.000244

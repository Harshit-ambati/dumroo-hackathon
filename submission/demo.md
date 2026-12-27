# Two-minute live demo

Start with the official data loaded. The test replay builds its own temporary data and can run from the same dashboard.

The [56-second captioned recording](demo.mp4) shows the same study result, ingestion totals, and guardrail outcomes using the verified run.

| Time | Show | Say |
| --- | --- | --- |
| 0:00 | Research question with the **Organizer dataset** label and a result of **66** | “Sixty-six distinct patients meet the study. Diagnosis can happen at any time. Age is calculated at the earliest metformin start, and HbA1c must exceed 5.7 percent on a later calendar day.” |
| 0:25 | Data quality | “Here are the four source files and the disposition of every row. The public report gives rule totals. The local rejection ledger records each discarded row by file, ordinal and reason.” |
| 0:45 | Cohort builder. Enter SNOMED `44054006` and run. The official data returns **382**. | “A researcher can count a new cohort with clinical codes and numeric lab criteria. Multiple filters are combined and patients are counted once.” |
| 1:05 | Privacy controls → **Run evaluations** | “We replay the wrong HbA1c unit, impossible date and unknown patient against an isolated fixture. The checks also cover a repeated lab, suppressed counts, a release at 10 and the stability of the research result.” |
| 1:35 | **Run suppression check** | “A small-cohort query returns the same suppression response for zero through nine. Overlap between multiple released counts is a separate problem. The design page describes the controls we would use in a shared deployment.” |
| 1:55 | Return to **Research question** | “We checked the result in SQL, in Python, and directly from the source CSVs.” |

For a terminal replay, run `python -m clinical eval` and `python -m clinical verify --data path/to/coherent-clinical-data-csv --metformin-code 860975`. Display the verification output only. Keep the four CSVs and the private SQLite store off screen.

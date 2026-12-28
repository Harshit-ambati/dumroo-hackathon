# AI use log

## Preparation phase

- **Used AI for** reading the official brief, checking repository and instruction files, writing an ad hoc aggregate profiler, and drafting the data profile and Git ignore rules.
- **Verified on the supplied archive** that all four source row totals match the brief, all populated date fields profiled were parseable, metformin appeared under one product code with no code-description disagreement, and the HbA1c rows used finite numeric values in `%`.
- **Corrected** a misspelled variable in the first profiler run. The medication and observation pass failed before returning results, so it was rerun with the correct variable name. Observed source-specific and numeric observation codes rule out a blanket LOINC-only ingestion assumption.
- **Scope** was limited to preparation. Profiling used the supplied archive directly. No fixture run, cohort query, pipeline, or API was created in this phase.

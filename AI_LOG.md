# AI use log

## Preparation phase

- **Used AI for** reading the official brief, checking repository and instruction files, writing an ad hoc aggregate profiler, and drafting the data profile and Git ignore rules.
- **Verified on the supplied archive** that all four source row totals match the brief, all populated date fields profiled were parseable, metformin appeared under one product code with no code-description disagreement, and the HbA1c rows used finite numeric values in `%`.
- **Corrected** a misspelled variable in the first profiler run. The medication and observation pass failed before returning results, so it was rerun with the correct variable name. Observed source-specific and numeric observation codes rule out a blanket LOINC-only ingestion assumption.
- **Scope** was limited to preparation. Profiling used the supplied archive directly. No fixture run, cohort query, pipeline, or API was created in this phase.

## Ingestion phase

- **Used AI for** writing the Python CLI, normalization rules, DuckDB loading and publication, fixtures, verification checks, and ingestion documentation.
- **Derived the mappings** from the supplied medication descriptions and observed laboratory units. Retained unmatched drug codes with a null generic name. Used exact unit arithmetic for `g/dL` to `g/L` and avoided converting the competing eGFR or enzyme units.
- **Corrected** the original atomic key creation, which tried to hard-link the key on Windows and failed under the workspace sandbox. Windows now uses an atomic rename that cannot overwrite an existing key.
- **Verified on a synthetic fixture** that record counts reconcile, exact duplicates are removed without merging separate same-day events, the same key gives reproducible tables, and malformed input leaves a good database byte-for-byte intact. Checked the fixture database and CLI output for raw identifier and free-text sentinel values.
- **Verified on the official archive** using `python -m clinical_ingest --input .local/source/coherent-clinical-data-csv --output .local/official.duckdb` twice. The 1,891,032 input rows reconciled to 1,875,113 accepted and 15,919 removed. The removed rows were observations with duplicate records or unsupported units. Both runs matched across all eight published tables using multiset comparisons. Checked relational integrity, approved columns, key formats, and byte scans for source UUIDs and sampled direct identifiers. The official data and databases stayed local.

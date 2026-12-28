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

## Cohort query phase

- **Used AI for** implementing the read-only CLI, writing two SQL formulations, building hand-calculated date and threshold fixtures, and documenting the release behavior.
- **Chose birthday-based age arithmetic** for the primary query and a birth-date cutoff for the reference query. The leap-day fixture checks that age reaches 18 on March 1 in a non-leap birthday year. The reference verifies the official RxNorm product independently of the primary query's normalized drug name.
- **Fixture verification passed.** Both SQL formulations matched the hand tally of 10. Adding the excluded cases did not alter that result. Release suppression and an injected SQL disagreement were also tested. The injected disagreement exited without reporting either count.
- **Official dataset verification passed.** `python -m clinical_ingest.cohort --db .local/official.duckdb` returned 66 after both SQL formulations agreed. No patient-level output was produced. The full test suite passed.

## Aggregate API phase

- **Used AI for** the FastAPI endpoints, request schema, parameterized aggregate filters, privacy tests, curl instructions, and written analysis of overlapping queries.
- **Changed the shared release response** so the terminal query and both API paths return the same body for every suppressed cohort. Invalid requests return a fixed message because the framework's default validation response can include submitted input. Disabled default trailing-slash redirects to keep query strings out of `Location` headers. The localhost runner disables access logging.
- **Verified on fixtures** that counts of 0 and 9 have identical status, body, and headers, a count of 10 is released, and invalid filters, a verification failure, and requests containing an identifier sentinel do not echo counts or identifiers.
- **Verified with curl on the official database** that the verified study returned 66 and the diagnosis-only SNOMED `44054006` query returned 382. An invalid identifier query returned HTTP 422 without echoing the sentinel. The captured server output and error logs were empty.

## Bad-input demo phase

- **Used AI for** implementing the one-command demo, building schema-matched synthetic cases, extending rejection reason assertions, and writing the judge instructions.
- **Reused the production CLIs** for ingestion and cohort verification. The demo builds a clean control and separate variants with an impossible date, incompatible HbA1c unit, or unknown patient. Each case reads the recorded ledger and verifies that the valid cohort still matches the control.
- **Checked privacy** by scanning cleaned database bytes, logical table values, and captured terminal streams for source patient and encounter markers, names, addresses, and free text. API tests also checked successful, suppressed, and invalid responses with a demo fixture, including response headers.
- **Verified reproducibility** with two runs of `python -m clinical_ingest.demo`. They produced identical output. Each bad input produced exactly one recorded rejection and the remaining cohort count stayed at 10. All 11 tests passed, including date boundaries, duplicates, required and optional values, earliest metformin selection, distinct-patient counting, and suppression.

## Judge audit report phase

- **Checked prerequisites** before adding the report. The existing 11 tests passed across ingestion, cohort verification, aggregate API, and all three bad-input cases. The official terminal query returned 66 and live curl requests returned 66 for the study and 382 for the diagnosis-only cohort.
- **Used AI for** implementing the read-only audit, documenting the judge command, and adding tests for reconciliation, privacy, and agreement with the API. The report reuses recorded ingestion totals, groups the rejection ledger, and calls the same verified cohort function as the API.
- **Shared study criteria** between the report and both SQL formulations by binding the clinical codes, age, unit, and exact decimal threshold. The report checks its rejection vocabulary and returns a static error for unexpected ledger values instead of echoing them.
- **Verified output agreement** by comparing `python -m clinical_ingest.audit --db .local/official.duckdb` with the JSON summary from a fresh official ingestion and the response from a live `GET /v1/study` curl request. All four file totals and the full official response matched. The ledger reported 1,249 duplicate observations and 14,670 unsupported-unit observations. All 13 tests passed, including identical suppressed audit and API responses and a rejection-ledger test that checks for identifier leakage.

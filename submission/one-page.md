# Cohort Lab

**Dumroo Hackathon 2026 · Mini Clinical Data Platform**

**66 patients** on the organizer's synthetic dataset. The SQL query, an independent Python calculation, and a direct calculation from the four source CSVs agree. The count requires an adult at their first metformin start, SNOMED `44054006` at any time, and LOINC `4548-4` strictly above `5.7%` on a later written calendar day. Repeated results count once per patient.

## Data design

A Python CLI builds a SQLite store from a configurable folder. The ingest reconciles each file's source rows to accepted and removed rows. A private ledger records the source file, CSV data-row ordinal and reason for every removal. The dashboard exposes file and rule totals. Dates are validated in ISO format without moving timestamps across calendar days. Blank optional dates remain missing, and normalized duplicates are logged. Drug descriptions are reduced to ingredient labels where possible, with RxNorm retained for precise filtering. For numeric labs, explicit unit rules take priority. Other tests use the predominant nonblank unit. Ambiguous units are recorded as rejections. The observed `mL/min` and `mL/min/{1.73_m2}` values remain distinct because the supplied rows do not support a reliable conversion.

## Privacy and evaluation

A local keyed pseudonym links patient records. The stored schema omits names, addresses, source IDs and raw observation text. Bound query parameters and an allowlist limit the API to clinical filters. Results below 10 all return the same suppression message. The fixture replay checks wrong unit, impossible date, unknown patient, duplicate result, suppression, the release boundary, and study-result stability. The replay came from wanting judges to see the controls work without modifying the study data.

Overlapping queries can still reveal membership. A shared deployment would require authenticated query history across users, cached results for equivalent filters, review of overlapping and complementary releases, and a release budget. The prototype is local. It omits date shifting so age-at-first-use remains straightforward to verify. Generic ingredient derivation is based on supplied descriptions and is not a substitute for a curated drug vocabulary.

## AI log

Codex helped plan the architecture, implement the pipeline and UI, and draft tests. Its first pass marked valid Synthea measures and numeric-coded observations as invalid and missed drug descriptions starting with package volume. Profiling the supplied CSVs exposed both errors. We expanded the supported observation formats, corrected parsing and added regression tests. We also checked the study directly against the CSVs to catch a normalization error that two queries over the same store could share.

Data credit goes to MITRE's Coherent Data Set, CC BY 4.0. The submission package contains code, documentation and generated test fixtures only.

# Dumroo Mini Clinical Data Platform

The submission deadline is **Monday, December 28, 2026 at 7:00 p.m. IST**. Aim to submit by **6:00 p.m. IST**. The workspace was empty at planning time, and access to the official ZIP has yet to be confirmed.

## Schedule

| IST | Work | Exit condition |
| --- | --- | --- |
| Sun 9:30–10:15 p.m. | Download the linked ZIP, confirm the submission workflow, inspect CSV headers and profile dates, units, blank values, duplicates, and metformin descriptions. | The four files are available locally, their row counts are checked against the brief, and the initial normalization rules come from the data. |
| Sun 10:15 p.m.–Mon 12:45 a.m. | Build a Python CLI and DuckDB store. Ingest all four files, normalize values, pseudonymize patients, and produce the rejection ledger and rule totals. | One command accepts a data folder. All input rows reconcile to accepted or rejected rows in each file. |
| Mon 12:45–1:15 a.m. | Run the pipeline on the full dataset and execute the challenge query. | Record the first computed result, runtime, and unresolved data issues. |
| Mon 8:30–11:00 a.m. | Independently verify the official result and finish the aggregate API. | Both query implementations agree on the official data, and the API supports diagnosis, lab, and drug filters with count suppression. |
| Mon 11:00 a.m.–1:00 p.m. | Run bad-input tests, check query boundaries and outputs, and fix defects. | Demonstrate four bad inputs, validate behavior at 9 and 10 patients, and verify that exported files contain no source identifiers. |
| Mon 1:00–2:00 p.m. | Draft the setup instructions and one-page write-up. Run the project from a fresh checkout. | A fresh run works with a configurable folder. The write-up covers design, limits, omissions, repeated queries, and actual AI use. |
| Mon 2:00–2:45 p.m. | Add a reproducibility check if all core acceptance checks pass. | A rerun can confirm matching input and aggregate validation results without publishing patient rows. Skip this if core work runs late. |
| Mon 2:45–5:30 p.m. | Record a short demo, review the package, and rehearse a finalist-style query change. | The demo shows the official answer and failures. Code, setup instructions, video, and the one-page write-up are ready. |
| Mon 5:30–7:00 p.m. | Upload by 6:00 p.m. and confirm the portal accepts and displays the submission. | Open the submitted links and confirm playback and artifact access. Keep the last hour for upload or access fixes. |

## Core implementation

- **Ingestion and normalization.** Load the four CSVs into one DuckDB store. Pin input column types so inference cannot alter IDs or codes. Validate each event's patient and handle required blanks, optional blanks, and duplicates explicitly. Compare calendar dates as written in the files and validate dates before use. Profile RxNorm codes and descriptions, map generic names with documented coverage, and handle lab units per LOINC code. Only apply conversions whose rules can be verified. Use one terminal reject reason per discarded row to reconcile totals, and track other normalization rule hits separately.
- **Audit and privacy.** Record each rejected or removed row internally by file, source row number, and reason. Keep raw payloads and source identifiers out of the durable store, logs, and exports. Use a stable keyed patient pseudonym across all four tables and keep its key local. Public responses expose aggregate data through fixed, parameterized filters. Apply suppression to every patient count below 10, including zero, with the same response for each. Document how overlapping queries could expose membership and how a production service would track and restrict repeated queries.
- **Challenge query.** Select the earliest valid metformin `START` calendar date per patient. Calculate whether the patient had reached their 18th birthday on that date. Require SNOMED `44054006` on any date and at least one valid LOINC `4548-4` result in `%` with a numeric value strictly above `5.7` on a strictly later calendar day. Count each qualifying patient once. Compare the result with a second query formulation, and use small test data with known answers to catch mistakes shared by both queries.
- **Adversarial demo.** Inject an HbA1c in an incompatible unit, an impossible date, and an event referencing an unknown patient. Show how each affected row is accounted for. Use a supported filter yielding a one-person cohort to show suppression. Also test a same-day higher lab result, a result exactly equal to `5.7`, a patient starting metformin on their 18th birthday, repeated events, and a diagnosis recorded after treatment began.

## Submission priorities

Correctness and privacy are worth **50 points combined**, code quality is worth **20**, original thinking is worth **15**, and the demo and explanation are worth **15**. Show originality through independently checked cohort logic and auditable ingest decisions. The bonuses add no points. Leave date shifting out of the initial build and revisit it only if the submission is ready early and the original and shifted answers can be verified to agree.

Submit working code with one-command setup and usage instructions, a short demo showing the computed answer and bad-input tests, and one page covering design, limits, omissions and rationale, and the AI log. Keep an AI log during implementation with concrete notes on suggestions accepted, mistakes found, and changes or suggestions rejected. Use only the organizer's synthetic dataset and derived fixtures. Exclude the ZIP, CSVs, generated database, and keys from the submitted package.

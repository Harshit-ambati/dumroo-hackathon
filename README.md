# Mini Clinical Data Platform

## Run ingestion

Use Python 3.11 or newer. From the repository root, install the pinned DuckDB dependency and run the CLI against the folder containing the four organizer CSVs.

```sh
python -m pip install -r requirements.txt
python -m clinical_ingest --input path/to/coherent-clinical-data-csv --output .local/clinical.duckdb
```

The CLI reports input, accepted and removed **source rows**, by file. These are ingestion totals. Keep the database and its local 32-byte `.clinical-ingest.key` private. The key defaults to the output database's directory. Pass `--key-file` to reuse one key across output directories. A different key produces different pseudonyms.

The four headers are validated before building. The candidate database is created beside the target in a temporary directory. Its four file counts must reconcile before atomic replacement. A failed run leaves an existing database intact. Rebuilding the same source with the same key reproduces the logical tables. An active DuckDB writer or leftover WAL must be resolved before replacing its database.

## Acceptance rules

| File | Required columns and nonblank values | Optional and retained fields |
| --- | --- | --- |
| `patients.csv` | `Id`, `BIRTHDATE` | `DEATHDATE` is optional. The row retains a patient pseudonym and clinical dates. |
| `conditions.csv` | `PATIENT`, `START`, numeric `CODE` | `STOP` and `ENCOUNTER` are optional. Retains diagnosis code, dates, and pseudonymous keys. |
| `medications.csv` | `PATIENT`, `START`, numeric `CODE` | `STOP`, `ENCOUNTER`, and `DESCRIPTION` are optional columns. The metformin code requires a matching description. Retains RxNorm code, reviewed generic name, dates, and pseudonymous keys. |
| `observations.csv` | `PATIENT`, `DATE`, `CODE`, `TYPE`, `VALUE`, and a `UNITS` column | Units can be blank for numeric observations only when the code is unitless. `ENCOUNTER` is optional. Retains numeric values, type, dates, reviewed code and unit formats, and pseudonymous keys. Text events are retained without their free-text values. |

Required dates are parsed as ISO dates or timestamps. Published dates preserve the calendar day written in the CSV. No timezone conversion is performed. Missing or invalid required fields and events for an unknown patient go to the rejection ledger. Blank, illogical, or malformed optional stop or death dates become `NULL` and are tallied. In particular, a bad optional stop cannot move the metformin start. A well-formed CSV record with the wrong number of fields is rejected. A malformed CSV stream aborts the build because later record boundaries cannot be trusted.

For event tables, a duplicate has identical decoded CSV field values across the entire record, including the original timestamp, encounter, and other source fields. Ingestion keeps the first such record by CSV ordinal. Events on the same day with different times, or with any other differing field, remain distinct even if their published projections are identical. For patients, the first valid row per source ID anchors the join. Subsequent exact copies are duplicates and other rows for that ID are reported as conflicts. Record fingerprints are intermediate values and are absent from the published schema.

### Medications and labs

- **Drug names** come from a reviewed code-to-ingredient table derived from the supplied product labels. Code `860975` maps to `metformin` and requires the profiled product description after case and whitespace normalization. Other apparent metformin products and conflicts require review. Unmapped or brand-only products retain their RxNorm code with a null generic name and a rule tally.
- **HbA1c `4548-4`** requires a numeric value in `%`. The labels `percent`, `percentage` and `pct` denote the same unit and require no arithmetic.
- **Concentration `10834-0`** uses `g/L`. The observed `g/dL` values are multiplied exactly by 10 because a deciliter is one tenth of a liter.
- **Other mixed units** use the reviewed source unit for `33914-3` (`mL/min/{1.73_m2}`) and for `1742-6`, `1920-8`, and `6768-6` (`U/L`). The other observed units for those codes are rejected. The supplied data does not establish a conversion.
- **Other numeric codes** use their sole observed nonblank allowlisted unit. If every unit is blank, the code is treated as unitless. If competing units remain and there is no reviewed rule, all numeric rows for that code are rejected as ambiguous. Lab thresholds can use exact `DECIMAL(38,20)` values. Values outside its exact range are rejected with a reason.

### Privacy and audit tables

Patient and encounter keys use separate domains of keyed HMAC tokens. The published store holds the four normalized tables, `lab_units`, `file_totals`, `normalization_totals`, and `rejected_rows`. It excludes source IDs, names, addresses, contact and payer fields, free text, source descriptions, and raw staging data. It remains a private local store because it contains pseudonymous clinical records and exact calendar dates.

`rejected_rows` contains only a fixed source filename, 1-based CSV data-record ordinal excluding the header, and reason code. A multiline quoted record counts as one record. `file_totals` reconciles every row. `normalization_totals` counts applied rules among candidates that passed row-level parsing, including candidates later removed for duplicates or unit conflicts. Those counters can overlap.

```sh
python -m unittest discover -s tests -v
```

See [the official data profile](DATA_PROFILE.md) and [the AI log](AI_LOG.md).

## Run the official cohort query

Pass the cleaned database built from the organizer CSVs.

```sh
python -m clinical_ingest.cohort --db .local/official.duckdb
```

The command opens DuckDB read-only. The study SQL groups metformin prescriptions by patient before filtering on age and labs. Its independent SQL check starts with HbA1c observations, uses an anti-join to rule out earlier prescriptions, and intersects the result with patients having diagnosis `44054006` on any date. The check uses the observed RxNorm code `860975`. Both use exact comparison to `5.7` and require a strictly later stored calendar day. A February 29 birth reaches the age threshold on March 1 when the birthday year is not a leap year.

If the counts agree, the CLI releases only counts of at least 10. Smaller cohorts return a suppression status and a null count. A disagreement exits with an error without publishing either result. The fixture tests exercise the study boundaries, release boundary, and disagreement behavior independently of the organizer data.

# Official data profile

The workspace started with an empty Git tree. No accessible `AGENTS.md`, `AGENTS.override.md`, or repository instruction files were found. The official Problem 3 brief and the supplied MITRE Coherent Data Set archive were read locally. The four CSVs are under `coherent-clinical-data-csv/` inside the archive. Profiling streamed them directly from the ZIP and printed only schema information and aggregate summaries. All four row totals match the brief.

| File | Rows | Fields inspected | Date formats observed |
| --- | ---: | --- | --- |
| `patients.csv` | 3,539 | `Id`, `BIRTHDATE`, `DEATHDATE`, and direct identifying fields | `BIRTHDATE` is ISO `YYYY-MM-DD`. `DEATHDATE` uses the same format when populated. 2,000 are blank. |
| `conditions.csv` | 35,874 | `PATIENT`, `ENCOUNTER`, `START`, `STOP`, `CODE`, `DESCRIPTION` | `START` and populated `STOP` are ISO dates. 22,007 stops are blank. |
| `medications.csv` | 371,210 | `PATIENT`, `ENCOUNTER`, `START`, `STOP`, `CODE`, `DESCRIPTION`, plus payer, billing and reason fields | `START` and populated `STOP` are ISO timestamps ending in `Z`. 11,819 stops are blank and 70 rows have a stop day before their start day. |
| `observations.csv` | 1,480,409 | `PATIENT`, `ENCOUNTER`, `DATE`, `CODE`, `DESCRIPTION`, `VALUE`, `UNITS`, `TYPE` | `DATE` is an ISO timestamp ending in `Z`. |

All populated fields listed in the date column parsed successfully. `PATIENT` in each event file joins to `Id` in the patient file. The cohort uses the written `YYYY-MM-DD` portion of timestamps without timezone conversion.

## Metformin rule

Use exact RxNorm code **`860975`** on the official archive. A case-insensitive whole-word search for `metformin` found **28,065 prescription rows** (an event-row total). Every hit had code `860975` and the same description, `24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet`. Every row with that code matched the description search. The source supports mapping this product to generic `metformin`.

The source establishes the rule for this archive only. A new folder could contain another strength, brand-only description, combination product, or a conflicting code and description. Profile those cases and review the product mapping before treating new codes as qualifying. The cohort anchor is the earliest written `START` day among qualifying rows. `STOP` plays no role in the cohort definition. How ingestion handles illogical optional stop dates remains a design decision.

## Observations

- `4548-4` has **31,234 observation rows**. All have `TYPE=numeric`, `UNITS=%`, and finite decimal values.
- The full observations file contains **1,372,101 numeric** and **108,308 text** rows. Frequent codes include `72514-3`, `8462-4`, and `8480-6`. `QALY`, `DALY`, `QOLS`, and numeric code `29303009` also occur, so a LOINC-format check alone would discard valid source code formats.
- Units include `mg/dL`, `mmol/L`, `mm[Hg]`, `{score}`, `%`, and blank. Code `33914-3` appears with both `mL/min/{1.73_m2}` and `mL/min`. The profile establishes their presence. It does not establish a conversion between them.

## Cohort definition for the query phase

For the official question, count distinct patients with SNOMED `44054006` on any diagnosis date, an age of at least 18 at their earliest qualifying metformin `START`, and at least one `4548-4` result in `%` strictly above `5.7` on a strictly later calendar day. See the [ingestion rules](README.md#acceptance-rules) for duplicates, optional dates, and lab units and the [cohort command](README.md#run-the-official-cohort-query) for query verification. Other metformin products still require review before being added to the mapping.

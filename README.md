# Cohort Lab

Cohort Lab turns the four Dumroo synthetic clinical CSVs into a local research store and an aggregate-only query interface. On the organizer's dataset, **66 distinct patients** meet the metformin and HbA1c study criteria. The app calculates the result at runtime.

## Run it

Use **Python 3.11 or newer**. The app uses the Python standard library and needs no package install. On Windows, use `py -3` if `python` does not resolve to the installed interpreter.

```sh
git clone https://github.com/Harshit-ambati/dumroo-hackathon.git
cd dumroo-hackathon
python -m clinical ingest --data path/to/coherent-clinical-data-csv
python -m clinical serve
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Get the organizer's ZIP from the hackathon brief and extract it first. Point `--data` to the directory containing `patients.csv`, `conditions.csv`, `medications.csv`, and `observations.csv`. SQLite and the generated pseudonym key stay in `.local/`. Keep the same key to get stable joins across rebuilds. Pass `--db` before the subcommand to use a different store.

Run the evaluation demo without the organizer archive. It generates its own fixtures in a temporary folder.

```sh
python -m clinical eval
python -m unittest discover -s tests -v
```

To try the UI with a labeled 20-patient sample, use a fresh `--data` directory for fixture generation.

```sh
python -m clinical --db .local/sample.sqlite sample
python -m clinical --db .local/sample.sqlite serve --port 8766
```

## Research and evaluation

- **Research question** runs the challenge cohort. It counts SNOMED `44054006` at any time, the earliest valid metformin start, age 18 on that date, and at least one LOINC `4548-4` result strictly above 5.7% on a later written calendar day.
- **Cohort builder** counts patients matching all selected clinical filters. Diagnosis, medication, and numeric lab filters may be used alone or together. The builder does not apply the study's treatment timing rules.
- **Data quality** shows input, accepted, and removed rows by file, plus rule counts. Each rejected row has one internal ledger entry with a file, CSV data-row ordinal, and a reason. Normalization counters can overlap.
- **Privacy controls** can replay seven isolated checks: wrong lab unit, impossible date, unknown patient, duplicate lab, small-cohort suppression, a release at 10, and study stability after injecting failures. The evaluation does not touch the organizer store.

Verify the entire result independently. `860975` is the metformin product observed in the organizer files. Profile any alternative input folder before passing its metformin code or codes to this cross-check.

```sh
python -m clinical verify --data path/to/coherent-clinical-data-csv --metformin-code 860975
python -m clinical quality
```

The SQL, a separate Python calculation over the store, and a raw-CSV calculation must agree. Run `verify` without source options to compare the two store calculations and reconcile row dispositions.

## API

| Endpoint | Result |
| --- | --- |
| `GET /api/status` | Organizer or sample dataset label |
| `GET /api/study` | Research cohort count or a suppression response |
| `POST /api/cohorts` | Distinct patient count using allowed clinical filters |
| `GET /api/quality` | Aggregate file and rule totals |
| `GET /api/evaluations` | Outcomes of the isolated fixture evaluation |

Example JSON request for `POST /api/cohorts`:

```json
{"diagnosis_code":"44054006","lab_code":"4548-4","operator":"gt","threshold":"5.7"}
```

A cohort below 10 returns `{"status":"suppressed","count":null,"minimum":10}`. Numeric lab queries use `gt`, `gte`, `lt`, `lte`, or `eq` and the canonical unit of the selected LOINC code. RxNorm filters use the optional `drug_code` field.

## Hand-in materials

- [One-page design, limits, and AI log](submission/one-page.pdf)
- [56-second captioned demo](submission/demo.mp4)
- [Live demo walkthrough](submission/demo.md)

Dataset credit goes to MITRE's [Coherent Data Set](https://registry.opendata.aws/synthea-coherent-data/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Keep the original CSVs, raw ZIP, generated SQLite store and keys local.

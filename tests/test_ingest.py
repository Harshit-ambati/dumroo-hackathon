import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

import duckdb

from clinical_ingest.pipeline import ingest


PATIENT = "fixture-private-source-patient"
ADDRESS = "fixture-private-street-address"
VISIT = "fixture-private-encounter"
TEXT_VALUE = "fixture-private-observation-text"
PRODUCT = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"


def fixture(folder):
    folder.mkdir()
    tables = {
        "patients": [("Id", "BIRTHDATE", "DEATHDATE", "ADDRESS"), (PATIENT, "2000-01-01", "", ADDRESS),
                     ("bad-birth", "2000-02-31", "", "")],
        "conditions": [("PATIENT", "ENCOUNTER", "START", "STOP", "CODE"),
                       (PATIENT, VISIT, "2024-02-05", "", "44054006"),
                       ("unknown-person", "", "2024-02-05", "", "44054006"),
                       (PATIENT, "", "", "", "44054006")],
        "medications": [("PATIENT", "ENCOUNTER", "START", "STOP", "CODE", "DESCRIPTION"),
                        (PATIENT, VISIT, "2024-01-01T23:00:00-08:00", "2023-12-30", "860975", PRODUCT)],
        "observations": [("PATIENT", "ENCOUNTER", "DATE", "CODE", "VALUE", "UNITS", "TYPE"),
                         (PATIENT, VISIT, "2024-01-02T00:30:00+09:00", "4548-4", "5.70000000000000000001", "%", "numeric"),
                         (PATIENT, VISIT, "2024-01-02T00:30:00+09:00", "4548-4", "5.70000000000000000001", "%", "numeric"),
                         (PATIENT, VISIT, "2024-01-02T01:30:00+09:00", "4548-4", "5.70000000000000000001", "%", "numeric"),
                         (PATIENT, VISIT, "2024-01-03", "4548-4", "6.4", "mg/dL", "numeric"),
                         (PATIENT, VISIT, "2024-01-03", "10834-0", "5.2", "g/dL", "numeric"),
                         (PATIENT, VISIT, "2024-01-03", "29303009", TEXT_VALUE, "", "text"),
                         (PATIENT, VISIT, "2024-01-03", "7777-7", "1", "mg/dL", "numeric"),
                         (PATIENT, VISIT, "2024-01-03", "7777-7", "2", "mmol/L", "numeric")],
    }
    for table, rows in tables.items():
        with (folder / f"{table}.csv").open("w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows(rows)


class IngestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.output = self.root / "result.duckdb"
        self.key = self.root / "ingest.key"
        fixture(self.source)

    def run_cli(self):
        return subprocess.run([sys.executable, "-m", "clinical_ingest", "--input", str(self.source),
                               "--output", str(self.output), "--key-file", str(self.key)],
                              capture_output=True, text=True, check=False)

    def snapshot(self):
        with closing(duckdb.connect(str(self.output), read_only=True)) as db:
            return {table: db.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall()
                    for (table,) in db.execute("SHOW TABLES").fetchall()}

    def test_cli_reconciles_and_is_reproducible(self):
        first = self.run_cli()
        self.assertEqual(first.returncode, 0, first.stderr)
        totals = json.loads(first.stdout)
        self.assertEqual([(t["input"], t["accepted"], t["removed"]) for t in totals],
                         [(2, 1, 1), (3, 1, 2), (1, 1, 0), (8, 4, 4)])
        original = self.snapshot()
        second = self.run_cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(original, self.snapshot())
        self.assertEqual(len({r[0] for table in ("patients", "conditions", "medications", "observations")
                              for r in original[table]}), 1)
        self.assertEqual(Counter(row[2] for row in original["rejected_rows"]), {
            "invalid_date": 1, "unknown_patient": 1, "missing_start": 1,
            "duplicate_row": 1, "unsupported_lab_unit": 1, "ambiguous_lab_unit": 2,
        })
        with closing(duckdb.connect(str(self.output), read_only=True)) as db:
            self.assertEqual(db.execute("SELECT start_date::VARCHAR, stop_date, generic_name FROM medications").fetchone(),
                             ("2024-01-01", None, "metformin"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM observations WHERE observation_code='4548-4' "
                                        "AND observed_date='2024-01-02' AND numeric_value>5.7").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT numeric_value::VARCHAR, unit FROM observations WHERE observation_code='10834-0'").fetchone(),
                             ("52.00000000000000000000", "g/L"))
        for identifier in (PATIENT, ADDRESS, VISIT, TEXT_VALUE, "unknown-person"):
            self.assertNotIn(identifier.encode(), self.output.read_bytes())
            self.assertNotIn(identifier, first.stdout + first.stderr + second.stdout + second.stderr)

    def test_empty_tables_are_valid(self):
        for table in ("conditions", "medications", "observations"):
            path = self.source / f"{table}.csv"
            path.write_text(path.read_text().splitlines()[0] + "\n", encoding="utf-8")
        totals = ingest(self.source, self.output, self.key)
        self.assertTrue(all(row["input"] == 0 for row in totals[1:]))

    def test_invalid_layout_and_late_failure_preserve_previous_database(self):
        ingest(self.source, self.output, self.key)
        digest = hashlib.sha256(self.output.read_bytes()).digest()
        observations = self.source / "observations.csv"
        original = observations.read_bytes()
        observations.write_text("WRONG,HEADER\na,b\n", encoding="utf-8")
        failed_layout = self.run_cli()
        self.assertEqual(failed_layout.returncode, 1)
        self.assertIn("header", failed_layout.stderr)
        observations.write_bytes(original + b'"unclosed,fixture-malformed-private-text\n')
        failed_row = self.run_cli()
        self.assertEqual(failed_row.returncode, 1)
        self.assertIn("Malformed CSV stream", failed_row.stderr)
        self.assertNotIn("fixture-malformed-private-text", failed_row.stderr)
        self.assertEqual(digest, hashlib.sha256(self.output.read_bytes()).digest())


if __name__ == "__main__":
    unittest.main()

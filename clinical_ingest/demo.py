"""Replay the required ingestion failures against a known synthetic cohort."""

import csv
import json
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .normalization import METFORMIN_LABEL


EXPECTED_COUNT = 10
PATIENT_PREFIX = "demo-private-patient-"
ENCOUNTER_PREFIX = "demo-private-encounter-"
NAME = "DemoFixturePrivateName"
ADDRESS = "DemoFixturePrivateStreet"
NOTE = "DemoFixturePrivateFreeText"
UNKNOWN = "demo-private-unknown-patient"
MARKERS = tuple(value.encode() for value in (PATIENT_PREFIX, ENCOUNTER_PREFIX, NAME, ADDRESS, NOTE, UNKNOWN))


@dataclass(frozen=True)
class Case:
    label: str
    rule: str
    reason: str
    date: str = "2024-06-03"
    unit: str = "%"
    patient: str = f"{PATIENT_PREFIX}1"


CASES = (
    Case("Impossible date", "Validate the written calendar date", "invalid_date", date="2024-02-30"),
    Case("Unsupported HbA1c unit", "Require % for numeric HbA1c", "unsupported_lab_unit", unit="mg/dL"),
    Case("Unknown patient", "Require an existing patient reference", "unknown_patient", patient=UNKNOWN),
)


class DemoError(RuntimeError):
    """A static, safe failure message for the terminal demo."""


def write_fixture(folder, case=None):
    folder.mkdir()
    patients, conditions, medications, observations = [], [], [], []
    for number in range(1, EXPECTED_COUNT + 1):
        patient = f"{PATIENT_PREFIX}{number}"
        encounter = f"{ENCOUNTER_PREFIX}{number}"
        patients.append((patient, "1980-01-01", NAME, ADDRESS))
        conditions.append((patient, "2024-06-04", "44054006"))
        medications.append((patient, "2024-06-01T23:59:00Z", "860975", METFORMIN_LABEL))
        observations.append((patient, encounter, "2024-06-02T00:01:00Z", "4548-4", "6.2", "%", "numeric"))
    observations.append((f"{PATIENT_PREFIX}1", "", "2024-06-02", "29303009", NOTE, "", "text"))
    if case is not None:
        observations.append((case.patient, f"{ENCOUNTER_PREFIX}invalid", case.date, "4548-4", "7.1", case.unit, "numeric"))

    for table, header, rows in (
        ("patients", ("Id", "BIRTHDATE", "FIRST", "ADDRESS"), patients),
        ("conditions", ("PATIENT", "START", "CODE"), conditions),
        ("medications", ("PATIENT", "START", "CODE", "DESCRIPTION"), medications),
        ("observations", ("PATIENT", "ENCOUNTER", "DATE", "CODE", "VALUE", "UNITS", "TYPE"), observations),
    ):
        with (folder / f"{table}.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)


def assert_private(*outputs):
    if any(marker in output for output in outputs for marker in MARKERS):
        raise DemoError("A fixture identifier appeared in a scanned output.")


def run_cli(module, *arguments):
    result = subprocess.run([sys.executable, "-m", module, *map(str, arguments)], capture_output=True, check=False)
    assert_private(result.stdout, result.stderr)
    if result.returncode:
        raise DemoError("A production CLI command failed during the fixture replay.")
    return json.loads(result.stdout)


def run_case(folder, key, case=None):
    write_fixture(folder, case)
    database = folder / "clean.duckdb"
    totals = run_cli("clinical_ingest", "--input", folder, "--output", database, "--key-file", key)
    assert_private(database.read_bytes())
    with closing(duckdb.connect(str(database), read_only=True)) as db:
        for (table,) in db.execute("SHOW TABLES").fetchall():
            assert_private(table.encode(), repr(db.table(table).fetchall()).encode())
        ledger = db.execute("SELECT file, reason_code, COUNT(*) FROM rejected_rows GROUP BY ALL").fetchall()
    cohort = run_cli("clinical_ingest.cohort", "--db", database)
    if cohort.get("count") != EXPECTED_COUNT or cohort.get("verification") != "passed":
        raise DemoError("The fixture cohort did not match its expected verified result.")
    expected_ledger = [] if case is None else [("observations.csv", case.reason, 1)]
    if ledger != expected_ledger:
        raise DemoError("The recorded fixture rejections did not match the expected rule.")
    return totals, ledger


def replay():
    with tempfile.TemporaryDirectory(prefix="clinical-demo-") as temporary:
        root = Path(temporary)
        key = root / "demo.key"
        baseline, _ = run_case(root / "baseline", key)
        expected = [dict(row) for row in baseline]
        next(row for row in expected if row["file"] == "observations.csv").update(
            input=EXPECTED_COUNT + 2, accepted=EXPECTED_COUNT + 1, removed=1,
        )
        cases = []
        for index, case in enumerate(CASES, start=1):
            totals, [(file, recorded_reason, removed)] = run_case(root / f"case-{index}", key, case)
            if totals != expected:
                raise DemoError("The accepted fixture totals changed after input validation.")
            cases.append({"case": case.label, "triggered_rule": case.rule, "file": file,
                          "rejection_reason": recorded_reason, "rejected_rows": removed,
                          "remaining_result": "matched expected cohort", "cohort_count": EXPECTED_COUNT})
        return {"dataset": "synthetic fixture", "expected_cohort_count": EXPECTED_COUNT,
                "baseline_cohort_count": EXPECTED_COUNT, "cases": cases, "status": "passed"}


def main():
    try:
        report = json.dumps(replay(), indent=2)
        assert_private(report.encode())
    except (DemoError, OSError, duckdb.Error, ValueError):
        sys.exit("Demo failed. The fixture, rejection ledger, cohort, or privacy check did not pass.")
    print(report)


if __name__ == "__main__":
    main()

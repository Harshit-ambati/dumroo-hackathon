import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clinical_ingest.normalization import METFORMIN_LABEL
from clinical_ingest.pipeline import ingest


def write_fixture(folder, include_exclusions):
    folder.mkdir()
    patients, conditions, medications, observations = [], [], [], []

    def case(name, *, birth="1980-01-01", starts=("2024-06-01",),
             labs=(("2024-06-02", "6.2"),), diagnosis="2024-05-01"):
        patients.append((name, birth))
        conditions.append((name, diagnosis, "44054006"))
        medications.extend((name, when, "860975", METFORMIN_LABEL) for when in starts)
        observations.extend((name, when, "4548-4", value, "%", "numeric") for when, value in labs)

    # Hand tally: the six specific cases and four ordinary controls qualify.
    case("above-threshold", labs=(("2024-06-02", "5.70000000000000000001"),))
    case("next-calendar-day", starts=("2024-06-01T23:59:00-08:00",),
         labs=(("2024-06-02T00:01:00+09:00", "6.2"),))
    case("on-birthday", birth="2006-06-01")
    case("later-diagnosis", diagnosis="2024-07-15")
    case("multiple-labs", labs=(("2024-06-02", "6.2"), ("2024-06-07", "7.1")))
    case("leap-birthday-after-february", birth="2004-02-29", starts=("2022-03-01",),
         labs=(("2022-03-02", "6.2"),))
    for index in range(4):
        case(f"adult-control-{index}")

    if include_exclusions:
        case("equals-threshold", labs=(("2024-06-02", "5.7"),))
        case("later-time-same-day", starts=("2024-06-01T08:00:00-08:00",),
             labs=(("2024-06-01T23:00:00-08:00", "6.2"),))
        case("day-before-birthday", birth="2006-06-02")
        case("adult-repeat-underage-first", birth="2006-06-02", starts=("2024-06-08", "2024-06-01"),
             labs=(("2024-06-10", "6.2"),))
        case("leap-birthday-before-march", birth="2004-02-29", starts=("2022-02-28",),
             labs=(("2022-03-02", "6.2"),))

    for name, header, rows in (
        ("patients", ("Id", "BIRTHDATE"), patients),
        ("conditions", ("PATIENT", "START", "CODE"), conditions),
        ("medications", ("PATIENT", "START", "CODE", "DESCRIPTION"), medications),
        ("observations", ("PATIENT", "DATE", "CODE", "VALUE", "UNITS", "TYPE"), observations),
    ):
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)


class CohortTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def run_query(self, database):
        return subprocess.run([sys.executable, "-m", "clinical_ingest.cohort", "--db", str(database)],
                              capture_output=True, text=True, check=False)

    def build(self, name, include_exclusions):
        source, output = self.root / name, self.root / f"{name}.duckdb"
        write_fixture(source, include_exclusions)
        ingest(source, output, self.root / "fixture.key")
        return output

    def test_hand_calculated_cohort_and_exclusions(self):
        for name, include_exclusions in (("qualifying", False), ("mixed", True)):
            with self.subTest(fixture=name):
                response = self.run_query(self.build(name, include_exclusions))
                self.assertEqual(response.returncode, 0, response.stderr)
                self.assertEqual(json.loads(response.stdout), {
                    "status": "released", "count": 10, "minimum_release_size": 10, "verification": "passed",
                })

    def test_small_counts_and_mismatches_do_not_release(self):
        import duckdb

        database = self.build("suppression", False)
        with duckdb.connect(str(database)) as db:
            db.execute("DELETE FROM conditions WHERE patient_id = (SELECT MIN(patient_id) FROM conditions)")
        response = self.run_query(database)
        self.assertEqual(response.returncode, 0, response.stderr)
        suppressed = {"status": "suppressed", "count": None, "minimum_release_size": 10, "verification": "passed"}
        self.assertEqual(json.loads(response.stdout), suppressed)
        with duckdb.connect(str(database)) as db:
            db.execute("UPDATE medications SET generic_name = NULL")
        mismatch = self.run_query(database)
        self.assertEqual(mismatch.returncode, 1)
        self.assertEqual(mismatch.stdout, "")
        self.assertEqual(mismatch.stderr.strip(), "Cohort verification failed. The two SQL calculations disagree.")
        with duckdb.connect(str(database)) as db:
            db.execute("DELETE FROM conditions")
        response = self.run_query(database)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertEqual(json.loads(response.stdout), suppressed)


if __name__ == "__main__":
    unittest.main()

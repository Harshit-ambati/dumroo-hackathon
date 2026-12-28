import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from clinical_ingest.api import create_app
from clinical_ingest.demo import CASES, UNKNOWN, assert_private, write_fixture
from clinical_ingest.pipeline import ingest


class DemoTests(unittest.TestCase):
    def test_one_command_replays_each_bad_input(self):
        result = subprocess.run([sys.executable, "-m", "clinical_ingest.demo"], capture_output=True, check=False)
        assert_private(result.stdout, result.stderr)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual(report["dataset"], "synthetic fixture")
        self.assertEqual(report["expected_cohort_count"], 10)
        self.assertEqual(report["baseline_cohort_count"], 10)
        self.assertEqual(report["status"], "passed")
        self.assertEqual([entry["rejection_reason"] for entry in report["cases"]],
                         ["invalid_date", "unsupported_lab_unit", "unknown_patient"])
        for case in report["cases"]:
            self.assertEqual(case["file"], "observations.csv")
            self.assertEqual(case["rejected_rows"], 1)
            self.assertEqual(case["remaining_result"], "matched expected cohort")
            self.assertEqual(case["cohort_count"], 10)

    def test_demo_fixture_identifiers_do_not_appear_in_api_responses(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, database = root / "source", root / "demo.duckdb"
            write_fixture(source, CASES[-1])
            ingest(source, database, root / "demo.key")
            assert_private(database.read_bytes())
            with TestClient(create_app(database)) as client:
                for response, status in (
                    (client.get("/v1/study"), 200),
                    (client.post("/v1/cohorts/count", json={"diagnosis_code": "44054006"}), 200),
                    (client.post("/v1/cohorts/count", json={"drug_code": "123456789"}), 200),
                    (client.post("/v1/cohorts/count", json={"patient_id": UNKNOWN}), 422),
                ):
                    assert_private(response.content, str(response.headers).encode())
                    self.assertEqual(response.status_code, status)


if __name__ == "__main__":
    unittest.main()

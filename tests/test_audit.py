import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from clinical_ingest.api import create_app
from clinical_ingest.demo import CASES, UNKNOWN, assert_private, write_fixture
from clinical_ingest.pipeline import ingest


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        source = cls.root / "source"
        cls.database = cls.root / "report.duckdb"
        write_fixture(source, CASES[-1])
        cls.ingestion_summary = ingest(source, cls.database, cls.root / "fixture.key")

    @staticmethod
    def run_audit(database):
        result = subprocess.run([sys.executable, "-m", "clinical_ingest.audit", "--db", str(database)],
                                capture_output=True, check=False)
        assert_private(result.stdout, result.stderr)
        return result

    def test_report_matches_ingestion_and_public_study(self):
        report = self.run_audit(self.database)
        self.assertEqual(report.returncode, 0, report.stderr)
        content = json.loads(report.stdout)
        self.assertEqual(content["ingestion"], {
            "reconciled": True,
            "file_totals": self.ingestion_summary,
            "rejections_by_reason": [{"file": "observations.csv", "reason_code": "unknown_patient", "rows": 1}],
        })
        with TestClient(create_app(self.database)) as client:
            response = client.get("/v1/study")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(content["study"]["response"], response.json())
        self.assertEqual(content["study"]["response"]["count"], 10)
        self.assertEqual(content["study"]["criteria"]["lab"]["minimum_exclusive"], "5.7")

    def test_suppression_and_invalid_ledger(self):
        database = self.root / "suppressed.duckdb"
        shutil.copyfile(self.database, database)
        with closing(duckdb.connect(str(database))) as db:
            db.execute("UPDATE conditions SET diagnosis_code='123456789' WHERE patient_id = (SELECT MIN(patient_id) FROM patients)")
        report = self.run_audit(database)
        self.assertEqual(report.returncode, 0, report.stderr)
        with TestClient(create_app(database)) as client:
            response = client.get("/v1/study")
        self.assertEqual(response.json(), {"status": "suppressed", "count": None, "minimum_release_size": 10})
        self.assertEqual(json.loads(report.stdout)["study"]["response"], response.json())
        with closing(duckdb.connect(str(database))) as db:
            db.execute("UPDATE rejected_rows SET reason_code = ?", [UNKNOWN])
        failed = self.run_audit(database)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, b"")
        self.assertIn(b"unexpected filename or rejection code", failed.stderr)
        with closing(duckdb.connect(str(database))) as db:
            db.execute("UPDATE rejected_rows SET reason_code = 'unknown_patient'")
            db.execute("UPDATE file_totals SET input_rows = input_rows + 1 WHERE file = 'observations.csv'")
        failed = self.run_audit(database)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, b"")
        self.assertIn(b"do not reconcile", failed.stderr)


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from clinical.evaluations import evaluate_sample
from clinical.fixtures import write_fixture
from clinical.independent import raw_study_count
from clinical.pipeline import build, ingredient_name
from clinical.queries import InvalidFilter, cohort_result, open_store, quality_report, reference_study_count, study_count
from clinical.server import handler_for


class PlatformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.inputs = cls.root / "sample"
        cls.store = cls.root / "sample.sqlite"
        write_fixture(cls.inputs)
        build(cls.inputs, cls.store, b"x" * 32, "sample")

    def test_study_matches_expected_across_three_calculations(self):
        # The fixtures cover written-day comparisons across offsets, a lab exactly
        # at 5.7, an 18th birthday, an earlier underage prescription, a later
        # diagnosis, repeat testing and exact duplicate records.
        with open_store(self.store) as db:
            self.assertEqual(study_count(db), 12)
            self.assertEqual(reference_study_count(db), 12)
        self.assertEqual(raw_study_count(self.inputs, {"860975"}), 12)

    def test_bad_rows_have_a_single_audit_reason(self):
        with open_store(self.store) as db:
            report = quality_report(db)
            reasons = {entry["reason"]: entry["rows"] for entry in report["rejections"]}
            self.assertEqual(reasons, {
                "duplicate_row": 1, "invalid_date": 1, "unexpected_lab_unit": 1, "unknown_patient": 1,
            })
            row = next(row for row in report["files"] if row["file"] == "observations.csv")
            self.assertEqual(row["input"], row["accepted"] + row["rejected"])
            self.assertEqual(len(db.execute("SELECT DISTINCT source_row FROM rejected_rows").fetchall()), 4)

    def test_suppression_boundary_and_identical_small_count_responses(self):
        with open_store(self.store) as db:
            zero = cohort_result(db, {"diagnosis_code": "1010101010"})
            one = cohort_result(db, {"diagnosis_code": "22298006"})
            nine = cohort_result(db, {"diagnosis_code": "195967001"})
            ten = cohort_result(db, {"diagnosis_code": "38341003"})
        self.assertEqual(zero, one)
        self.assertEqual(one, nine)
        self.assertEqual(nine, {"status": "suppressed", "count": None, "minimum": 10})
        self.assertEqual(ten["count"], 10)

    def test_filters_use_distinct_patients_and_intersect(self):
        with open_store(self.store) as db:
            result = cohort_result(db, {
                "diagnosis_code": "44054006", "drug_code": "860975",
                "lab_code": "4548-4", "operator": "gt", "threshold": "5.7",
            })
            self.assertEqual(result["count"], 16)
            self.assertEqual(result["unit"], "%")
            with self.assertRaises(InvalidFilter):
                cohort_result(db, {"patient_id": "fixture-patient-01"})
            with self.assertRaises(InvalidFilter):
                cohort_result(db, {"lab_code": "4548-4", "operator": "gt", "threshold": "NaN"})

    def test_packaging_and_observation_normalization(self):
        self.assertEqual(ingredient_name("1 ML Epoetin Alfa 4000 UNT/ML Injection [Epogen]"), "epoetin alfa")
        self.assertEqual(ingredient_name("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"), "metformin")
        with open_store(self.store) as db:
            labs = {row[0]: (row[1], row[2]) for row in db.execute(
                "SELECT code, number, unit FROM observations WHERE code IN ('QALY', '10834-0', '85352-3')"
            )}
        self.assertEqual(labs, {"QALY": ("1", "a"), "10834-0": ("52", "g/L"), "85352-3": ("2", "{#}")})

    def test_private_store_contains_no_raw_identifiers_and_rebuild_is_stable(self):
        data = self.store.read_bytes()
        for forbidden in (b"fixture-patient-01", b"fixture-visit-01", b"PrivateSample", b"Secret Avenue"):
            self.assertNotIn(forbidden, data)
        rebuilt = self.root / "rebuilt.sqlite"
        build(self.inputs, rebuilt, b"x" * 32, "sample")
        with open_store(self.store) as first, open_store(rebuilt) as second:
            sql = "SELECT patient FROM patients ORDER BY patient"
            self.assertEqual(first.execute(sql).fetchall(), second.execute(sql).fetchall())

    def test_isolated_evaluation_suite(self):
        outcome = evaluate_sample()
        self.assertEqual(outcome["status"], "passed")
        self.assertEqual(len(outcome["checks"]), 7)

    def test_api_rejects_identifier_filters_and_never_returns_internal_rows(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.store)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                root = f"http://127.0.0.1:{server.server_port}"
                with urlopen(f"{root}/api/study", timeout=3) as response:
                    self.assertEqual(json.load(response)["count"], 12)
                request = Request(f"{root}/api/cohorts", b'{"patient_id":"fixture-patient-01"}', {"Content-Type": "application/json"})
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 400)
                with error.exception as response:
                    self.assertNotIn(b"fixture-patient-01", response.read())
                with self.assertRaises(HTTPError) as error:
                    urlopen(f"{root}/api/patients", timeout=3)
                self.assertEqual(error.exception.code, 404)
                error.exception.close()
            finally:
                server.shutdown()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()

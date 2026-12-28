import json
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from clinical_ingest.api import create_app
from clinical_ingest.pipeline import ingest
from test_cohort import write_fixture


SUPPRESSED = {"status": "suppressed", "count": None, "minimum_release_size": 10}
PRIVATE_SENTINEL = "synthetic-private-identifier-sentinel"


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        source = cls.root / "research-fixture"
        cls.database = cls.root / "api.duckdb"
        write_fixture(source, include_exclusions=False)
        ingest(source, cls.database, cls.root / "fixture.key")
        with closing(duckdb.connect(str(cls.database))) as db:
            db.execute("""INSERT INTO conditions SELECT patient_id, NULL, DATE '2023-01-01', NULL,
                          '195967001' FROM patients ORDER BY patient_id LIMIT 9""")
            db.execute("""INSERT INTO conditions SELECT patient_id, NULL, DATE '2023-02-01', NULL,
                          '44054006' FROM patients""")

    def test_counts_and_all_supported_filter_types(self):
        with TestClient(create_app(self.database)) as client:
            zero = client.post("/v1/cohorts/count", json={"diagnosis_code": "123456789"})
            nine = client.post("/v1/cohorts/count", json={"diagnosis_code": "195967001"})
            self.assertEqual(zero.status_code, 200)
            self.assertEqual(nine.status_code, 200)
            self.assertEqual(zero.content, nine.content)
            self.assertEqual(zero.headers, nine.headers)
            self.assertEqual(zero.json(), SUPPRESSED)
            for filters in (
                {"diagnosis_code": "44054006"},
                {"drug_code": "860975"},
                {"lab": {"code": "4548-4", "unit": "%", "operator": "gt", "threshold": "5.7"}},
                {"diagnosis_code": "44054006", "drug_code": "860975",
                 "lab": {"code": "4548-4", "unit": "%", "operator": "gt", "threshold": "5.7"}},
            ):
                result = client.post("/v1/cohorts/count", json=filters)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json(), {"status": "released", "count": 10, "minimum_release_size": 10})
            self.assertEqual(client.get("/v1/study").json(), {
                "status": "released", "count": 10, "minimum_release_size": 10, "verification": "passed",
            })

    def test_study_uses_identical_suppression_response(self):
        database = self.root / "study-suppression.duckdb"
        shutil.copyfile(self.database, database)
        with closing(duckdb.connect(str(database))) as db:
            db.execute("DELETE FROM conditions WHERE patient_id = (SELECT MIN(patient_id) FROM patients)")
        with TestClient(create_app(database)) as client:
            study = client.get("/v1/study")
            other = client.post("/v1/cohorts/count", json={"diagnosis_code": "123456789"})
            self.assertEqual(study.status_code, 200)
            self.assertEqual(study.content, other.content)
            self.assertEqual(study.headers, other.headers)
            self.assertEqual(study.json(), SUPPRESSED)
        with closing(duckdb.connect(str(database))) as db:
            db.execute("UPDATE medications SET generic_name = NULL")
        with TestClient(create_app(database)) as client:
            mismatch = client.get("/v1/study")
            self.assertEqual(mismatch.status_code, 503)
            self.assertEqual(mismatch.json(), {"detail": "Study verification failed."})
        with closing(duckdb.connect(str(database))) as db:
            db.execute("DELETE FROM conditions")
        with TestClient(create_app(database)) as client:
            zero = client.get("/v1/study")
            self.assertEqual(zero.content, study.content)
            self.assertEqual(zero.headers, study.headers)

    def test_invalid_filters_do_not_echo_input(self):
        lab = {"code": "4548-4", "unit": "%", "operator": "gt", "threshold": "5.7"}
        invalid = [
            {}, {"diagnosis_code": 44054006}, {"drug_code": PRIVATE_SENTINEL},
            {"patient_id": PRIVATE_SENTINEL, "diagnosis_code": "44054006"},
            {"lab": {**lab, "code": "4548"}}, {"lab": {**lab, "threshold": 5.7}},
            {"lab": {**lab, "threshold": "NaN"}}, {"lab": {**lab, "threshold": "5.700000000000000000001"}},
            {"lab": {**lab, "operator": "contains"}}, {"lab": {**lab, "unit": PRIVATE_SENTINEL}},
            {"lab": {**lab, "value": PRIVATE_SENTINEL}},
        ]
        with TestClient(create_app(self.database)) as client:
            for filters in invalid:
                response = client.post("/v1/cohorts/count", json=filters)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"detail": "Use only the documented clinical filters and values."})
                self.assertNotIn(PRIVATE_SENTINEL, response.text + str(response.headers))
            malformed = client.post("/v1/cohorts/count", content=f'{{"{PRIVATE_SENTINEL}', headers={"Content-Type": "application/json"})
            self.assertEqual(malformed.status_code, 422)
            self.assertNotIn(PRIVATE_SENTINEL, malformed.text)
            unexpected_param = client.get("/v1/study", params={"patient_id": PRIVATE_SENTINEL})
            self.assertEqual(unexpected_param.status_code, 422)
            self.assertNotIn(PRIVATE_SENTINEL, unexpected_param.text)
            trailing_slash = client.get("/v1/study/", params={"patient_id": PRIVATE_SENTINEL}, follow_redirects=False)
            self.assertEqual(trailing_slash.status_code, 404)
            self.assertNotIn(PRIVATE_SENTINEL, trailing_slash.text + str(trailing_slash.headers))

    def test_success_and_error_responses_do_not_expose_identifiers(self):
        with closing(duckdb.connect(str(self.database), read_only=True)) as db:
            pseudonyms = [row[0] for row in db.execute("SELECT patient_id FROM patients").fetchall()]
        with TestClient(create_app(self.database)) as client:
            for response in (client.get("/v1/study"), client.post("/v1/cohorts/count", json={"drug_code": "860975"}),
                             client.get("/v1/patients/" + pseudonyms[0]), client.get("/openapi.json"), client.get("/docs")):
                body_and_headers = response.text + str(response.headers)
                self.assertNotIn("patient_id", body_and_headers)
                self.assertNotIn("above-threshold", body_and_headers)
                self.assertTrue(all(identifier not in body_and_headers for identifier in pseudonyms))
                self.assertEqual(response.headers["cache-control"], "no-store")
        with TestClient(create_app(self.root / "absent.duckdb")) as client:
            response = client.get("/v1/study")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(json.loads(response.content), {"detail": "The cohort store is unavailable."})


if __name__ == "__main__":
    unittest.main()

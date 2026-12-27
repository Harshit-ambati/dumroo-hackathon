from pathlib import Path
from secrets import token_bytes
from tempfile import TemporaryDirectory

from .fixtures import write_fixture
from .independent import raw_study_count
from .pipeline import build
from .queries import cohort_result, open_store, reference_study_count, study_count


def evaluate_sample():
    """Replay known failure cases on temporary fixtures, returning aggregate outcomes."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        key = token_bytes(32)
        for fixture, include_bad in (("control", False), ("injected", True)):
            write_fixture(root / fixture, include_bad_inputs=include_bad)
            build(root / fixture, root / f"{fixture}.sqlite", key, "sample")
        with open_store(root / "control.sqlite") as control, open_store(root / "injected.sqlite") as injected:
            rejections = dict(injected.execute("SELECT reason, COUNT(*) FROM rejected_rows GROUP BY reason"))
            small = [cohort_result(injected, {"diagnosis_code": code}) for code in ("1010101010", "22298006", "195967001")]
            ten = cohort_result(injected, {"diagnosis_code": "38341003"})
            counts = (study_count(control), study_count(injected), reference_study_count(injected),
                      raw_study_count(root / "injected", {"860975"}))
        checks = [
            ("Incompatible HbA1c unit", rejections.get("unexpected_lab_unit") == 1, "Rejected as an unexpected lab unit"),
            ("Impossible date", rejections.get("invalid_date") == 1, "Rejected as an invalid date"),
            ("Unknown patient", rejections.get("unknown_patient") == 1, "Rejected because the patient is missing from the roster"),
            ("Repeated lab result", rejections.get("duplicate_row") == 1, "Duplicate removed and logged"),
            ("Small-cohort query", small[0] == small[1] == small[2] == {"status": "suppressed", "count": None, "minimum": 10}, "Same response for every suppressed test case"),
            ("Release boundary", ten["status"] == "released" and ten["count"] == 10, "A count of 10 can be released"),
            ("Study result stability", counts == (12, 12, 12, 12), "Control, injected data, Python and raw CSV checks match the expected fixture count"),
        ]
        return {"status": "passed" if all(passed for _, passed, _ in checks) else "failed", "checks": [
            {"name": name, "passed": bool(passed), "outcome": outcome if passed else "Expected behavior was not observed"}
            for name, passed, outcome in checks
        ]}

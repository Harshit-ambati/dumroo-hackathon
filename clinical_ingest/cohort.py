"""Verified aggregate count for the Dumroo metformin study."""

import argparse
import json
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import duckdb


MIN_RELEASE = 10
STUDY_CRITERIA = {
    "diagnosis": {"snomed_code": "44054006", "timing": "Any recorded diagnosis date"},
    "treatment": {"generic_name": "metformin", "rxnorm_code": "860975",
                  "anchor": "Earliest metformin START day before age or lab filtering"},
    "age": {"minimum_years": 18, "timing": "Age by birthday on the first metformin day"},
    "lab": {"loinc_code": "4548-4", "unit": "%", "minimum_exclusive": "5.7",
            "timing": "At least one result on a strictly later calendar day"},
    "calendar": "Calendar dates as written in the source files",
    "count_unit": "Distinct patients",
}

STUDY_SQL = """
WITH first_metformin AS (
    SELECT patient_id, MIN(start_date) AS first_start
    FROM medications
    WHERE generic_name = ?
    GROUP BY patient_id
)
SELECT COUNT(*)
FROM first_metformin m JOIN patients p USING (patient_id)
WHERE date_diff('year', p.birth_date, m.first_start)
      - CASE WHEN (month(m.first_start), day(m.first_start)) < (month(p.birth_date), day(p.birth_date))
             THEN 1 ELSE 0 END >= ?
  AND EXISTS (
      SELECT 1 FROM conditions c
      WHERE c.patient_id = p.patient_id AND c.diagnosis_code = ?
  )
  AND EXISTS (
      SELECT 1 FROM observations o
      WHERE o.patient_id = p.patient_id AND o.observation_code = ?
        AND o.unit = ? AND o.numeric_value > ? AND o.observed_date > m.first_start
  )
"""

# Start from qualifying lab rows. A prescription can serve as the anchor only
# if no earlier metformin row exists. The DOB cutoff avoids age arithmetic.
REFERENCE_SQL = """
WITH lab_matches AS (
    SELECT o.patient_id
    FROM observations o
    JOIN medications m ON o.patient_id = m.patient_id AND o.observed_date > m.start_date
    ANTI JOIN medications earlier ON earlier.patient_id = m.patient_id
        AND earlier.drug_code = ? AND earlier.start_date < m.start_date
    JOIN patients p ON o.patient_id = p.patient_id
    WHERE o.observation_code = ? AND o.unit = ? AND o.numeric_value > ?
      AND m.drug_code = ?
      AND p.birth_date <= m.start_date - (? * INTERVAL '1 year')
), qualified AS (
    SELECT patient_id FROM lab_matches
    INTERSECT
    SELECT patient_id FROM conditions WHERE diagnosis_code = ?
)
SELECT COUNT(*) FROM qualified
"""


class VerificationError(RuntimeError):
    """The study and reference counts disagree."""


def release_count(count):
    return {
        "status": "released" if count >= MIN_RELEASE else "suppressed",
        "count": count if count >= MIN_RELEASE else None,
        "minimum_release_size": MIN_RELEASE,
    }


def verified_study(db):
    treatment = STUDY_CRITERIA["treatment"]
    age = STUDY_CRITERIA["age"]["minimum_years"]
    diagnosis = STUDY_CRITERIA["diagnosis"]["snomed_code"]
    lab = STUDY_CRITERIA["lab"]
    lab_args = (lab["loinc_code"], lab["unit"], Decimal(lab["minimum_exclusive"]))
    drug_code = treatment["rxnorm_code"]
    count = db.execute(STUDY_SQL, (treatment["generic_name"], age, diagnosis, *lab_args)).fetchone()[0]
    reference_count = db.execute(REFERENCE_SQL, (drug_code, *lab_args, drug_code, age, diagnosis)).fetchone()[0]
    if count != reference_count:
        raise VerificationError("The two SQL calculations disagree.")
    result = release_count(count)
    if result["status"] == "released":
        result["verification"] = "passed"
    return result


def main():
    parser = argparse.ArgumentParser(description="Verify the metformin study and return its aggregate count.")
    parser.add_argument("--db", required=True, type=Path, help="Cleaned DuckDB database")
    args = parser.parse_args()
    try:
        with closing(duckdb.connect(str(args.db), read_only=True)) as db:
            result = verified_study(db)
    except VerificationError as exc:
        parser.exit(1, f"Cohort verification failed. {exc}\n")
    except (OSError, duckdb.Error):
        parser.exit(1, "Cohort query failed. Check that the database exists and was built by the ingestion CLI.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

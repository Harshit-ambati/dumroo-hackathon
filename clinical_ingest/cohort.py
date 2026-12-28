"""Verified aggregate count for the Dumroo metformin study."""

import argparse
import json
from contextlib import closing
from pathlib import Path

import duckdb


MIN_RELEASE = 10

STUDY_SQL = """
WITH first_metformin AS (
    SELECT patient_id, MIN(start_date) AS first_start
    FROM medications
    WHERE generic_name = 'metformin'
    GROUP BY patient_id
)
SELECT COUNT(*)
FROM first_metformin m JOIN patients p USING (patient_id)
WHERE date_diff('year', p.birth_date, m.first_start)
      - CASE WHEN (month(m.first_start), day(m.first_start)) < (month(p.birth_date), day(p.birth_date))
             THEN 1 ELSE 0 END >= 18
  AND EXISTS (
      SELECT 1 FROM conditions c
      WHERE c.patient_id = p.patient_id AND c.diagnosis_code = '44054006'
  )
  AND EXISTS (
      SELECT 1 FROM observations o
      WHERE o.patient_id = p.patient_id AND o.observation_code = '4548-4'
        AND o.unit = '%' AND o.numeric_value > 5.7 AND o.observed_date > m.first_start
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
        AND earlier.drug_code = '860975' AND earlier.start_date < m.start_date
    JOIN patients p ON o.patient_id = p.patient_id
    WHERE o.observation_code = '4548-4' AND o.unit = '%' AND o.numeric_value > 5.7
      AND m.drug_code = '860975'
      AND p.birth_date <= m.start_date - INTERVAL '18 years'
), qualified AS (
    SELECT patient_id FROM lab_matches
    INTERSECT
    SELECT patient_id FROM conditions WHERE diagnosis_code = '44054006'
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
    count = db.execute(STUDY_SQL).fetchone()[0]
    reference_count = db.execute(REFERENCE_SQL).fetchone()[0]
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

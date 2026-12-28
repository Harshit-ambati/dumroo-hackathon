"""Read-only ingestion and study audit for judges."""

import argparse
import json
from collections import Counter
from contextlib import closing
from pathlib import Path

import duckdb

from .cohort import STUDY_CRITERIA, VerificationError, verified_study
from .pipeline import REQUIRED


REJECTION_CODES = {
    "ambiguous_lab_unit", "conflicting_patient_id", "duplicate_row", "invalid_clinical_code",
    "invalid_column_count", "invalid_date", "invalid_numeric_value", "metformin_product_requires_review",
    "numeric_out_of_storage_range", "unknown_patient", "unsupported_lab_unit",
    "unsupported_observation_code", "unsupported_value_type",
} | {f"missing_{field.lower()}" for fields in REQUIRED.values() for field in fields if field != "UNITS"}


class AuditError(RuntimeError):
    """The ingestion ledger failed an audit check."""


def ingestion_audit(db):
    files = {f"{table}.csv": table for table in REQUIRED}
    recorded = db.execute("SELECT file, input_rows, accepted_rows, removed_rows FROM file_totals").fetchall()
    totals = {row[0]: row[1:] for row in recorded}
    if len(recorded) != len(files) or totals.keys() != files.keys():
        raise AuditError("Expected one ingestion total per source file.")

    reasons = []
    removed_by_file = Counter()
    for file, reason, rows in db.execute("""
        SELECT file, reason_code, COUNT(*) FROM rejected_rows GROUP BY ALL ORDER BY file, reason_code
    """).fetchall():
        if file not in files or reason not in REJECTION_CODES:
            raise AuditError("The ledger contains an unexpected filename or rejection code.")
        removed_by_file[file] += rows
        reasons.append({"file": file, "reason_code": reason, "rows": rows})

    file_totals = []
    for file, table in files.items():
        input_rows, accepted, removed = totals[file]
        stored_rows = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if accepted != stored_rows or removed != removed_by_file[file] or input_rows != accepted + removed:
            raise AuditError("The ingestion totals do not reconcile with the cleaned tables and rejection ledger.")
        file_totals.append({"file": file, "input": input_rows, "accepted": accepted, "removed": removed})
    return {"reconciled": True, "file_totals": file_totals, "rejections_by_reason": reasons}


def build_report(db):
    return {"ingestion": ingestion_audit(db),
            "study": {"criteria": STUDY_CRITERIA, "response": verified_study(db)}}


def main():
    parser = argparse.ArgumentParser(description="Render the clean-store ingestion and cohort audit as JSON.")
    parser.add_argument("--db", required=True, type=Path, help="Cleaned DuckDB database")
    args = parser.parse_args()
    try:
        with closing(duckdb.connect(str(args.db), read_only=True)) as db:
            db.execute("BEGIN TRANSACTION")
            report = build_report(db)
    except (AuditError, VerificationError) as exc:
        parser.exit(1, f"Audit failed. {exc}\n")
    except (OSError, duckdb.Error):
        parser.exit(1, "Audit failed. Check that the database exists and was built by the ingestion CLI.\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

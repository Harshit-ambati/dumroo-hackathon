import argparse
import csv
import json
import sqlite3
from pathlib import Path

from .evaluations import evaluate_sample
from .fixtures import write_fixture
from .independent import raw_study_count
from .pipeline import build, local_key
from .queries import open_store, quality_report, reference_study_count, result_for, store_info, study_count
from .server import serve


def main():
    parser = argparse.ArgumentParser(description="Cohort Lab, a local synthetic clinical data platform.")
    parser.add_argument("--db", default=Path(".local/cohort.sqlite"), type=Path, help="Store location")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="Normalize a folder containing the four organizer CSVs")
    ingest.add_argument("--data", required=True, type=Path)
    ingest.add_argument("--key-file", default=Path(".local/pseudonym.key"), type=Path)
    sample = commands.add_parser("sample", help="Build a labeled demonstration store")
    sample.add_argument("--data", default=Path(".local/sample-input"), type=Path)
    sample.add_argument("--key-file", default=Path(".local/sample.key"), type=Path)
    ui = commands.add_parser("serve", help="Run the local UI and API")
    ui.add_argument("--port", default=8765, type=int)
    verify = commands.add_parser("verify", help="Compare independent study calculations and reconcile input rows")
    verify.add_argument("--data", type=Path, help="Optionally cross-check against the original CSV folder")
    verify.add_argument("--metformin-code", action="append", help="Profiled RxNorm code. Repeat for multiple products")
    commands.add_parser("quality", help="Print the aggregate data quality report")
    commands.add_parser("eval", help="Replay the fixture-based correctness and privacy checks")
    args = parser.parse_args()
    if args.command == "verify" and bool(args.data) != bool(args.metformin_code):
        parser.error("Supply --data and --metformin-code together for the source CSV cross-check.")
    try:
        if args.command in {"ingest", "sample"}:
            if args.command == "sample":
                write_fixture(args.data)
            build(args.data, args.db, local_key(args.key_file), "sample" if args.command == "sample" else "organizer")
            print("Store built. Run 'python -m clinical verify' to validate its research result.")
        elif args.command == "serve":
            serve(args.db, args.port)
        elif args.command == "eval":
            result = evaluate_sample()
            print(json.dumps(result, indent=2))
            if result["status"] != "passed":
                parser.exit(1)
        else:
            with open_store(args.db) as db:
                if args.command == "quality":
                    print(json.dumps(quality_report(db), indent=2))
                else:
                    main_count = study_count(db)
                    if main_count != reference_study_count(db):
                        parser.exit(1, "The independent study calculations disagree.\n")
                    for file, total, accepted in db.execute("SELECT * FROM file_stats"):
                        rejected = db.execute("SELECT COUNT(*) FROM rejected_rows WHERE file = ?", (file,)).fetchone()[0]
                        if total != accepted + rejected:
                            parser.exit(1, "Input and disposition totals disagree.\n")
                    checks = {"independent_check": "passed", "row_reconciliation": "passed"}
                    if args.data:
                        if main_count != raw_study_count(args.data, set(args.metformin_code)):
                            parser.exit(1, "The source CSV and normalized study calculations disagree.\n")
                        checks["source_csv_check"] = "passed"
                    print(json.dumps({**store_info(db), **checks, **result_for(main_count)}, indent=2))
    except KeyboardInterrupt:
        return
    except (OSError, UnicodeError, csv.Error, sqlite3.Error):
        parser.exit(1, "Could not read the input or write the data store. Verify file access and CSV format.\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()

import argparse
import json
from pathlib import Path

import duckdb

from .pipeline import IngestError, ingest


def main():
    parser = argparse.ArgumentParser(description="Build the local pseudonymous clinical DuckDB database.")
    parser.add_argument("--input", required=True, type=Path, help="Folder containing the four CSVs")
    parser.add_argument("--output", required=True, type=Path, help="DuckDB database path to publish")
    parser.add_argument("--key-file", type=Path, help="Private 32-byte key path. Defaults beside the database.")
    args = parser.parse_args()
    try:
        totals = ingest(args.input, args.output, args.key_file or args.output.parent / ".clinical-ingest.key")
    except IngestError as exc:
        parser.exit(1, f"Ingest failed. {exc}\n")
    except (OSError, duckdb.Error):
        parser.exit(1, "Ingest failed. Check input readability, database access, and available disk space.\n")
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    main()

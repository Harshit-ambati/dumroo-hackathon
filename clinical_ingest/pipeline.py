import csv
import hmac
import json
import os
import secrets
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

import duckdb

from .normalization import (
    FIXED_UNITS, INTEGER_CODE, LOINC, SOURCE_MEASURES, Reject,
    medication_name, numeric_value, written_day,
)


REQUIRED = {
    "patients": ("ID", "BIRTHDATE"),
    "conditions": ("PATIENT", "START", "CODE"),
    "medications": ("PATIENT", "START", "CODE"),
    "observations": ("PATIENT", "DATE", "CODE", "TYPE", "VALUE", "UNITS"),
}
FIELDS = {
    "patients": {"patient_id": "VARCHAR", "birth_date": "DATE", "death_date": "DATE"},
    "conditions": {"patient_id": "VARCHAR", "encounter_id": "VARCHAR", "start_date": "DATE", "stop_date": "DATE", "diagnosis_code": "VARCHAR"},
    "medications": {"patient_id": "VARCHAR", "encounter_id": "VARCHAR", "start_date": "DATE", "stop_date": "DATE", "drug_code": "VARCHAR", "generic_name": "VARCHAR"},
    "observations": {"patient_id": "VARCHAR", "encounter_id": "VARCHAR", "observed_date": "DATE", "observation_code": "VARCHAR", "value_type": "VARCHAR", "numeric_value": "DECIMAL(38,20)", "unit": "VARCHAR"},
}
STAGING_FIELDS = {"source_record": "BIGINT", "fingerprint": "VARCHAR", "reason": "VARCHAR"}


class IngestError(ValueError):
    """A safe pipeline error suitable for CLI output."""


def open_csv(path):
    return path.open(encoding="utf-8-sig", newline="")


def inspect_layout(folder):
    headers = {}
    for table, required in REQUIRED.items():
        filename = f"{table}.csv"
        try:
            with open_csv(folder / filename) as handle:
                header = tuple(field.strip().upper() for field in next(csv.reader(handle, strict=True), []))
        except (OSError, UnicodeError, csv.Error):
            raise IngestError(f"Could not read the header of {filename}.") from None
        if "" in header or len(header) != len(set(header)) or not set(required).issubset(header):
            raise IngestError(f"Invalid header or missing required columns in {filename}.")
        headers[table] = header
    return headers


def load_key(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(secrets.token_bytes(32))
                stream.close()
                try:
                    if os.name == "nt":
                        temporary.rename(path)  # Windows rename fails if the destination already exists.
                    else:
                        os.link(temporary, path)
                except FileExistsError:
                    pass
            finally:
                temporary.unlink(missing_ok=True)
    key = path.read_bytes()
    if len(key) != 32:
        raise IngestError("The local pseudonym key must contain exactly 32 bytes.")
    return key


def identifier(key, domain, value):
    return hmac.digest(key, f"{domain}\0{value}".encode("utf-8"), "sha256").hex()


def optional_day(raw, field, required_day, applied):
    if not raw:
        applied.add(f"optional_{field}_blank")
        return ""
    try:
        day = written_day(raw)
    except Reject:
        applied.add(f"invalid_{field}_cleared")
        return ""
    if day < required_day:
        applied.add(f"{field}_before_start_cleared")
        return ""
    return day


def normalize(table, row, key, roster, applied):
    for name in REQUIRED[table]:
        if name != "UNITS" and not row[name]:
            raise Reject(f"missing_{name.lower()}")
    if table == "patients":
        birth = written_day(row["BIRTHDATE"])
        death = optional_day(row.get("DEATHDATE", ""), "death_date", birth, applied)
        patient = identifier(key, "patient", row["ID"])
        roster[row["ID"]] = patient
        return patient, birth, death

    patient = roster.get(row["PATIENT"])
    if patient is None:
        raise Reject("unknown_patient")
    encounter = row.get("ENCOUNTER", "")
    encounter = identifier(key, "encounter", encounter) if encounter else ""
    code = row["CODE"]
    if table == "observations":
        if not (INTEGER_CODE.fullmatch(code) or LOINC.fullmatch(code) or code in SOURCE_MEASURES):
            raise Reject("unsupported_observation_code")
        day = written_day(row["DATE"])
        value_type = row["TYPE"].lower()
        if not (value_type == "numeric" or (value_type == "text" and code != "4548-4")):
            raise Reject("unsupported_value_type")
        if value_type == "text":
            applied.add("text_value_withheld")
            return patient, encounter, day, code, value_type, "", ""
        number, unit, converted = numeric_value(row["VALUE"], row["UNITS"], code)
        if converted:
            applied.add("concentration_converted_to_g_per_l")
        elif unit != row["UNITS"]:
            applied.add("percent_unit_label_normalized")
        return patient, encounter, day, code, value_type, number, unit

    if not INTEGER_CODE.fullmatch(code):
        raise Reject("invalid_clinical_code")
    start = written_day(row["START"])
    stop = optional_day(row.get("STOP", ""), "stop_date", start, applied)
    if table == "conditions":
        return patient, encounter, start, stop, code
    generic = medication_name(code, row.get("DESCRIPTION", ""))
    applied.add("generic_name_mapped" if generic else "generic_name_unmapped")
    return patient, encounter, start, stop, code, generic


def stage_file(table, folder, header, safe_file, key, roster, rules):
    total = 0
    with open_csv(folder / f"{table}.csv") as source, safe_file.open("w", encoding="utf-8", newline="") as target:
        reader = csv.reader(source, strict=True)
        if tuple(field.strip().upper() for field in next(reader, [])) != header:
            raise IngestError(f"The header changed during ingest of {table}.csv.")
        writer = csv.writer(target)
        for total, values in enumerate(reader, start=1):
            applied = set()
            try:
                if len(values) != len(header):
                    raise Reject("invalid_column_count")
                row = dict(zip(header, (field.strip() for field in values)))
                normalized = normalize(table, row, key, roster, applied)
                fingerprint = identifier(key, table, json.dumps(values, ensure_ascii=False, separators=(",", ":")))
                writer.writerow((total, fingerprint, "", *normalized))
                rules.update((f"{table}.csv", reason) for reason in applied)
            except Reject as rejection:
                writer.writerow((total, "", str(rejection), *("" for _ in FIELDS[table])))
    return total


def read_staged(db, table, safe_file):
    types = {**STAGING_FIELDS, **dict.fromkeys(FIELDS[table], "VARCHAR")}
    columns = "{" + ", ".join(f"'{name}': '{dtype}'" for name, dtype in types.items()) + "}"
    db.execute(f"""CREATE TEMP TABLE staging AS SELECT * FROM read_csv(?, columns={columns},
                    auto_detect=false, header=false, delim=',', quote='"', escape='"')""", [str(safe_file)])


def check_units(db):
    db.execute("CREATE TEMP TABLE fixed_units (code VARCHAR, unit VARCHAR)")
    db.executemany("INSERT INTO fixed_units VALUES (?, ?)", FIXED_UNITS.items())
    db.execute("""CREATE TABLE lab_units AS
        SELECT s.observation_code, COALESCE(f.unit, MIN(s.unit)) AS unit
        FROM staging s LEFT JOIN fixed_units f ON s.observation_code = f.code
        WHERE s.reason IS NULL AND s.value_type = 'numeric'
        GROUP BY s.observation_code, f.unit
        HAVING f.unit IS NOT NULL OR COUNT(DISTINCT s.unit) <= 1
    """)
    db.execute("""UPDATE staging s SET reason = 'ambiguous_lab_unit'
        WHERE s.reason IS NULL AND s.value_type = 'numeric'
        AND NOT EXISTS (SELECT 1 FROM lab_units u WHERE u.observation_code = s.observation_code)""")
    db.execute("""UPDATE staging s SET reason = 'unsupported_lab_unit'
        FROM lab_units u WHERE s.reason IS NULL AND s.value_type = 'numeric'
        AND s.observation_code = u.observation_code AND s.unit IS DISTINCT FROM u.unit""")


def publish_table(db, table, count):
    if table == "observations":
        check_units(db)
    group = "patient_id" if table == "patients" else "fingerprint"
    db.execute(f"""WITH ranked AS (
            SELECT source_record, row_number() OVER w AS rn, first_value(fingerprint) OVER w AS first_fp
            FROM staging WHERE reason IS NULL WINDOW w AS (PARTITION BY {group} ORDER BY source_record)
        ) UPDATE staging s SET reason = CASE WHEN s.fingerprint = r.first_fp THEN 'duplicate_row'
                                             ELSE 'conflicting_patient_id' END
          FROM ranked r WHERE s.source_record = r.source_record AND r.rn > 1""")
    cast_columns = ", ".join(f"CAST({name} AS {dtype}) AS {name}" for name, dtype in FIELDS[table].items())
    db.execute(f"CREATE TABLE {table} AS SELECT {cast_columns} FROM staging WHERE reason IS NULL ORDER BY source_record")
    db.execute("INSERT INTO rejected_rows SELECT ?, source_record, reason FROM staging WHERE reason IS NOT NULL", [f"{table}.csv"])
    accepted = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    rejected = db.execute("SELECT COUNT(*) FROM staging WHERE reason IS NOT NULL").fetchone()[0]
    if accepted + rejected != count:
        raise IngestError(f"Row counts did not reconcile for {table}.csv.")
    db.execute("INSERT INTO file_totals VALUES (?, ?, ?, ?)", [f"{table}.csv", count, accepted, rejected])
    db.execute("DROP TABLE staging")
    return {"file": f"{table}.csv", "input": count, "accepted": accepted, "removed": rejected}


def assert_safe_paths(folder, output, key_file):
    protected = [folder / f"{table}.csv" for table in REQUIRED]
    for target in (output, key_file):
        if any(target.resolve() == source.resolve() or (target.exists() and target.samefile(source)) for source in protected):
            raise IngestError("Database and key paths must be separate from all source CSVs.")
    if output.resolve() == key_file.resolve() or (output.exists() and key_file.exists() and output.samefile(key_file)):
        raise IngestError("The database and pseudonym key require different paths.")
    if output.is_symlink() or output.with_name(output.name + ".wal").exists():
        raise IngestError("Choose a database path without a symlink or existing DuckDB WAL.")


def ingest(folder, output, key_file):
    headers = inspect_layout(folder)
    assert_safe_paths(folder, output, key_file)
    key = load_key(key_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    roster, rules, summary = {}, Counter(), []
    with tempfile.TemporaryDirectory(prefix="ingest-", dir=output.parent, ignore_cleanup_errors=True) as scratch:
        work = Path(scratch)
        database = work / "candidate.duckdb"
        safe_file = work / "normalized.csv"
        with closing(duckdb.connect(str(database), config={"temp_directory": str(work / "spill")})) as db:
            db.execute("CREATE TABLE rejected_rows (file VARCHAR, source_record BIGINT, reason_code VARCHAR)")
            db.execute("CREATE TABLE file_totals (file VARCHAR, input_rows BIGINT, accepted_rows BIGINT, removed_rows BIGINT)")
            for table, header in headers.items():
                try:
                    total = stage_file(table, folder, header, safe_file, key, roster, rules)
                except (UnicodeError, csv.Error):
                    raise IngestError(f"Malformed CSV stream in {table}.csv.") from None
                read_staged(db, table, safe_file)
                summary.append(publish_table(db, table, total))
            db.execute("CREATE TABLE normalization_totals (file VARCHAR, rule_code VARCHAR, affected_rows BIGINT)")
            if rules:
                db.executemany("INSERT INTO normalization_totals VALUES (?, ?, ?)", [(file, reason, count) for (file, reason), count in sorted(rules.items())])
            db.execute("CHECKPOINT")
        safe_file.unlink()
        assert_safe_paths(folder, output, key_file)
        os.replace(database, output)
    return summary

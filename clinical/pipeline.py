import csv
import hmac
import os
import re
import secrets
import sqlite3
import tempfile
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path


FILES = {
    "patients": ("Id", "BIRTHDATE"),
    "conditions": ("PATIENT", "START", "STOP", "CODE"),
    "medications": ("PATIENT", "START", "STOP", "CODE", "DESCRIPTION"),
    "observations": ("PATIENT", "DATE", "CODE", "VALUE", "UNITS", "TYPE"),
}
HB_A1C = "4548-4"
TYPE_2_DIABETES = "44054006"
INTEGER_CODE = re.compile(r"[0-9]{1,18}")
LOINC_CODE = re.compile(r"[0-9]{1,8}-[0-9]")
SOURCE_ONLY_MEASURES = {"QALY", "DALY", "QOLS"}
CANONICAL_LAB_UNITS = {HB_A1C: "%", "33914-3": "mL/min/{1.73_m2}", "10834-0": "g/L"}
SAFE_UNIT = re.compile(r"[a-zA-Z0-9%./^*{}()\[\]_+#\- µ°]{1,32}")
DATE_PREFIX = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
DRUG_WORDS = re.compile(r"[a-z][a-z0-9]*(?:[-'][a-z0-9]+)*")
STRENGTH = re.compile(r"\b[0-9]+(?:\.[0-9]+)?\s*(?:(?:mg|mcg|g|ml|unt|units?|meq|mmol|iu)\b|%)")
PACKAGE_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:hr|days?|hours?|ml|actuat)\b\s*")
FORM = re.compile(r"\b(?:oral|injectable|injection|tablet|capsule|solution|suspension|prefilled|extended|delayed|cream|ointment|patch|inhalation|metered|auto-injector|powder|syrup|film|gel|spray|vial)\b.*")


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE patients (
    patient TEXT PRIMARY KEY, birth_day TEXT, death_day TEXT
) WITHOUT ROWID;
CREATE TABLE conditions (
    patient TEXT NOT NULL REFERENCES patients, start_at TEXT NOT NULL,
    stop_at TEXT NOT NULL, code TEXT NOT NULL, encounter TEXT NOT NULL,
    UNIQUE (patient, start_at, stop_at, code, encounter)
);
CREATE TABLE medications (
    patient TEXT NOT NULL REFERENCES patients, start_at TEXT NOT NULL,
    stop_at TEXT NOT NULL, code TEXT NOT NULL, ingredient TEXT NOT NULL,
    encounter TEXT NOT NULL,
    UNIQUE (patient, start_at, stop_at, code, ingredient, encounter)
);
CREATE TABLE observations (
    source_row INTEGER PRIMARY KEY, patient TEXT NOT NULL REFERENCES patients,
    observed_at TEXT NOT NULL, code TEXT NOT NULL, number TEXT,
    value_kind TEXT NOT NULL, unit TEXT NOT NULL, encounter TEXT NOT NULL,
    coded_value TEXT NOT NULL, value_token TEXT NOT NULL
);
CREATE UNIQUE INDEX observation_identity ON observations (
    patient, observed_at, code, value_kind, unit, encounter, value_token
);
CREATE TABLE lab_units (code TEXT PRIMARY KEY, unit TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE rejected_rows (
    file TEXT NOT NULL, source_row INTEGER NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY (file, source_row)
) WITHOUT ROWID;
CREATE TABLE file_stats (
    file TEXT PRIMARY KEY, input_rows INTEGER NOT NULL, accepted_rows INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE rule_stats (
    file TEXT NOT NULL, reason TEXT NOT NULL, affected_rows INTEGER NOT NULL,
    PRIMARY KEY (file, reason)
) WITHOUT ROWID;
CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
"""


class RejectedRow(ValueError):
    """A data row that failed a declared normalization rule."""


def local_key(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("The local pseudonym key must contain exactly 32 bytes.")
    return key


def token(key, kind, value):
    return hmac.digest(key, f"{kind}\0{value}".encode(), "sha256").hex()


def written_datetime(value):
    if not DATE_PREFIX.fullmatch(value[:10]):
        raise RejectedRow("invalid_date")
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat()
        if value[10] not in "T ":
            raise ValueError
        return datetime.fromisoformat(value.replace("z", "Z")).isoformat()
    except ValueError:
        raise RejectedRow("invalid_date") from None


def decimal_text(value):
    if len(value) > 64 or not NUMBER.fullmatch(value):
        raise RejectedRow("invalid_numeric_value")
    try:
        number = Decimal(value)
        if abs(number.adjusted()) > 308:
            raise InvalidOperation
        with localcontext() as context:
            context.prec = 64
            return "0" if number.is_zero() else str(number.normalize())
    except InvalidOperation:
        raise RejectedRow("invalid_numeric_value") from None


def ingredient_name(description):
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", description.casefold())
    if re.search(r"\bday pack\s*$", text) and not STRENGTH.search(text):
        return ""
    ingredients = []
    for part in text.split(" / "):
        stem = FORM.sub("", STRENGTH.split(PACKAGE_PREFIX.sub("", part), maxsplit=1)[0])
        words = DRUG_WORDS.findall(stem)
        while words and words[-1] in {"hydrochloride", "hydrocholoride", "hcl", "sodium", "potassium"}:
            words.pop()
        if words:
            ingredients.append(" ".join(words))
    if "metformin" in DRUG_WORDS.findall(text) and "metformin" not in ingredients:
        ingredients.insert(0, "metformin")
    label = " / ".join(dict.fromkeys(ingredients))
    return label[:100]


def clean_unit(value):
    value = value.strip().replace("μ", "µ")
    if value.casefold() in {"%", "percent", "percentage", "pct"}:
        return "%"
    if value and not SAFE_UNIT.fullmatch(value):
        raise RejectedRow("invalid_lab_unit")
    return value


def required(row, field, reason):
    value = row.get(field, "")
    if not value:
        raise RejectedRow(reason)
    return value


def normalize(file, row, source_row, key, patients, rules):
    applied = set()

    def get_date(field, optional=False):
        value = row.get(field, "")
        if optional and not value:
            applied.add(f"optional_{field.lower()}_blank")
            return ""
        result = written_datetime(required(row, field, "missing_required_date"))
        if len(result) > 10:
            applied.add("timestamp_calendar_day_preserved")
        return result

    if file == "patients":
        raw_id = required(row, "ID", "missing_patient_id")
        birth = get_date("BIRTHDATE", optional=True)[:10]
        death = get_date("DEATHDATE", optional=True)[:10] if "DEATHDATE" in row else ""
        if birth and death and death < birth:
            raise RejectedRow("invalid_date_order")
        result = (token(key, "patient", raw_id), birth or None, death or None)
    else:
        raw_id = required(row, "PATIENT", "missing_patient_id")
        if raw_id not in patients:
            raise RejectedRow("unknown_patient")
        patient = patients[raw_id]
        raw_encounter = row.get("ENCOUNTER", "")
        encounter = token(key, "encounter", raw_encounter) if raw_encounter else ""
        code = required(row, "CODE", "missing_clinical_code")
        source_only = file == "observations" and (code in SOURCE_ONLY_MEASURES or INTEGER_CODE.fullmatch(code))
        if file == "observations" and not (LOINC_CODE.fullmatch(code) or source_only):
            raise RejectedRow("invalid_clinical_code")
        if file != "observations" and not INTEGER_CODE.fullmatch(code):
            raise RejectedRow("invalid_clinical_code")
        if source_only:
            applied.add("non_loinc_observation_preserved")
        if file in {"conditions", "medications"}:
            start, stop = get_date("START"), get_date("STOP", optional=True)
            if stop and stop[:10] < start[:10]:
                raise RejectedRow("invalid_date_order")
            if file == "conditions":
                result = (patient, start, stop, code, encounter)
            else:
                description = row.get("DESCRIPTION", "")
                ingredient = ingredient_name(description)
                if ingredient:
                    applied.add("drug_description_normalized")
                else:
                    applied.add("generic_ingredient_unknown")
                result = (patient, start, stop, code, ingredient, encounter)
        else:
            at = get_date("DATE")
            raw_value = required(row, "VALUE", "missing_lab_value")
            unit = clean_unit(row.get("UNITS", ""))
            value_type = row.get("TYPE", "").casefold()
            if unit != row.get("UNITS", ""):
                applied.add("lab_unit_alias_normalized")
            if code == HB_A1C and unit != "%":
                raise RejectedRow("unexpected_lab_unit")
            if code == HB_A1C or value_type in {"numeric", "number"}:
                number = decimal_text(raw_value)
                if code == "10834-0" and unit == "g/dL":
                    with localcontext() as context:
                        context.prec = 64
                        number = str(Decimal(number).scaleb(1).normalize())
                    unit = "g/L"
                    applied.add("lab_unit_converted")
                result = (source_row, patient, at, code, number, "numeric", unit, encounter, "", number)
            else:
                coded = raw_value if INTEGER_CODE.fullmatch(raw_value) and value_type == "coded" else ""
                if raw_value != coded:
                    applied.add("free_text_value_redacted")
                value_token = coded or token(key, "observation-value", raw_value)
                result = (source_row, patient, at, code, None, "categorical", unit, encounter, coded, value_token)
    for reason in applied:
        rules[file, reason] += 1
    return result


def ingest_file(db, base, name, key, patients, rules):
    row_count = 0
    path = base / f"{name}.csv"
    columns = FILES[name]
    inserts = {
        "patients": "INSERT OR IGNORE INTO patients VALUES (?, ?, ?)",
        "conditions": "INSERT OR IGNORE INTO conditions VALUES (?, ?, ?, ?, ?)",
        "medications": "INSERT OR IGNORE INTO medications VALUES (?, ?, ?, ?, ?, ?)",
        "observations": "INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    }
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        raw_headers = next(reader, [])
        headers = [field.strip().upper() for field in raw_headers]
        if len(set(headers)) != len(headers) or not {c.upper() for c in columns} <= set(headers):
            raise ValueError(f"Invalid or missing required columns in {name}.csv.")
        kept_headers = {c.upper() for c in columns} | {"DEATHDATE", "ENCOUNTER"}
        positions = [(idx, field) for idx, field in enumerate(headers) if field in kept_headers]
        for source_row, values in enumerate(reader, start=1):
            row_count += 1
            try:
                if len(values) != len(headers):
                    raise RejectedRow("invalid_column_count")
                row = {field: values[idx].strip() for idx, field in positions}
                normalized = normalize(name, row, source_row, key, patients, rules)
                if not db.execute(inserts[name], normalized).rowcount:
                    reason = "duplicate_row"
                    if name == "patients":
                        existing = db.execute(
                            "SELECT birth_day, death_day FROM patients WHERE patient = ?", (normalized[0],)
                        ).fetchone()
                        if existing != normalized[1:]:
                            raise RejectedRow("conflicting_patient_duplicate")
                    raise RejectedRow(reason)
                if name == "patients":
                    patients[row["ID"]] = normalized[0]
            except RejectedRow as exc:
                db.execute("INSERT INTO rejected_rows VALUES (?, ?, ?)", (name, source_row, str(exc)))
    return row_count


def enforce_lab_units(db):
    db.executescript("""
        INSERT INTO lab_units
        WITH unit_counts AS (
            SELECT code, unit, COUNT(*) AS frequency
            FROM observations WHERE value_kind = 'numeric' GROUP BY code, unit
        ), ranked AS (
            SELECT code, unit, ROW_NUMBER() OVER (
                PARTITION BY code ORDER BY (unit = ''), frequency DESC, unit
            ) AS preference FROM unit_counts
        )
        SELECT code, unit FROM ranked WHERE preference = 1;
    """)
    db.executemany("INSERT OR REPLACE INTO lab_units VALUES (?, ?)", CANONICAL_LAB_UNITS.items())
    db.executescript("""
        INSERT INTO rejected_rows
        SELECT 'observations', o.source_row, 'unexpected_lab_unit'
        FROM observations o JOIN lab_units u ON u.code = o.code
        WHERE o.value_kind = 'numeric' AND o.unit <> u.unit;
        DELETE FROM observations WHERE source_row IN (
            SELECT source_row FROM rejected_rows
            WHERE file = 'observations' AND reason = 'unexpected_lab_unit'
        );
    """)


def build(base, destination, key, dataset_kind="organizer"):
    for name in FILES:
        if not (base / f"{name}.csv").is_file():
            raise ValueError(f"Required file missing: {name}.csv.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=destination.parent, suffix=".sqlite")
    os.close(fd)
    temporary = Path(temp_name)
    try:
        db = sqlite3.connect(temporary)
        try:
            db.executescript(SCHEMA)
            rules = Counter()
            patients = {}
            totals = {name: ingest_file(db, base, name, key, patients, rules) for name in FILES}
            enforce_lab_units(db)
            db.executescript("""
                CREATE INDEX condition_code_patient ON conditions (code, patient);
                CREATE INDEX medication_code_patient ON medications (code, patient);
                CREATE INDEX medication_ingredient_patient ON medications (ingredient, patient);
                CREATE INDEX observation_code_patient ON observations (code, patient, observed_at);
            """)
            for name, total in totals.items():
                accepted = db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                rejected = db.execute("SELECT COUNT(*) FROM rejected_rows WHERE file = ?", (name,)).fetchone()[0]
                if total != accepted + rejected:
                    raise RuntimeError("File row totals did not reconcile.")
                db.execute("INSERT INTO file_stats VALUES (?, ?, ?)", (name, total, accepted))
            db.executemany("INSERT INTO rule_stats VALUES (?, ?, ?)", ((*k, v) for k, v in rules.items()))
            db.execute("INSERT INTO metadata VALUES ('dataset_kind', ?)", (dataset_kind,))
            db.commit()
        finally:
            db.close()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

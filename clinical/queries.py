import sqlite3
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from .pipeline import HB_A1C, INTEGER_CODE, LOINC_CODE, TYPE_2_DIABETES, RejectedRow, decimal_text


MIN_RELEASE = 10
ALLOWED_COMPARISONS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "="}
CRITERIA = {"diagnosis_code", "drug_code", "lab_code", "operator", "threshold"}


class InvalidFilter(ValueError):
    """An input outside the allowed aggregate query filters."""


def adult_on(birth_day, event_day):
    if not birth_day or not event_day:
        return 0
    birth = date.fromisoformat(birth_day)
    event = date.fromisoformat(event_day)
    age = event.year - birth.year - ((event.month, event.day) < (birth.month, birth.day))
    return int(age >= 18)


def decimal_compare(left, right):
    a, b = Decimal(left), Decimal(right)
    return (a > b) - (a < b)


@contextmanager
def open_store(path):
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only = ON")
        db.create_function("adult_on", 2, adult_on, deterministic=True)
        db.create_function("decimal_compare", 2, decimal_compare, deterministic=True)
        yield db
    finally:
        db.close()


def result_for(count):
    if count < MIN_RELEASE:
        return {"status": "suppressed", "count": None, "minimum": MIN_RELEASE}
    return {"status": "released", "count": count, "minimum": MIN_RELEASE}


def study_count(db):
    return db.execute("""
        WITH first_metformin AS (
            SELECT patient, MIN(substr(start_at, 1, 10)) AS start_day
            FROM medications
            WHERE instr(' / ' || ingredient || ' / ', ' / metformin / ') > 0
            GROUP BY patient
        )
        SELECT COUNT(*)
        FROM first_metformin m JOIN patients p ON p.patient = m.patient
        WHERE adult_on(p.birth_day, m.start_day) = 1
          AND EXISTS (SELECT 1 FROM conditions d WHERE d.patient = m.patient AND d.code = ?)
          AND EXISTS (
              SELECT 1 FROM observations o WHERE o.patient = m.patient AND o.code = ?
                  AND o.unit = '%' AND o.number IS NOT NULL
                  AND substr(o.observed_at, 1, 10) > m.start_day
                  AND decimal_compare(o.number, '5.7') > 0
          )
    """, (TYPE_2_DIABETES, HB_A1C)).fetchone()[0]


def reference_study_count(db):
    """Cross-check the SQL with date, age and cohort logic implemented in Python."""
    diagnosed = {row[0] for row in db.execute("SELECT patient FROM conditions WHERE code = ?", (TYPE_2_DIABETES,))}
    births = {row[0]: date.fromisoformat(row[1]) for row in db.execute(
        "SELECT patient, birth_day FROM patients WHERE birth_day IS NOT NULL"
    ) if row[0] in diagnosed}
    first = {}
    for patient, at, ingredient in db.execute("SELECT patient, start_at, ingredient FROM medications"):
        if patient in births and "metformin" in ingredient.split(" / "):
            day = date.fromisoformat(at[:10])
            first[patient] = min(first.get(patient, day), day)
    adults = {}
    for patient, day in first.items():
        birth = births[patient]
        try:
            birthday = birth.replace(year=birth.year + 18)
        except ValueError:
            if birth.year > 9981:
                continue
            birthday = date(birth.year + 18, 3, 1)
        if day >= birthday:
            adults[patient] = day
    matched = set()
    for patient, at, value in db.execute(
        "SELECT patient, observed_at, number FROM observations WHERE code = ? AND unit = '%' AND number IS NOT NULL",
        (HB_A1C,),
    ):
        if patient in adults and date.fromisoformat(at[:10]) > adults[patient] and Decimal(value) > Decimal("5.7"):
            matched.add(patient)
    return len(matched)


def validate_filters(filters):
    if not isinstance(filters, dict) or not filters or filters.keys() - CRITERIA:
        raise InvalidFilter("Choose a diagnosis, drug, or lab filter from the supported fields.")
    if any(not isinstance(value, str) for value in filters.values()):
        raise InvalidFilter("Filter values must be text.")
    for field in ("diagnosis_code", "drug_code"):
        if field in filters and not INTEGER_CODE.fullmatch(filters[field]):
            raise InvalidFilter("Enter a valid SNOMED or RxNorm code.")
    lab = {"lab_code", "operator", "threshold"} & filters.keys()
    if lab:
        if len(lab) != 3 or not LOINC_CODE.fullmatch(filters["lab_code"]):
            raise InvalidFilter("Enter a LOINC code, comparison, and numeric value.")
        if filters["operator"] not in ALLOWED_COMPARISONS:
            raise InvalidFilter("Choose a supported comparison.")
        try:
            return {**filters, "threshold": decimal_text(filters["threshold"])}
        except RejectedRow:
            raise InvalidFilter("Enter a finite numeric lab value.") from None
    return filters


def cohort_result(db, filters):
    values = validate_filters(filters)
    clauses, parameters = [], []
    if "diagnosis_code" in values:
        clauses.append("EXISTS (SELECT 1 FROM conditions d WHERE d.patient = p.patient AND d.code = ?)")
        parameters.append(values["diagnosis_code"])
    if "drug_code" in values:
        clauses.append("EXISTS (SELECT 1 FROM medications m WHERE m.patient = p.patient AND m.code = ?)")
        parameters.append(values["drug_code"])
    unit = None
    if "lab_code" in values:
        code = values["lab_code"]
        unit_row = db.execute("SELECT unit FROM lab_units WHERE code = ?", (code,)).fetchone()
        unit = (unit_row[0] or None) if unit_row else None
        operator = ALLOWED_COMPARISONS[values["operator"]]
        clauses.append(f"""
            EXISTS (SELECT 1 FROM observations o WHERE o.patient = p.patient AND o.code = ?
                AND o.number IS NOT NULL AND decimal_compare(o.number, ?) {operator} 0)
        """)
        parameters.extend((code, values["threshold"]))
    sql = "SELECT COUNT(*) FROM patients p WHERE " + " AND ".join(clauses)
    result = result_for(db.execute(sql, parameters).fetchone()[0])
    if result["status"] == "released" and unit:
        result["unit"] = unit
    return result


def store_info(db):
    return {"dataset": db.execute("SELECT value FROM metadata WHERE name = 'dataset_kind'").fetchone()[0]}


def quality_report(db):
    files = []
    for row in db.execute("""
        SELECT * FROM file_stats ORDER BY CASE file
            WHEN 'patients' THEN 1 WHEN 'conditions' THEN 2 WHEN 'medications' THEN 3 ELSE 4 END
    """):
        rejected = row["input_rows"] - row["accepted_rows"]
        files.append({
            "file": f"{row['file']}.csv",
            "input": public_stat(row["file"], row["input_rows"]),
            "accepted": public_stat(row["file"], row["accepted_rows"]),
            "rejected": public_stat(row["file"], rejected),
        })
    rejected = [{"file": f"{row[0]}.csv", "reason": row[1], "rows": public_stat(row[0], row[2])} for row in db.execute("""
        SELECT file, reason, COUNT(*) FROM rejected_rows GROUP BY file, reason ORDER BY file, reason
    """)]
    normalized = [{"file": f"{row[0]}.csv", "reason": row[1], "rows": public_stat(row[0], row[2])} for row in db.execute("""
        SELECT file, reason, affected_rows FROM rule_stats ORDER BY file, reason
    """)]
    return {"files": files, "rejections": rejected, "normalizations": normalized}


def public_stat(file, count):
    return result_for(count)["count"] if file == "patients" else count

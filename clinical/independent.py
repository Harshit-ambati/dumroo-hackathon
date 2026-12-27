import csv
import re
from datetime import date
from decimal import Decimal, InvalidOperation


def source_rows(folder, filename):
    with (folder / filename).open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            yield {str(name).strip().upper(): (value or "").strip() for name, value in row.items() if name is not None}


def source_day(raw):
    if not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:$|[ T])", raw):
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def raw_study_count(folder, metformin_codes):
    """Check the cohort directly against source CSVs using profiled RxNorm codes."""
    births = {}
    for row in source_rows(folder, "patients.csv"):
        birth = source_day(row["BIRTHDATE"])
        death = source_day(row.get("DEATHDATE", ""))
        if row["ID"] and birth and (not death or death >= birth):
            births.setdefault(row["ID"], birth)
    diabetes = set()
    for row in source_rows(folder, "conditions.csv"):
        day = source_day(row["START"])
        stop = source_day(row["STOP"])
        if row["CODE"] == "44054006" and day and (not row["STOP"] or (stop and stop >= day)):
            diabetes.add(row["PATIENT"])
    earliest = {}
    for row in source_rows(folder, "medications.csv"):
        patient = row["PATIENT"]
        if row["CODE"] not in metformin_codes or patient not in diabetes or patient not in births:
            continue
        day = source_day(row["START"])
        stop = source_day(row["STOP"])
        if day and (not row["STOP"] or (stop and stop >= day)):
            earliest[patient] = min(day, earliest.get(patient, day))
    adults = {}
    for patient, day in earliest.items():
        birth = births[patient]
        if (day.year - birth.year, day.month, day.day) >= (18, birth.month, birth.day):
            adults[patient] = day
    qualified = set()
    for row in source_rows(folder, "observations.csv"):
        patient = row["PATIENT"]
        if patient in qualified or patient not in adults or row["CODE"] != "4548-4":
            continue
        day = source_day(row["DATE"])
        if not day or day <= adults[patient] or row["UNITS"].casefold() not in {"%", "percent", "percentage", "pct"}:
            continue
        try:
            value = Decimal(row["VALUE"])
            if value.is_finite() and value > Decimal("5.7"):
                qualified.add(patient)
        except InvalidOperation:
            continue
    return len(qualified)

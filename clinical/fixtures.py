import csv


def write_fixture(folder, include_bad_inputs=True):
    """Generate a small, labeled dataset with a hand-counted study result of 12."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = {name: folder / f"{name}.csv" for name in ("patients", "conditions", "medications", "observations")}
    if any(path.exists() for path in paths.values()):
        raise ValueError("Choose an empty folder for sample data.")
    patients, conditions, medications, labs = [], [], [], []
    start = "2024-01-01T23:05:00-08:00"
    for ordinal in range(1, 21):
        patient = f"fixture-patient-{ordinal:02}"
        encounter = f"fixture-visit-{ordinal:02}"
        birth = {12: "2006-01-01", 15: "2007-01-01", 20: ""}.get(ordinal, "1984-06-20")
        patients.append((patient, birth, "", f"PrivateSample{ordinal}", "DoNotExport", f"Secret Avenue {ordinal}"))
        diagnosis = "22298006" if ordinal == 17 else "44054006"
        diagnosis_day = "2024-03-02" if ordinal == 12 else "2023-05-22"
        conditions.append((diagnosis_day, "", patient, encounter, diagnosis, "Fixture diagnosis"))
        drug = ("860975", "metFORMIN hydrochloride 500 MG Oral Tablet [Example Brand]")
        if ordinal == 18:
            drug = ("860111", "Acetaminophen 325 MG Oral Tablet")
        medications.append((start, "", patient, encounter, *drug))
        if ordinal in {1, 15}:
            medications.append(("2025-01-02", "", patient, encounter, *drug))
        lab_day = {13: "2024-01-01T23:55:00-08:00", 16: "2023-12-31", 15: "2025-01-03"}.get(ordinal, "2024-01-03T01:00:00+09:00")
        value = "5.7" if ordinal == 14 else "6.2"
        if ordinal != 19:
            lab = (lab_day, patient, encounter, "4548-4", "Hemoglobin A1c", value, "%", "numeric")
            labs.append(lab)
            if ordinal == 1:
                labs.extend((lab, ("2024-02-10", patient, encounter, "4548-4", "Hemoglobin A1c", "6.7", "percent", "numeric")))
        if ordinal <= 9:
            conditions.append(("2022-04-21", "", patient, encounter, "195967001", "Fixture asthma"))
        if ordinal <= 10:
            conditions.append(("2022-04-21", "", patient, encounter, "38341003", "Fixture hypertension"))
    if include_bad_inputs:
        labs.extend([
            ("2024-02-03", "fixture-patient-19", "", "4548-4", "HbA1c", "120", "mg/dL", "numeric"),
            ("2024-31-30", "fixture-patient-14", "", "4548-4", "HbA1c", "8.2", "%", "numeric"),
            ("2024-02-10", "fixture-unknown", "", "4548-4", "HbA1c", "9.4", "%", "numeric"),
        ])
    labs.extend([
        ("2024-02-06", "fixture-patient-01", "", "QALY", "Derived score", "1", "a", "numeric"),
        ("2024-02-07", "fixture-patient-01", "", "10834-0", "Fixture concentration", "5.2", "g/dL", "numeric"),
        ("2024-02-08", "fixture-patient-01", "", "85352-3", "Fixture measure", "2", "{#}", "numeric"),
    ])
    headings = {
        "patients": ("Id", "BIRTHDATE", "DEATHDATE", "FIRST", "LAST", "ADDRESS"),
        "conditions": ("START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"),
        "medications": ("START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"),
        "observations": ("DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"),
    }
    data = {"patients": patients, "conditions": conditions, "medications": medications, "observations": labs}
    for name, path in paths.items():
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(headings[name])
            writer.writerows(data[name])

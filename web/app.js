const number = new Intl.NumberFormat("en-US");
const viewLinks = [...document.querySelectorAll("[data-view]")];
const views = [...document.querySelectorAll(".view")];
const reasonLabels = {
  duplicate_row: "Duplicate record",
  conflicting_patient_duplicate: "Conflicting repeat patient",
  invalid_date: "Impossible or malformed date",
  invalid_date_order: "Stop date precedes start date",
  invalid_lab_unit: "Invalid laboratory unit format",
  unexpected_lab_unit: "Unexpected laboratory unit",
  unknown_patient: "Patient missing from source roster",
  invalid_column_count: "Unexpected number of columns",
  missing_patient_id: "Missing patient ID",
  missing_required_date: "Missing required date",
  missing_clinical_code: "Missing clinical code",
  invalid_clinical_code: "Invalid clinical code format",
  missing_lab_value: "Missing laboratory value",
  invalid_numeric_value: "Invalid numeric laboratory value",
  optional_birthdate_blank: "Blank birth date retained as missing",
  optional_deathdate_blank: "Blank death date retained as missing",
  optional_stop_blank: "Blank stop date retained as missing",
  timestamp_calendar_day_preserved: "Written calendar day preserved",
  drug_description_normalized: "Generic drug name derived",
  generic_ingredient_unknown: "Generic name unavailable",
  lab_unit_alias_normalized: "Equivalent lab unit label normalized",
  lab_unit_converted: "Numeric value converted to canonical unit",
  free_text_value_redacted: "Observation text redacted",
  non_loinc_observation_preserved: "Source-specific observation code preserved",
};

let dataset;
let cohortRequest = 0;

function element(id) {
  return document.getElementById(id);
}

function formatted(value) {
  return value === null ? "Suppressed" : number.format(value);
}

function newText(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, body) {
  const options = body ? {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  } : {};
  const response = await fetch(`/api/${path}`, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function selectView(focusHeading = false) {
  const requested = location.hash.slice(1);
  const activeLink = viewLinks.find((link) => link.dataset.view === requested) || viewLinks[0];
  const activeView = `${activeLink.dataset.view}-view`;
  for (const view of views) view.hidden = view.id !== activeView;
  for (const link of viewLinks) {
    if (link === activeLink) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  element("breadcrumb").textContent = activeLink.textContent.trim().replace(/^\S+\s+/, "");
  if (focusHeading) element(activeView).querySelector("h1").focus();
}

async function loadStatus() {
  const status = element("dataset-status");
  try {
    ({ dataset } = await api("status"));
    status.dataset.state = dataset;
    element("dataset-label").textContent = dataset === "sample" ? "Synthetic demo data" : "Organizer dataset";
  } catch {
    status.dataset.state = "missing";
    element("dataset-label").textContent = "Dataset unavailable";
  }
}

async function runStudy() {
  const button = element("run-study");
  button.disabled = true;
  element("study-count").textContent = "…";
  element("study-result-note").textContent = "Running the study";
  try {
    const result = await api("study");
    element("study-count").textContent = result.count === null ? "—" : formatted(result.count);
    element("study-result-note").textContent = result.count === null ? "Suppressed · fewer than 10 patients" : "Distinct patients meeting every criterion";
  } catch (error) {
    element("study-count").textContent = "—";
    element("study-result-note").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function table(container, columns, rows) {
  if (rows.length === 0) {
    container.replaceChildren(newText("p", "No rows reported.", "muted"));
    return;
  }
  const node = document.createElement("table");
  const heading = node.createTHead().insertRow();
  columns.forEach((column) => {
    const cell = newText("th", column.label, column.numeric ? "number" : "");
    cell.scope = "col";
    heading.append(cell);
  });
  const body = node.createTBody();
  for (const item of rows) {
    const row = body.insertRow();
    columns.forEach((column, index) => {
      const value = item[column.key];
      const text = column.numeric ? formatted(value) : (reasonLabels[value] || value);
      const cell = newText(index === 0 ? "th" : "td", text, column.numeric ? "number" : "");
      if (index === 0) cell.scope = "row";
      row.append(cell);
    });
  }
  container.replaceChildren(node);
}

function showQuality(report) {
  const totals = element("overview-totals");
  totals.replaceChildren();
  for (const [field, label] of [["input", "Source rows"], ["accepted", "Accepted rows"]]) {
    const total = report.files.some((file) => file[field] === null) ? null : report.files.reduce((sum, file) => sum + file[field], 0);
    const item = document.createElement("div");
    item.append(newText("strong", formatted(total)), newText("span", label));
    totals.append(item);
  }
  const overview = element("overview-files");
  overview.replaceChildren();
  for (const file of report.files) {
    const item = newText("li", file.file);
    item.append(newText("strong", formatted(file.accepted)));
    overview.append(item);
  }
  const fileColumns = [
    { key: "file", label: "Source file" }, { key: "input", label: "Source rows", numeric: true },
    { key: "accepted", label: "Accepted", numeric: true }, { key: "rejected", label: "Removed", numeric: true },
  ];
  const ruleColumns = [
    { key: "file", label: "Source file" }, { key: "reason", label: "Rule" }, { key: "rows", label: "Rows", numeric: true },
  ];
  table(element("quality-files"), fileColumns, report.files);
  table(element("quality-rejections"), ruleColumns, report.rejections);
  table(element("quality-rules"), ruleColumns, report.normalizations);
}

async function loadQuality() {
  try {
    showQuality(await api("quality"));
  } catch (error) {
    for (const id of ["overview-totals", "quality-files", "quality-rejections", "quality-rules"]) {
      element(id).replaceChildren(newText("p", error.message, "muted"));
    }
  }
}

function cohortMessage(state, heading, note) {
  element("cohort-count").dataset.state = state;
  element("cohort-count").textContent = heading;
  element("cohort-label").textContent = note;
}

const cohortForm = element("cohort-form");
cohortForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(cohortForm));
  const values = {};
  for (const field of ["diagnosis_code", "drug_code", "lab_code", "threshold"]) {
    const value = fields[field].trim();
    if (value) values[field] = value;
  }
  if (values.lab_code || values.threshold) values.operator = fields.operator;
  const request = ++cohortRequest;
  const button = cohortForm.querySelector("[type=submit]");
  button.disabled = true;
  cohortMessage("working", "…", "Running the cohort count.");
  try {
    const result = await api("cohorts", values);
    if (request !== cohortRequest) return;
    if (result.status === "suppressed") {
      cohortMessage("suppressed", "Suppressed", "This cohort falls below the minimum release size of 10.");
    } else {
      const unit = result.unit ? ` · Lab unit: ${result.unit}` : "";
      cohortMessage("released", formatted(result.count), `Distinct matching patients${unit}`);
    }
  } catch (error) {
    if (request === cohortRequest) cohortMessage("error", "—", error.message);
  } finally {
    if (request === cohortRequest) button.disabled = false;
  }
});

cohortForm.addEventListener("reset", () => {
  cohortRequest += 1;
  cohortForm.querySelector("[type=submit]").disabled = false;
  cohortMessage("idle", "—", "Select filters and run a count.");
});

element("run-privacy").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const output = element("privacy-result");
  button.disabled = true;
  output.textContent = "Checking the release rule…";
  try {
    const diagnosisCode = dataset === "sample" ? "22298006" : "999999999999999999";
    const result = await api("cohorts", { diagnosis_code: diagnosisCode });
    output.textContent = result.status === "suppressed"
      ? "Suppressed. The response contains a release threshold and no patient count."
      : "This filter met the minimum release size.";
  } catch (error) {
    output.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

element("run-eval").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const summary = element("eval-result");
  const cases = element("eval-cases");
  button.disabled = true;
  cases.hidden = true;
  summary.textContent = "Running isolated evaluations…";
  try {
    const result = await api("evaluations");
    const passed = result.checks.filter((item) => item.passed).length;
    summary.textContent = `${passed} of ${result.checks.length} checks passed.`;
    cases.replaceChildren();
    for (const item of result.checks) {
      const row = document.createElement("li");
      const description = document.createElement("div");
      description.append(newText("strong", item.name), newText("span", item.outcome));
      row.append(description, newText("span", item.passed ? "Passed" : "Failed", item.passed ? "pass" : "fail"));
      cases.append(row);
    }
    cases.hidden = false;
  } catch (error) {
    summary.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

window.addEventListener("hashchange", () => selectView(true));
element("run-study").addEventListener("click", runStudy);
selectView();
loadStatus();
loadQuality();
runStudy();

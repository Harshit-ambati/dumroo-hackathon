"""Local read-only aggregate API for the cleaned DuckDB store."""

import argparse
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

import duckdb
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

from .cohort import VerificationError, release_count, verified_study
from .normalization import SAFE_UNITS


ClinicalCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,18}$", max_length=18)]
LoincCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,8}-[0-9]$", max_length=10)]
Threshold = Annotated[str, StringConstraints(pattern=r"^[+-]?[0-9]{1,18}(\.[0-9]{1,20})?$", max_length=40)]
OPERATORS = {"gt": ">", "gte": ">=", "eq": "=", "lte": "<=", "lt": "<"}
INVALID_FILTER = "Use only the documented clinical filters and values."


class LabFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    code: LoincCode
    unit: str | None
    operator: Literal["gt", "gte", "eq", "lte", "lt"]
    threshold: Threshold

    @field_validator("unit")
    @classmethod
    def validate_unit(cls, value):
        if value is not None and (not value or value not in SAFE_UNITS):
            raise ValueError("Unsupported unit label.")
        return value


class CohortFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    diagnosis_code: ClinicalCode | None = None
    drug_code: ClinicalCode | None = None
    lab: LabFilter | None = None

    @model_validator(mode="after")
    def require_filter(self):
        if self.diagnosis_code is None and self.drug_code is None and self.lab is None:
            raise ValueError("At least one clinical filter is required.")
        return self


def count_filtered(db, filters):
    clauses, parameters = [], []
    if filters.diagnosis_code is not None:
        clauses.append("EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = p.patient_id AND c.diagnosis_code = ?)")
        parameters.append(filters.diagnosis_code)
    if filters.drug_code is not None:
        clauses.append("EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = p.patient_id AND m.drug_code = ?)")
        parameters.append(filters.drug_code)
    if filters.lab is not None:
        lab = filters.lab
        operator = OPERATORS[lab.operator]
        clauses.append(f"""EXISTS (SELECT 1 FROM observations o WHERE o.patient_id = p.patient_id
            AND o.observation_code = ? AND o.unit IS NOT DISTINCT FROM ?
            AND o.numeric_value {operator} CAST(? AS DECIMAL(38,20)))""")
        parameters.extend((lab.code, lab.unit, lab.threshold))
    count = db.execute("SELECT COUNT(*) FROM patients p WHERE " + " AND ".join(clauses), parameters).fetchone()[0]
    return release_count(count)


def reject_query_string(request: Request):
    if request.url.query:
        raise HTTPException(status_code=422, detail=INVALID_FILTER)


def create_app(database: Path):
    app = FastAPI(title="Clinical aggregate API", docs_url=None, redoc_url=None, openapi_url=None,
                  redirect_slashes=False, dependencies=[Depends(reject_query_string)])

    @app.middleware("http")
    async def prevent_caching(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse(status_code=422, content={"detail": INVALID_FILTER})

    def query(operation, *args):
        try:
            with closing(duckdb.connect(str(database), read_only=True)) as db:
                return operation(db, *args)
        except VerificationError:
            raise HTTPException(status_code=503, detail="Study verification failed.") from None
        except (OSError, duckdb.Error):
            raise HTTPException(status_code=503, detail="The cohort store is unavailable.") from None

    @app.get("/v1/study")
    def official_study():
        return query(verified_study)

    @app.post("/v1/cohorts/count")
    def filter_count(filters: CohortFilters):
        return query(count_filtered, filters)

    return app


def main():
    parser = argparse.ArgumentParser(description="Serve the clinical aggregate API on localhost.")
    parser.add_argument("--db", required=True, type=Path, help="Cleaned DuckDB database")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not args.db.is_file():
        parser.exit(1, "The cleaned database is unavailable.\n")
    uvicorn.run(create_app(args.db), host="127.0.0.1", port=args.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()

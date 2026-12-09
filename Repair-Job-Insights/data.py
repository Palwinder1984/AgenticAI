"""Read and validate the sample or an uploaded repair job CSV."""

import csv
from io import StringIO
from pathlib import Path

import pandas as pd

SAMPLE = Path(__file__).with_name("sample_repair_jobs.csv")
COLUMNS = (
    "job_id", "received_date", "completed_date", "status", "job_type",
    "device_brand", "technician", "channel", "suburb", "invoice_amount_aud",
    "warranty_claim", "customer_rating",
)
STATUSES = ("Completed", "Awaiting parts", "Cancelled")


class CSVError(ValueError):
    """Validation error suitable for displaying in the dashboard."""


def load_jobs(content: bytes) -> pd.DataFrame:
    try:
        reader = csv.reader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = [value.strip() for value in next(reader, [])]
        if len(header) != len(set(header)):
            raise CSVError("Column names must be unique.")
        missing = sorted(set(COLUMNS) - set(header))
        if missing:
            raise CSVError(f"Missing required columns: {', '.join(missing)}.")
        rows, line_numbers = [], []
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise CSVError(f"Line {reader.line_num} has the wrong number of fields.")
            rows.append(row)
            line_numbers.append(reader.line_num)
    except UnicodeDecodeError as exc:
        raise CSVError("Save the CSV with UTF-8 encoding and try again.") from exc
    except csv.Error as exc:
        raise CSVError(f"Invalid CSV near line {reader.line_num}. Check commas and quotes.") from exc
    if not rows:
        raise CSVError("The CSV must contain at least one job.")

    jobs = pd.DataFrame(rows, columns=header, index=line_numbers).loc[:, list(COLUMNS)]
    jobs = jobs.apply(lambda column: column.str.strip())

    def require(valid: pd.Series, message: str) -> None:
        invalid = valid.index[~valid]
        if len(invalid):
            raise CSVError(f"Line {invalid[0]}: {message}")

    for column in ("job_id", "job_type", "technician", "channel", "suburb"):
        require(jobs[column].ne(""), f"{column} is required.")
    require(~jobs["job_id"].duplicated(), "job_id must be unique.")
    require(jobs["status"].isin(STATUSES), "status must be Completed, Awaiting parts or Cancelled.")
    completed = jobs["status"].eq("Completed")

    for column in ("received_date", "completed_date"):
        raw = jobs[column]
        parsed = pd.to_datetime(raw, format="%Y-%m-%d", errors="coerce")
        valid = raw.str.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}") & parsed.notna()
        message = f"{column} must be a valid YYYY-MM-DD date."
        if column == "completed_date":
            valid |= ~completed & raw.eq("")
            message = "completed_date must be a valid YYYY-MM-DD date for completed jobs or when supplied."
        require(valid, message)
        jobs[column] = parsed
    days = (jobs["completed_date"] - jobs["received_date"]).dt.days
    require(~completed | days.ge(0), "completed_date cannot precede received_date for a completed job.")

    amounts = pd.to_numeric(jobs["invoice_amount_aud"], errors="coerce")
    require(amounts.abs().lt(float("inf")), "invoice_amount_aud must be a finite number without currency symbols.")
    jobs["invoice_amount_aud"] = amounts
    raw_ratings = jobs["customer_rating"]
    ratings = pd.to_numeric(raw_ratings, errors="coerce")
    require(raw_ratings.eq("") | ratings.isin(range(1, 6)), "customer_rating must be blank or a whole number from 1 to 5.")
    jobs["customer_rating"] = ratings
    jobs["turnaround_days"] = days.where(completed).astype("Int64")
    return jobs.reset_index(drop=True)

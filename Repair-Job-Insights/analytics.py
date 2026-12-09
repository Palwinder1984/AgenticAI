"""Filter jobs and calculate the dashboard's metrics."""

from datetime import date

import pandas as pd


def filter_jobs(jobs: pd.DataFrame, start: date, end: date,
                job_types: list[str], technicians: list[str]) -> pd.DataFrame:
    selected = jobs["received_date"].between(pd.Timestamp(start), pd.Timestamp(end))
    if job_types:
        selected &= jobs["job_type"].isin(job_types)
    if technicians:
        selected &= jobs["technician"].isin(technicians)
    return jobs.loc[selected]


def completed_jobs(jobs: pd.DataFrame) -> pd.DataFrame:
    return jobs.loc[jobs["status"].eq("Completed")]


def kpis(jobs: pd.DataFrame) -> dict:
    completed = completed_jobs(jobs)
    open_jobs = jobs.loc[jobs["status"].eq("Awaiting parts")]
    return {
        "total": len(jobs),
        "completed": len(completed),
        "open": len(open_jobs),
        "turnaround": completed["turnaround_days"].mean(),
        "revenue": completed["invoice_amount_aud"].sum(),
        "rating": jobs["customer_rating"].mean(),
        "wip": open_jobs["invoice_amount_aud"].sum(),
    }


def turnaround_by(completed: pd.DataFrame, group: str) -> pd.DataFrame:
    return (
        completed.groupby(group, as_index=False)
        .agg(average_days=("turnaround_days", "mean"),
             median_days=("turnaround_days", "median"),
             jobs=("turnaround_days", "size"))
        .sort_values("average_days", ascending=False)
    )


def slow_jobs(completed: pd.DataFrame) -> pd.DataFrame:
    return completed.loc[completed["turnaround_days"].gt(7)].sort_values(
        ["turnaround_days", "job_id"], ascending=[False, True]
    )


def revenue_by(completed: pd.DataFrame, group: str) -> pd.DataFrame:
    return (completed.groupby(group, as_index=False)["invoice_amount_aud"]
            .sum().sort_values("invoice_amount_aud", ascending=False))


def jobs_by_month(jobs: pd.DataFrame) -> pd.DataFrame:
    return jobs.resample("MS", on="received_date").size().rename("jobs").rename_axis("month").reset_index()


def revenue_by_month(completed: pd.DataFrame) -> pd.DataFrame:
    return (completed.resample("MS", on="completed_date")["invoice_amount_aud"]
            .sum().rename_axis("month").reset_index())


def rating_distribution(rated: pd.DataFrame) -> pd.DataFrame:
    return (rated["customer_rating"].value_counts().reindex(range(1, 6), fill_value=0)
            .rename("jobs").rename_axis("customer_rating").reset_index())


def ratings_by_technician(rated: pd.DataFrame) -> pd.DataFrame:
    return (
        rated.groupby("technician", as_index=False)
        .agg(average_rating=("customer_rating", "mean"), ratings=("customer_rating", "size"))
        .sort_values("average_rating", ascending=False)
    )

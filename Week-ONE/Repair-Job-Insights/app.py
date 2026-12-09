"""Streamlit entry point for Repair Job Insights."""

from hashlib import sha256
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import analytics as stats
from data import CSVError, SAMPLE, load_jobs

STYLES = Path(__file__).with_name("assets") / "dashboard.css"
TEAL = "#087F75"
BLUE = "#25638A"

LABELS = {
    "month": "Month",
    "jobs": "Jobs",
    "job_type": "Job type",
    "technician": "Technician",
    "channel": "Channel",
    "suburb": "Suburb",
    "invoice_amount_aud": "Revenue (AUD)",
    "customer_rating": "Rating",
    "average_rating": "Average rating",
    "turnaround_days": "Turnaround (days)",
}


def aud(amount: float) -> str:
    return f"A${amount:,.2f}"


def average(value: float, unit: str) -> str:
    return "—" if pd.isna(value) else f"{value:.2f}{unit}"


def show_chart(container, figure: go.Figure, key: str, height: int = 310) -> None:
    figure.update_layout(
        height=height,
        margin=dict(l=12, r=18, t=12, b=12),
        hoverlabel=dict(font_size=13),
    )
    figure.update_xaxes(automargin=True)
    figure.update_yaxes(automargin=True)
    container.plotly_chart(
        figure, key=key, width="stretch",
        config={"displayModeBar": False, "scrollZoom": False},
    )


def overview(jobs: pd.DataFrame) -> None:
    metrics = stats.kpis(jobs)
    cards = [
        ("Total jobs", f"{metrics['total']:,}"),
        ("Completed", f"{metrics['completed']:,}"),
        ("Open", f"{metrics['open']:,}"),
        ("Avg turnaround", average(metrics["turnaround"], " days")),
        ("Total revenue (AUD)", aud(metrics["revenue"])),
        ("Avg rating", average(metrics["rating"], " / 5")),
    ]
    with st.container(key="kpi_grid"):
        for column, (label, value) in zip(st.columns(6), cards):
            column.metric(label, value, border=True)
    with st.container(key="wip_strip"):
        st.caption(f"Work in progress (AUD) · **{aud(metrics['wip'])}**")
    panel = st.container(border=True)
    panel.subheader("Jobs by received month")
    if jobs.empty:
        panel.info("No jobs match these filters.")
        return
    chart = px.line(stats.jobs_by_month(jobs), x="month", y="jobs", markers=True,
                    labels=LABELS, color_discrete_sequence=[TEAL])
    chart.update_xaxes(tickformat="%b %Y", nticks=6, title=None)
    chart.update_yaxes(rangemode="tozero", tickformat="d")
    chart.update_traces(line_width=3, marker_size=7, fill="tozeroy", fillcolor="rgba(8,127,117,0.09)")
    show_chart(panel, chart, "jobs_month")


def turnaround(completed: pd.DataFrame) -> None:
    if completed.empty:
        st.info("No completed jobs match these filters.")
        return
    pair = st.container(key="turnaround_pair")
    for column, group in zip(pair.columns(2), ("job_type", "technician")):
        panel = column.container(border=True)
        panel.subheader(f"Turnaround by {LABELS[group].lower()}")
        panel.dataframe(stats.turnaround_by(completed, group), hide_index=True, width="stretch", column_config={
            group: LABELS[group],
            "average_days": st.column_config.NumberColumn("Avg days", format="%.2f"),
            "median_days": st.column_config.NumberColumn("Median days", format="%.1f"),
            "jobs": "Completed jobs",
        })
    panel = st.container(border=True)
    panel.subheader("Completed jobs over 7 days")
    slow = stats.slow_jobs(completed)
    if slow.empty:
        panel.info("No completed jobs took more than 7 days.")
        return
    panel.dataframe(slow[["job_id", "job_type", "technician", "received_date",
                         "completed_date", "turnaround_days"]], hide_index=True, width="stretch", column_config={
        **LABELS,
        "job_id": "Job ID",
        "received_date": st.column_config.DateColumn("Received", format="YYYY-MM-DD"),
        "completed_date": st.column_config.DateColumn("Completed", format="YYYY-MM-DD"),
    })


def revenue(completed: pd.DataFrame) -> None:
    if completed.empty:
        st.info("No completed jobs match these filters.")
        return
    panel = st.container(border=True)
    panel.subheader("Revenue by completion month")
    panel.caption("Completed invoices for jobs received in the selected date range.")
    trend = px.line(stats.revenue_by_month(completed), x="month", y="invoice_amount_aud",
                    markers=True, labels=LABELS, color_discrete_sequence=[TEAL])
    trend.update_xaxes(tickformat="%b %Y", nticks=6, title=None)
    trend.update_yaxes(tickprefix="A$", separatethousands=True)
    trend.update_traces(line_width=3, marker_size=7)
    show_chart(panel, trend, "revenue_month")
    for group in ("job_type", "channel", "suburb"):
        panel = st.container(border=True)
        panel.subheader(f"Revenue by {LABELS[group].lower()}")
        breakdown = stats.revenue_by(completed, group)
        figure = px.bar(breakdown, x="invoice_amount_aud", y=group,
                        orientation="h", labels=LABELS, color_discrete_sequence=[BLUE])
        figure.update_yaxes(autorange="reversed", title=None)
        figure.update_xaxes(tickprefix="A$", separatethousands=True, nticks=5)
        figure.update_layout(barcornerradius=5)
        show_chart(panel, figure, f"revenue_{group}", height=max(245, 95 + 29 * len(breakdown)))


def satisfaction(jobs: pd.DataFrame, completed: pd.DataFrame) -> None:
    rated = jobs.dropna(subset=["customer_rating"])
    if rated.empty:
        st.info("No customer ratings match these filters.")
        return
    pair = st.container(key="rating_pair")
    distribution, technicians = [column.container(border=True) for column in pair.columns(2)]
    distribution.subheader("Rating distribution")
    chart = px.bar(stats.rating_distribution(rated), x="customer_rating", y="jobs",
                   labels=LABELS, color_discrete_sequence=[TEAL])
    chart.update_xaxes(dtick=1)
    chart.update_layout(barcornerradius=5)
    show_chart(distribution, chart, "rating_distribution")
    technicians.subheader("Average rating by technician")
    chart = px.bar(stats.ratings_by_technician(rated), x="technician", y="average_rating",
                   hover_data=["ratings"], labels={**LABELS, "ratings": "Ratings received"},
                   color_discrete_sequence=[BLUE])
    chart.update_yaxes(range=[0, 5.2], dtick=1)
    chart.update_layout(barcornerradius=5)
    show_chart(technicians, chart, "rating_by_tech")

    panel = st.container(border=True)
    panel.subheader("Turnaround vs rating")
    rated_completed = completed.dropna(subset=["customer_rating"])
    if rated_completed.empty:
        panel.info("No completed jobs with customer ratings match these filters.")
        return
    chart = px.scatter(rated_completed, x="turnaround_days", y="customer_rating",
                       opacity=0.55, hover_name="job_id", hover_data=["job_type", "technician"],
                       labels=LABELS, color_discrete_sequence=[TEAL])
    chart.update_yaxes(dtick=1, range=[0.7, 5.3])
    show_chart(panel, chart, "turnaround_rating")


def main() -> None:
    st.set_page_config(page_title="Repair Job Insights", layout="wide")
    st.html(STYLES)
    with st.container(key="dashboard_intro"):
        st.title("Repair Job Insights")
        st.write("Track repair workload, turnaround, invoiced revenue and customer satisfaction.")
    st.sidebar.header("Data source")
    upload = st.sidebar.file_uploader("Upload repair jobs CSV", type=["csv"])
    try:
        content = SAMPLE.read_bytes() if upload is None else upload.getvalue()
        jobs = load_jobs(content)
    except OSError:
        st.error("The bundled sample could not be read. Upload a repair jobs CSV to continue.")
        return
    except CSVError as exc:
        st.error(f"Could not load repair jobs. {exc}")
        return

    st.sidebar.caption(f"Source · {SAMPLE.name if upload is None else upload.name}")
    st.sidebar.header("Filters")
    # A new data source gets its own widget state and starts with the full range.
    source = sha256(content).hexdigest()
    earliest = jobs["received_date"].min().date()
    latest = jobs["received_date"].max().date()
    dates = st.sidebar.date_input(
        "Received date range", value=(earliest, latest), min_value=earliest,
        max_value=latest, key=f"dates_{source}",
    )
    types = st.sidebar.multiselect(
        "Job type", sorted(jobs["job_type"].unique()), placeholder="All job types", key=f"types_{source}",
    )
    techs = st.sidebar.multiselect(
        "Technician", sorted(jobs["technician"].unique()), placeholder="All technicians", key=f"techs_{source}",
    )
    if len(dates) != 2:
        st.info("Select both a start and end received date.")
        return

    filtered = stats.filter_jobs(jobs, *dates, types, techs)
    completed = stats.completed_jobs(filtered)
    st.sidebar.caption(f"Showing {len(filtered):,} of {len(jobs):,} jobs")
    tabs = st.tabs(["Overview", "Turnaround", "Revenue", "Customer satisfaction"])
    with tabs[0]:
        overview(filtered)
    with tabs[1]:
        turnaround(completed)
    with tabs[2]:
        revenue(completed)
    with tabs[3]:
        satisfaction(filtered, completed)


if __name__ == "__main__":
    main()

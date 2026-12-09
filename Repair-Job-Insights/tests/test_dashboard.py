import csv
from datetime import date
from pathlib import Path
from statistics import mean

import pytest
from streamlit.testing.v1 import AppTest

import analytics as stats
from data import CSVError, SAMPLE, load_jobs

APP = Path(__file__).resolve().parents[1] / "app.py"


def test_sample_totals_match_an_independent_csv_calculation():
    with SAMPLE.open(newline="", encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source))
    completed = [row for row in rows if row["status"] == "Completed"]
    days = [
        (date.fromisoformat(row["completed_date"]) - date.fromisoformat(row["received_date"])).days
        for row in completed
    ]
    invoices = sum(float(row["invoice_amount_aud"]) for row in completed)
    ratings = [int(row["customer_rating"]) for row in rows if row["customer_rating"]]
    jobs = load_jobs(SAMPLE.read_bytes())
    result = stats.kpis(jobs)
    assert result["total"] == len(rows) == 420
    assert result["completed"] == len(completed) == 391
    assert result["open"] == 5
    assert result["wip"] == 1286
    assert result["turnaround"] == pytest.approx(mean(days))
    assert result["turnaround"] == pytest.approx(5.43, abs=0.005)
    assert result["revenue"] == invoices == 94578
    assert result["rating"] == pytest.approx(mean(ratings))
    assert sum(day > 7 for day in days) == len(stats.slow_jobs(stats.completed_jobs(jobs))) == 109
    assert jobs.loc[jobs["status"].ne("Completed"), "turnaround_days"].isna().all()


@pytest.fixture
def upload_csv():
    return (
        b"job_id,received_date,completed_date,status,job_type,device_brand,technician,"
        b"channel,suburb,invoice_amount_aud,warranty_claim,customer_rating\n"
        b"A,2026-01-31,2026-02-07,Completed,Screen,Dell,Alex,Email,Box Hill,125,No,\n"
        b"B,2026-01-31,2026-02-08,Completed,Screen,Dell,Alex,Email,Box Hill,175,No,3\n"
        b"C,2026-01-31,,Awaiting parts,Screen,Dell,Alex,Email,Box Hill,80,No,\n"
        b"D,2026-01-31,2026-02-04,Cancelled,Screen,Dell,Alex,Email,Box Hill,40,No,\n"
        b"E,2026-02-01,2026-02-02,Completed,Screen,Dell,Alex,Email,Box Hill,70,No,5\n"
        b"F,2026-01-30,2026-02-01,Completed,Backup,HP,Sam,Phone,Mitcham,10,No,1\n"
        b"G,2026-01-31,2026-02-01,Completed,Screen,HP,Sam,Phone,Mitcham,20,No,2\n"
        b"H,2026-01-31,2026-02-01,Completed,Backup,HP,Alex,Phone,Mitcham,30,No,4\n"
    )


def test_filtered_aggregates_and_strict_turnaround_threshold(upload_csv):
    jobs = load_jobs(upload_csv)
    day = date(2026, 1, 31)
    filtered = stats.filter_jobs(jobs, day, day, ["Screen"], ["Alex"])
    assert filtered["job_id"].tolist() == ["A", "B", "C", "D"]
    completed = stats.completed_jobs(filtered)
    assert stats.kpis(filtered) == {
        "total": 4, "completed": 2, "open": 1, "turnaround": 7.5,
        "revenue": 300, "rating": 3, "wip": 80,
    }
    assert stats.slow_jobs(completed)["job_id"].tolist() == ["B"]
    for group in ("job_type", "technician"):
        by_group = stats.turnaround_by(completed, group)
        assert by_group[["average_days", "median_days", "jobs"]].iloc[0].tolist() == [7.5, 7.5, 2]
    for group in ("job_type", "channel", "suburb"):
        assert stats.revenue_by(completed, group)["invoice_amount_aud"].tolist() == [300]
    assert stats.jobs_by_month(filtered).iloc[0]["month"].date() == date(2026, 1, 1)
    assert stats.jobs_by_month(filtered)["jobs"].tolist() == [4]
    assert stats.revenue_by_month(completed).iloc[0]["month"].date() == date(2026, 2, 1)
    assert stats.revenue_by_month(completed)["invoice_amount_aud"].tolist() == [300]
    rated = filtered.dropna(subset=["customer_rating"])
    assert stats.rating_distribution(rated)["jobs"].tolist() == [0, 0, 1, 0, 0]
    assert stats.ratings_by_technician(rated)["average_rating"].tolist() == [3]


@pytest.mark.parametrize(("old", "new", "message"), [
    (b"suburb", b"location", "Missing required columns: suburb"),
    (b"2026-01-31", b"2026-02-30", "received_date must be a valid"),
    (b"2026-02-07", b"", "completed_date must be a valid"),
    (b"2026-02-07", b"2026-01-30", "completed_date cannot precede"),
    (b"125", b"AUD 125", "invoice_amount_aud must be a finite number"),
    (b"125", b"inf", "invoice_amount_aud must be a finite number"),
    (b"No,3", b"No,9", "customer_rating must be blank or a whole number"),
    (b"No,3", b"No,3,extra", "wrong number of fields"),
])
def test_friendly_validation(upload_csv, old, new, message):
    with pytest.raises(CSVError, match=message):
        load_jobs(upload_csv.replace(old, new, 1))


def test_dashboard_sample_upload_filters_and_error_recovery(upload_csv):
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == [
        "Overview", "Turnaround", "Revenue", "Customer satisfaction"
    ]
    assert [metric.value for metric in app.metric] == [
        "420", "391", "5", "5.43 days", "A$94,578.00", "3.83 / 5"
    ]
    assert any("A$1,286.00" in item.value for item in app.caption)
    assert len(app.get("plotly_chart")) == 8
    assert len(app.tabs[1].dataframe[2].value) == 109

    app.file_uploader[0].upload("repair.csv", upload_csv, "text/csv").run()
    assert not app.exception
    assert app.metric[0].value == "8"
    day = date(2026, 1, 31)
    app.date_input[0].set_value((day, day))
    app.multiselect[0].set_value(["Screen"])
    app.multiselect[1].set_value(["Alex"])
    app.run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == [
        "4", "2", "1", "7.50 days", "A$300.00", "3.00 / 5"
    ]
    assert app.tabs[1].dataframe[2].value["job_id"].tolist() == ["B"]
    assert len(app.tabs[0].get("plotly_chart")) == 1
    assert len(app.tabs[2].get("plotly_chart")) == 4
    assert len(app.tabs[3].get("plotly_chart")) == 3
    assert app.tabs[0].subheader[0].value == "Jobs by received month"
    assert app.tabs[2].subheader[0].value == "Revenue by completion month"

    app.date_input[0].set_value((date(2026, 1, 30), date(2026, 1, 30))).run()
    assert not app.exception
    assert app.metric[0].value == "0"
    assert all(tab.info for tab in app.tabs)

    app.file_uploader[0].upload("broken.csv", b"job_id,status\nA,Completed\n", "text/csv").run()
    assert not app.exception
    assert "Missing required columns" in app.error[0].value
    assert not app.tabs
    app.file_uploader[0].clear().run()
    assert not app.exception
    assert app.metric[0].value == "420"

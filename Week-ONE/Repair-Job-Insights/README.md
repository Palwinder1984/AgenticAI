# Repair Job Insights

A Streamlit dashboard for exploring repair shop workload, turnaround, revenue and customer ratings. It opens with 420 fictional jobs and accepts a replacement CSV through the sidebar.

## Run locally

From this folder, with [uv](https://docs.astral.sh/uv/) installed:

```powershell
uv sync --all-packages   # shared workspace: run from the Agentic-AI-Apps root; never plain `uv sync`
uv run streamlit run app.py
```

Run the automated checks:

```powershell
uv run pytest
```

## CSV and dashboard rules

Use the headers from [sample_repair_jobs.csv](sample_repair_jobs.csv). Upload a UTF-8 CSV with one row per job, unique job IDs, dates in `YYYY-MM-DD` format and numeric AUD invoice amounts. Supported statuses are `Completed`, `Awaiting parts` and `Cancelled`. A completion date is required for completed jobs. Customer ratings can be blank or a whole number from 1 to 5. Clearing the upload restores the bundled sample.

- The date range includes both endpoints and filters by date received. Job type and technician selections apply across all tabs. Empty category selections include all values.
- Total jobs includes all statuses. Open counts jobs awaiting parts. Work in progress is the sum of the invoice amounts on those jobs.
- Turnaround is the difference in calendar days for completed jobs. The slow-jobs table includes completed jobs above seven days.
- Revenue sums completed invoices. The monthly revenue chart groups those invoices by completion month, which can fall outside the selected received-date range.
- Rating averages and distributions use supplied ratings. The scatter uses completed jobs with a rating.

`data.py` validates and prepares the CSV, `analytics.py` filters and aggregates it, and `app.py` renders the four tabs.

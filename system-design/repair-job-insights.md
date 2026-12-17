# Repair Job Insights: architecture

Week 1 project. A Streamlit dashboard for a repair shop's workload, turnaround, invoiced revenue (AUD) and customer ratings, using 420 fictional jobs or an uploaded CSV.

```mermaid
flowchart TD
    U["User"]
    CSV[("sample_repair_jobs.csv<br/>420 fictional jobs")]
    UP["Uploaded CSV"]

    subgraph APP["app.py · Streamlit UI"]
        SB["Sidebar<br/>Data source, received-date range, job type, technician"]
        T1["Overview tab<br/>KPIs and jobs by month"]
        T2["Turnaround tab<br/>Days by group and slow jobs over 7 days"]
        T3["Revenue tab<br/>Completed invoices by group and month"]
        T4["Customer satisfaction tab<br/>Rating distribution and ratings by technician"]
    end

    subgraph DATA["data.py · Load and validate"]
        D1["load_jobs<br/>Headers, dates, statuses, AUD amounts, ratings 1-5"]
        D2["CSVError<br/>Message with the failing line number"]
    end

    subgraph AN["analytics.py · Filters and aggregates"]
        A1["filter_jobs<br/>Date range and selections, shared by all tabs"]
        A2["completed_jobs"]
        A3["kpis · turnaround_by · slow_jobs"]
        A4["revenue_by · jobs_by_month · revenue_by_month"]
        A5["rating_distribution · ratings_by_technician"]
    end

    TEST["tests/test_dashboard.py<br/>pytest"]

    U -->|"Upload or use the sample"| SB
    CSV -->|"Default input"| D1
    UP -->|"CSV bytes"| D1
    D1 -->|"Invalid row"| D2
    D2 -->|"Error shown"| SB
    D1 -->|"Clean DataFrame with turnaround_days"| A1
    SB -->|"Filter choices"| A1
    A1 --> A2
    A1 --> A3
    A2 --> A3
    A2 --> A4
    A1 --> A5
    A3 --> T1
    A3 --> T2
    A4 --> T3
    A5 --> T4
    TEST -.->|"Checks validation and metrics"| D1
    TEST -.-> A3
```

## Decisions

| Decision | Why |
| --- | --- |
| Three modules: `data.py`, `analytics.py`, `app.py` | Loading, calculations and UI change for different reasons, so each can be tested and changed alone. |
| Validate the whole CSV before any chart | One clear message with the line number beats a chart built on bad rows. |
| One set of filters shared by every tab | The four tabs always describe the same jobs. |
| Revenue counts completed invoices by completion month | Revenue is earned when work is finished, even if the job was received earlier. |
| Widget state keyed by a hash of the data source | A new upload starts with its own full date range instead of the old one. |
| Fictional sample data | No real customer or employer data in a public repo. |

Run and test instructions: [project README](../Week-ONE/Repair-Job-Insights/README.md). Back to the [system design overview](README.md).

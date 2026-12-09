# Repair Job Insights - Path B vibe-coding project

## Problem statement
A small computer repair shop takes jobs by walk-in, phone, email, website and onsite visits.
Job data sits in a job-management system, but the owner has no quick way to answer:
- Which repairs take longest, and are we meeting turnaround promises?
- Which technicians are overloaded or slower?
- Where does revenue come from (job type, channel, suburb)?
- Does slow turnaround hurt customer ratings?
Goal: a Streamlit dashboard that answers these from a CSV export in seconds, plus an AI-written weekly summary a manager can read in 30 seconds.

## Dataset
`sample_repair_jobs.csv` - 420 FICTIONAL jobs (Jul 2025 - Dec 2026), generated for this project. No real customer data.
Columns: job_id, received_date, completed_date, status (Completed / Awaiting parts / Cancelled), job_type, device_brand,
technician, channel, suburb, invoice_amount_aud, warranty_claim (Yes/No), customer_rating (1-5, blank if not given).

## Stack
Streamlit + pandas + Plotly, uv project. AI summary: OpenAI API (or OpenRouter) via a key in `.streamlit/secrets.toml` (never committed).

## Step-by-step Codex prompts (screenshot each prompt + Codex's reply)

### Prompt 1 - Brainstorm & plan (no code)
```
I want to build "Repair Job Insights", a Streamlit dashboard for a computer repair shop, in this folder, set up as a uv project using pandas and Plotly.
Data: sample_repair_jobs.csv (see PROJECT_BRIEF.md for columns). Turnaround = completed_date - received_date in days, completed jobs only.
Tabs:
1. Overview - KPI cards (total jobs, completed, open, avg turnaround, total revenue AUD, avg rating), jobs per month line chart, date-range + job-type + technician filters in the sidebar.
2. Turnaround - avg/median turnaround by job type and by technician, and a list of jobs over 7 days.
3. Revenue - revenue by job type, channel and suburb; monthly revenue trend.
4. Customer satisfaction - rating distribution, avg rating by technician, and a scatter of turnaround vs rating.
Read PROJECT_BRIEF.md first. Brainstorm and plan with me and ask clarifying questions. Do NOT write code until I say "go ahead".
```

### Prompt 2 - System design
```
Create a Mermaid architecture diagram for this plan (modules, data flow, external services) and save it to system-design/architecture.md. Keep data loading, metrics calculations and UI in separate modules.
```

### Prompt 3 - Build
```
Go ahead and implement the plan. Validate the CSV columns and show friendly errors. Add a README with run instructions (uv sync, uv run streamlit run app.py). Then run it and fix any errors.
```

### Prompt 4 - Iterate on UX
```
Improve the UX: consistent colour scheme, AUD currency formatting, tooltips on charts, and a "Download filtered data as CSV" button. Make the KPI cards show the change versus the previous period.
```

### Prompt 5 - AI-powered weekly summary (optional, step 6 of the handout)
```
Add a fifth tab "AI Summary". Compute key metrics for the selected period in pandas (do NOT send raw rows), send only those aggregates to an LLM, and return a 5-bullet manager summary: wins, bottlenecks, slowest job type, technician workload, and one recommended action.
Read the API key from st.secrets["OPENAI_API_KEY"]; if missing, show a message and a rule-based summary instead. Add .streamlit/secrets.toml to .gitignore. Show the prompt that was sent in an expander.
```

### Prompt 6 - Verify
```
Check the numbers: write a small test that recomputes total revenue, completed count and average turnaround directly from the CSV and compares them with what the app shows. Report any mismatch.
```

## Insights the data should reveal (use to check the app is right)
- Data recovery and water damage have the longest turnaround; data recovery has big outliers.
- One technician is consistently slower than the others.
- Jobs that run past their normal turnaround get lower ratings.

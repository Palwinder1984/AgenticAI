# AgenticAI repository guidance

This repository holds multiple projects. Keep project-specific code, dependencies, and assets in their own folders. Projects: [Stock-Portfolio-App](Week-ONE/Stock-Portfolio-App/), [Repair-Job-Insights](Week-ONE/Repair-Job-Insights/), the Week 2 [rag-engine](Week-TWO/rag-engine/) and the Week 3 [fixit-agents](Week-THREE/fixit-agents/) (has its own `AGENTS.md`). Each has a design file in [system-design/](system-design/).

## Workspace rules (all projects)

- This repo is **one uv workspace with ONE shared `.venv`, ONE `uv.lock` and ONE `.env` at the root**.
- **Never run plain `uv sync`** (here or inside a project folder): it deletes the other projects' packages. Always use **`uv sync --all-packages`** from the repo root.
- Run things with `uv run ...` (safe anywhere). Add packages with `uv add <pkg> --package <member-name>`.
- **Secrets:** keys live only in the root `.env` (git-ignored). Never print, log, hard-code or commit a key. `.env.example` holds dummy values only. Never read or copy anything from a `Keys/` folder.
- **Data:** fictional or public data only. No real customer or employer data.
- **Do not edit or publish the course demo folders** `Week-TWO/Session2/`, `Week-THREE/Session1/`, `Week-THREE/Session2/` (no licence; local only). You may read them for ideas; write your own code.
- Never commit backups (`*.backup.py`, `*.backup.ipynb`, `backup_before_*/`), notebook outputs with local paths, or `.agents/`/`.claude/`/`.codex/` folders.
- Do not commit or push unless asked. The owner pushes to GitHub herself.

## Plan before implementing

1. Read the relevant project README and inspect the existing code and working tree.
2. For changes that affect multiple components or alter data, accounting, or user-facing behavior, outline the goal, data flow, decisions, and acceptance checks before editing. Resolve any ambiguity that would change the result.
3. Keep the project's file in [system design](system-design/) and the [project planning summary](Week-ONE/Stock-Portfolio-App/README.md#planning-before-implementation) aligned with any architectural or accounting changes.

## Stock Portfolio App

- Set up dependencies with `uv sync --all-packages` from the repo root (never plain `uv sync`). Launch with `uv run streamlit run app.py` from `Week-ONE/Stock-Portfolio-App/`. Keep the root `uv.lock` aligned with `pyproject.toml`.
- Keep Streamlit UI and orchestration in `app.py`, Yahoo Finance and quote caching in `market.py`, and validation, accounting, historical valuation, and XIRR in `portfolio.py`.
- Preserve the CSV contract (`date,ticker,action,quantity,price,fees,currency`), same-day input order, and oversell checks unless the user requests a change.
- Report values in AUD. Divide USD amounts by `AUDUSD=X` (USD per AUD), using historical or latest FX as appropriate. Preserve moving weighted-average cost, fee handling, split handling, and holdings-only performance when changing related code.
- Verify accounting changes with a small hand-calculated USD/AUD example. Verify UI or data-flow changes with the bundled sample and the affected tabs. For upload changes, include a malformed CSV. Distinguish live Yahoo Finance verification from checks using fixtures.
- Keep local environments, credentials, and private transaction files out of Git. Use the synthetic sample for documentation and demos.

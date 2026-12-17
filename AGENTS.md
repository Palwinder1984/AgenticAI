# AgenticAI repository guidance

This repository holds multiple projects. Keep project-specific code, dependencies, and assets in their own folders. Projects: [Stock-Portfolio-App](Week-ONE/Stock-Portfolio-App/), [Repair-Job-Insights](Week-ONE/Repair-Job-Insights/) and the Week 2 [rag-engine](Week-TWO/rag-engine/). Each has a design file in [system-design/](system-design/).

## Plan before implementing

1. Read the relevant project README and inspect the existing code and working tree.
2. For changes that affect multiple components or alter data, accounting, or user-facing behavior, outline the goal, data flow, decisions, and acceptance checks before editing. Resolve any ambiguity that would change the result.
3. Keep the project's file in [system design](system-design/) and the [project planning summary](Week-ONE/Stock-Portfolio-App/README.md#planning-before-implementation) aligned with any architectural or accounting changes.

## Stock Portfolio App

- Run uv commands from `Week-ONE/Stock-Portfolio-App/`. Use `uv sync` to set up dependencies and `uv run streamlit run app.py` to launch the app. Keep `uv.lock` aligned with `pyproject.toml`.
- Keep Streamlit UI and orchestration in `app.py`, Yahoo Finance and quote caching in `market.py`, and validation, accounting, historical valuation, and XIRR in `portfolio.py`.
- Preserve the CSV contract (`date,ticker,action,quantity,price,fees,currency`), same-day input order, and oversell checks unless the user requests a change.
- Report values in AUD. Divide USD amounts by `AUDUSD=X` (USD per AUD), using historical or latest FX as appropriate. Preserve moving weighted-average cost, fee handling, split handling, and holdings-only performance when changing related code.
- Verify accounting changes with a small hand-calculated USD/AUD example. Verify UI or data-flow changes with the bundled sample and the affected tabs. For upload changes, include a malformed CSV. Distinguish live Yahoo Finance verification from checks using fixtures.
- Keep local environments, credentials, and private transaction files out of Git. Use the synthetic sample for documentation and demos.

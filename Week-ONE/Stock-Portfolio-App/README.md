# Stock Portfolio Analyzer

## Planning before implementation

We started by agreeing on the CSV schema, the three dashboard tabs, and the meaning of an AUD portfolio. We chose historical FX for past trades and daily valuations, current FX for open positions, moving weighted-average cost, and holdings-only performance. Those decisions determined which Yahoo Finance series to request and how to calculate realised gains, total return, and XIRR.

The implementation plan was to validate the CSV first, build the AUD transaction ledger next, then connect it to the Portfolio and Performance tabs. Verification paired a hand-calculated USD/AUD example with an app run against the bundled sample. The [Mermaid architecture diagram](../../system-design/stock-portfolio-app.md) maps those decisions to the code, and [AGENTS.md](../../AGENTS.md) records how to plan and verify future changes.

## Run locally

Run from this folder with [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
uv sync --all-packages   # shared workspace: run from the Agentic-AI-Apps root; never plain `uv sync`
uv run streamlit run app.py
```

On Windows, you can also launch from the synced environment with
`.\.venv\Scripts\python.exe -m streamlit run app.py`. With this folder open in VS Code,
Code Runner uses the project environment and launches Streamlit when you run
`app.py`. Its output shows the local URL.

Open the local URL printed by Streamlit. The app loads `sample_transactions.csv` on startup. To use a different file, upload a UTF-8 CSV with this header:

```csv
date,ticker,action,quantity,price,fees,currency
```

Use dates in `YYYY-MM-DD` format, Yahoo Finance tickers (such as `AAPL` or `BHP.AX`), and `BUY` or `SELL`. Enter per-share prices and nonnegative fees in the trade currency, USD for US tickers and AUD for ASX tickers. Include opening purchases for shares you later sell. Trades on the same day are processed in CSV order.

- Moving weighted-average cost includes buy fees. Net proceeds subtract sell fees. Realised gain is net proceeds minus the cost of the shares sold.
- Yahoo Finance `AUDUSD=X` is quoted in USD per AUD. The app divides USD amounts by that rate. For trades and historical marks it uses the rate dated on or before the relevant day. Historical stock prices use daily closes, with each market's last available close carried forward when it is closed.
- Uploaded broker fills are assumed to use original share quantities unless you select the split-adjusted option. The bundled sample is already in Yahoo's split-adjusted units. Split conversion preserves the trade's cash amount.
- Current valuation uses the latest available five-minute quotes and falls back to daily data when needed. Quote timestamps are shown. Use **Refresh market data** to reload cached prices.
- Total return is net sale proceeds plus current holdings value minus total invested. The percentage uses total invested as its denominator. XIRR annualises dated purchase and sale cash flows and the current holdings value. It can be unavailable for ambiguous or insufficient cash flows. The history chart values holdings only. Cash balances and dividends are excluded.

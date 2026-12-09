# Stock Portfolio Analyzer – Architecture

```mermaid
flowchart TD
    U["User"]
    CSV[("sample_transactions.csv")]
    YF["Yahoo Finance via yfinance"]

    subgraph APP["app.py · Streamlit UI"]
        T1["Upload tab<br/>CSV chooser, preview, and validation errors"]
        V["Current valuation<br/>Convert quotes and value open positions in AUD"]
        T2["Portfolio tab<br/>Allocation pie and open positions"]
        T3["Performance tab<br/>Metrics, XIRR, and value-over-time chart"]
    end

    subgraph PORT["portfolio.py · Calculations"]
        P1["read_transactions<br/>Parse and validate CSV rows"]
        P2["build_ledger<br/>Weighted-average cost, realised gains, and cash flows"]
        P3["value_history<br/>Daily holdings value in AUD"]
        P4["xirr<br/>Annualised money-weighted return"]
    end

    subgraph MKT["market.py · Market data"]
        M1["daily_history<br/>Cached stock and FX history"]
        M2["latest_quote<br/>Five-minute quote with daily fallback"]
    end

    U -->|"Upload a CSV or use the sample"| T1
    CSV -->|"Default input"| T1
    T1 -->|"CSV bytes"| P1
    P1 -->|"Raw rows and validation issues"| T1
    P1 -->|"Valid trades in date order"| P2
    P1 -->|"Tickers and first trade dates"| M1

    YF -->|"Daily closes, stock splits, AUDUSD=X history"| M1
    YF -->|"Latest available stock and FX quotes"| M2
    M1 -->|"Daily close fallback"| M2
    M1 -->|"Historical FX and applicable splits"| P2
    M1 -->|"Daily closes and historical FX"| P3

    P2 -->|"Ledger validation errors"| T1
    P2 -->|"Open positions and cost basis"| V
    M2 -->|"Latest stock and FX quotes"| V
    V -->|"Current value and unrealised gains"| T2
    P2 -->|"Daily share movements"| P3
    P2 -->|"Dated purchases and net sale proceeds"| P4
    V -->|"Terminal holdings value"| P4
    P2 -->|"Investment, sale, and realised gain totals"| T3
    V -->|"Current portfolio value"| T3
    P3 -->|"Historical value series"| T3
    P4 -->|"XIRR"| T3
```

See the [system design overview](README.md) for the decisions behind this flow.

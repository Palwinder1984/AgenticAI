# Stock Portfolio App system design

The [Mermaid architecture diagram](architecture.md) shows the app's modules, data flow, and connection to Yahoo Finance.

## Decisions made before implementation

| Decision | Why |
| --- | --- |
| Use Streamlit with a uv-managed environment | Keep the CSV form, tables, and charts in a Python app that can be run locally. |
| Validate CSV input before building a portfolio | Surface malformed rows and unsupported values before calculating balances. Check holdings when applying each sale. |
| Use historical FX for trades and the chart, and latest FX for current holdings | Preserve the AUD value of each past transaction and capture exchange-rate movements in the portfolio's current value. |
| Use moving weighted-average cost | Keep realised and unrealised gains consistent with the displayed average cost. |
| Measure a holdings-only portfolio | Show holdings value and calculate XIRR from purchases, net sale proceeds, and terminal holdings value. Cash balances and dividends are excluded. |

See the [project README](../Week-ONE/Stock-Portfolio-App/README.md#planning-before-implementation) for the planning sequence and [AGENTS.md](../AGENTS.md) for how to plan and verify future changes.

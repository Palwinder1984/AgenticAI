from base64 import b64encode
from csv import Error as CsvError
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import streamlit as st

from market import daily_history, intraday_quote, latest_quote
from portfolio import COLUMNS, EPSILON, FX_TICKER, build_ledger, read_transactions, value_history, xirr


SAMPLE = Path(__file__).with_name("sample_transactions.csv")
ASSETS = Path(__file__).with_name("assets")
PALETTE = ["#5741b5", "#8b75d6", "#287783", "#d68c60", "#8073a5", "#4574ad", "#bc618b",
           "#479c8c", "#a2824f", "#3a4f84", "#7860a8", "#a0a5cb", "#bc7885"]


def show_header():
    st.html(ASSETS / "dashboard.css")
    photo = ASSETS / "sydney-harbour.png"
    image = ""
    if photo.is_file():
        encoded = b64encode(photo.read_bytes()).decode("ascii")
        image = f'<img src="data:image/png;base64,{encoded}" alt="">'
    st.html(f"""
        <header class="portfolio-hero">
            {image}
            <div>
                <h1>Stock portfolio<br>analyzer</h1>
                <p>US and ASX holdings in Australian dollars</p>
            </div>
        </header>
    """)


def show_upload_form():
    sample = SAMPLE.read_bytes() if SAMPLE.is_file() else None
    with st.container(key="upload-panel"):
        form, guide = st.columns([3, 2], gap="medium")
        with form.container(key="upload-card", border=True):
            st.subheader("Upload transactions")
            upload = st.file_uploader(
                "Transactions CSV", type=["csv"], label_visibility="collapsed",
                help="Upload a UTF-8 CSV to analyze your own trades.",
            )
            adjusted = False
            if upload is not None:
                adjusted = st.checkbox(
                    "Quantities and prices are already split-adjusted",
                    help="Leave unchecked for original broker fills.",
                    key=f"split-adjusted-{upload.file_id}",
                )
            if upload is None and sample is not None:
                st.caption("The sample portfolio is loaded by default.")
        with guide.container(key="format-card", border=True):
            st.subheader("CSV format")
            st.caption("The first row must include these seven column names.")
            st.markdown(" · ".join(f"`{column}`" for column in COLUMNS))
            if sample is not None:
                st.download_button(
                    "Download sample CSV", data=sample, file_name=SAMPLE.name,
                    mime="text/csv", icon=":material/download:", on_click="ignore",
                )
    return upload, upload is None or adjusted


def money(value):
    return f"{'-' if value < 0 else ''}A${abs(value):,.2f}"


def show_portfolio(ledger, histories):
    rows = []
    open_positions = {ticker: position for ticker, position in ledger.positions.items() if position.quantity > EPSILON}
    needs_fx = any(not ticker.endswith(".AX") for ticker in open_positions)
    fx = latest_quote(FX_TICKER, histories[FX_TICKER]) if needs_fx else None
    if fx:
        st.caption(f"AUD/USD · 1 AUD = {fx.price:.5f} USD · {fx.label}")
    for ticker, position in sorted(open_positions.items()):
        quote = latest_quote(ticker, histories[ticker])
        price = quote.price if ticker.endswith(".AX") else quote.price / fx.price
        value = position.quantity * price
        gain = value - position.cost
        rows.append({
            "Ticker": ticker,
            "Quantity held": position.quantity,
            "Average cost (AUD)": position.cost / position.quantity,
            "Current price (AUD)": price,
            "Market value (AUD)": value,
            "Unrealised gain/loss (AUD)": gain,
            "Unrealised gain/loss (%)": gain / position.cost * 100 if position.cost else None,
            "Price as of": quote.label,
        })
    if not rows:
        st.info("There are no open positions.")
        return 0.0

    positions = pd.DataFrame(rows).sort_values("Market value (AUD)", ascending=False)
    total = float(positions["Market value (AUD)"].sum())
    st.metric("Current portfolio value", money(total))
    allocation = px.pie(positions, names="Ticker", values="Market value (AUD)", hole=0.64,
                        color_discrete_sequence=PALETTE)
    allocation.update_traces(hovertemplate="%{label}<br>A$%{value:,.2f}<br>%{percent}<extra></extra>")
    allocation.update_layout(
        margin=dict(t=8, b=12, l=10, r=10), height=340,
        legend=dict(orientation="h", y=-0.03, x=0.5, xanchor="center"),
    )
    allocation.update_traces(textinfo="none")
    with st.container(key="allocation-card", border=True):
        st.subheader("Current allocation")
        st.plotly_chart(allocation, width="stretch")
    st.subheader("Open positions")
    formats = {
        column: st.column_config.NumberColumn(format="A$ %.2f")
        for column in positions.columns if column.endswith("(AUD)")
    }
    formats["Unrealised gain/loss (%)"] = st.column_config.NumberColumn(format="%.2f%%")
    formats["Quantity held"] = st.column_config.NumberColumn(format="%.6g")
    st.dataframe(positions, hide_index=True, column_config=formats, width="stretch")
    return total


def show_performance(ledger, closes, fx, current_value, today):
    gain = ledger.sold + current_value - ledger.invested
    rate = xirr([*ledger.cash_flows, (today, current_value)])
    gain_pct = f"{gain / ledger.invested:+.2%}" if ledger.invested else None

    first, second, third = st.columns(3)
    first.metric("Total invested", money(ledger.invested))
    second.metric("Total sold", money(ledger.sold))
    third.metric("Realised gain/loss", money(ledger.realised))
    first, second, third = st.columns(3)
    first.metric("Current value", money(current_value))
    second.metric("Total return", money(gain), delta=gain_pct)
    third.metric("XIRR", f"{rate:.2%}" if rate is not None else "Unavailable")
    if rate is None:
        st.caption("XIRR requires dated cash flows with a single identifiable annualised return.")

    history = value_history(ledger, closes, fx)
    if history.isna().any():
        st.warning("Some days have gaps because a held stock or the FX rate had no available price yet.")
    chart = px.line(history.rename_axis("Date").reset_index(), x="Date", y=history.name)
    chart.update_traces(connectgaps=False, hovertemplate="%{x|%d %b %Y}<br>A$%{y:,.2f}<extra></extra>")
    chart.update_traces(line=dict(color=PALETTE[0], width=2.5))
    chart.update_yaxes(tickprefix="A$")
    chart.update_xaxes(title=None)
    chart.update_layout(margin=dict(t=10, r=10), height=385)
    with st.container(key="history-card", border=True):
        st.subheader("Portfolio value over time")
        st.plotly_chart(chart, width="stretch")
    st.caption("The chart shows holdings at daily market prices. Current value uses the latest available quotes. Cash balances and dividends are excluded.")


def show_validation_errors(errors):
    st.error(f"Found {len(errors)} CSV validation issue(s).")
    for error in errors[:20]:
        st.text(error)
    if len(errors) > 20:
        st.caption(f"Showing 20 of {len(errors)} issues.")


def main():
    st.set_page_config(page_title="Stock Portfolio Analyzer", page_icon="📈", layout="wide")
    show_header()
    today = datetime.now(ZoneInfo("Australia/Sydney")).date()
    upload_tab, portfolio_tab, performance_tab = st.tabs(["Upload", "Portfolio", "Performance"])

    with upload_tab:
        upload, adjusted = show_upload_form()
        name = upload.name if upload is not None else SAMPLE.name
        try:
            content = upload.getvalue() if upload is not None else SAMPLE.read_bytes()
            raw, trades, errors = read_transactions(content, today)
        except (OSError, ValueError) as error:
            st.error(f"Could not read the CSV. {error}")
            return
        except CsvError as error:
            st.error(f"Malformed CSV. {error}")
            return
        st.subheader("Transaction preview")
        st.caption(f"{name} · {len(raw):,} rows")
        st.dataframe(
            raw, hide_index=True, width="stretch", height="auto",
            column_config={column: column.capitalize() for column in COLUMNS},
        )
        if errors:
            show_validation_errors(errors)
            return

    with portfolio_tab:
        if st.button("Refresh market data"):
            daily_history.clear()
            intraday_quote.clear()

    starts = {}
    for trade in trades:
        starts.setdefault(trade.ticker, trade.day)
        if trade.currency == "USD":
            starts.setdefault(FX_TICKER, trade.day)

    with upload_tab, st.spinner("Loading Yahoo Finance history…"):
        histories = {}
        market_errors = []
        for ticker, start in starts.items():
            try:
                histories[ticker] = daily_history(ticker, start)
            except ValueError as error:
                market_errors.append(str(error))
        if market_errors:
            for error in market_errors:
                st.error(error)
            for tab in (portfolio_tab, performance_tab):
                tab.warning("Market history is unavailable for part of this CSV. Check the ticker symbols or refresh market data.")
            return
        closes = {ticker: frame["Close"] for ticker, frame in histories.items() if ticker != FX_TICKER}
        fx = histories[FX_TICKER]["Close"] if FX_TICKER in histories else None
        splits = {
            ticker: frame["Stock Splits"].loc[frame["Stock Splits"] > 0]
            for ticker, frame in histories.items()
            if "Stock Splits" in frame and ticker != FX_TICKER
        } if not adjusted else {}
        try:
            ledger = build_ledger(trades, fx, splits)
        except ValueError as error:
            show_validation_errors([str(error)])
            return
        st.success(f"Validated {len(trades):,} transactions across {len(closes)} tickers.")

    with portfolio_tab, st.spinner("Loading latest quotes…"):
        current_value = show_portfolio(ledger, histories)
    with performance_tab:
        show_performance(ledger, closes, fx, current_value, today)


if __name__ == "__main__":
    main()

"""Yahoo Finance daily history and latest available quotes."""

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
import streamlit as st
import yfinance as yf


@dataclass(frozen=True)
class Quote:
    price: float
    timestamp: pd.Timestamp
    interval: str

    @property
    def label(self):
        if self.interval == "daily":
            return f"{self.timestamp:%d %b %Y} (daily)"
        local = self.timestamp.tz_convert("Australia/Sydney")
        return f"{local:%d %b %Y %H:%M %Z}"


def download(symbol, **options):
    try:
        frame = yf.Ticker(symbol).history(auto_adjust=False, timeout=10, **options)
    except Exception as error:
        raise ValueError(f"Yahoo Finance could not load {symbol}.") from error
    if frame.empty or "Close" not in frame:
        raise ValueError(f"Yahoo Finance returned no prices for {symbol}.")
    frame = frame.loc[frame["Close"].gt(0) & frame["Close"].lt(float("inf"))]
    if frame.empty:
        raise ValueError(f"Yahoo Finance returned no usable prices for {symbol}.")
    return frame.sort_index()


@st.cache_data(ttl=3600, max_entries=256, show_spinner=False)
def daily_history(symbol: str, start: date):
    frame = download(symbol, start=(start - timedelta(days=14)).isoformat(), interval="1d", actions=True)
    frame.index = frame.index.tz_localize(None).normalize()
    return frame.loc[~frame.index.duplicated(keep="last")]


@st.cache_data(ttl=300, max_entries=128, show_spinner=False)
def intraday_quote(symbol: str):
    frame = download(symbol, period="5d", interval="5m", actions=False)
    timestamp = frame.index[-1]
    if timestamp.tzinfo is None:
        raise ValueError(f"Yahoo Finance returned an untimed quote for {symbol}.")
    return Quote(float(frame["Close"].iloc[-1]), timestamp, "5m")


def latest_quote(symbol, daily):
    try:
        quote = intraday_quote(symbol)
        if quote.timestamp.tz_localize(None).normalize() >= daily.index[-1]:
            return quote
    except ValueError:
        pass
    return Quote(float(daily["Close"].iloc[-1]), daily.index[-1], "daily")

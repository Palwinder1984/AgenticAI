"""CSV validation, AUD accounting, and portfolio valuation."""

import csv
import io
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import pandas as pd


COLUMNS = ("date", "ticker", "action", "quantity", "price", "fees", "currency")
FX_TICKER = "AUDUSD=X"
EPSILON = 1e-9


@dataclass(frozen=True)
class Trade:
    row: int
    day: date
    ticker: str
    action: str
    quantity: float
    price: float
    fees: float
    currency: str


@dataclass
class Position:
    quantity: float = 0.0
    cost: float = 0.0


@dataclass
class Ledger:
    positions: dict[str, Position]
    invested: float
    sold: float
    realised: float
    cash_flows: list[tuple[date, float]]
    movements: list[tuple[date, str, float]]


def read_transactions(content: bytes, today: date):
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    fields = [column.strip() for column in next(reader, [])]
    if not fields:
        raise ValueError("The CSV is empty.")
    if len(set(fields)) != len(fields):
        raise ValueError("The CSV contains duplicate column names.")
    missing = [column for column in COLUMNS if column not in fields]
    errors = [f"Missing required columns: {', '.join(missing)}."] if missing else []
    raw, trades = [], []
    for values in reader:
        if not values or not any(value.strip() for value in values):
            continue
        row = reader.line_num
        raw.append((values + [""] * len(fields))[:len(fields)])
        if len(values) != len(fields):
            errors.append(f"CSV row {row}: expected {len(fields)} fields, found {len(values)}.")
            continue
        if missing:
            continue
        data = dict(zip(fields, map(str.strip, values)))
        try:
            trades.append(parse_trade(data, row, today))
        except ValueError as error:
            errors.append(f"CSV row {row}: {error}")
    if not raw:
        errors.append("The CSV contains no transactions.")
    trades.sort(key=lambda trade: (trade.day, trade.row))
    return pd.DataFrame(raw, columns=fields), trades, errors


def parse_trade(data, row, today):
    try:
        day = date.fromisoformat(data["date"])
    except ValueError:
        raise ValueError("date must be YYYY-MM-DD.") from None
    if day.isoformat() != data["date"] or day > today:
        raise ValueError("date must be YYYY-MM-DD and cannot be in the future.")
    ticker = data["ticker"].upper()
    if not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)?(?:\.AX)?", ticker):
        raise ValueError("use a Yahoo Finance US or ASX ticker, such as AAPL or BHP.AX.")
    action = data["action"].upper()
    if action not in {"BUY", "SELL"}:
        raise ValueError("action must be BUY or SELL.")
    currency = data["currency"].upper()
    expected = "AUD" if ticker.endswith(".AX") else "USD"
    if currency != expected:
        raise ValueError(f"{ticker} must use {expected}.")
    numbers = {}
    for field in ("quantity", "price", "fees"):
        try:
            value = float(data[field])
        except ValueError:
            value = math.nan
        if not math.isfinite(value) or value < 0 or (field != "fees" and value == 0):
            requirement = "zero or greater" if field == "fees" else "greater than zero"
            raise ValueError(f"{field} must be a finite number {requirement}.")
        numbers[field] = value
    if not math.isfinite(numbers["price"] * numbers["quantity"] + numbers["fees"]):
        raise ValueError("transaction value is too large.")
    return Trade(row, day, ticker, action, currency=currency, **numbers)


def observation_at(series: pd.Series, day: date):
    """Return the latest available observation on or before the given date."""
    index = series.index.searchsorted(pd.Timestamp(day), side="right") - 1
    if index < 0:
        raise ValueError(f"No market data on or before {day}.")
    return float(series.iloc[index])


def build_ledger(trades, fx, splits):
    positions = defaultdict(Position)
    invested = sold = realised = 0.0
    cash_flows, movements = [], []
    for trade in trades:
        position = positions[trade.ticker]
        # Yahoo's historical Close uses today's share units. Broker fills use
        # the shares outstanding on the trade date, including that day's split.
        factors = splits.get(trade.ticker)
        factor = 1.0 if factors is None else factors.loc[factors.index > pd.Timestamp(trade.day)].prod()
        quantity = trade.quantity * factor
        rate = observation_at(fx, trade.day) if trade.currency == "USD" else 1.0
        gross, fees = trade.quantity * trade.price / rate, trade.fees / rate
        if trade.action == "BUY":
            position.quantity += quantity
            position.cost += gross + fees
            invested += gross + fees
            cash_flow = -(gross + fees)
        else:
            if position.quantity <= 0 or quantity > position.quantity + EPSILON:
                raise ValueError(f"CSV row {trade.row}: sale of {trade.ticker} exceeds available shares.")
            quantity = min(quantity, position.quantity)
            closed_cost = position.cost * quantity / position.quantity if position.quantity else 0.0
            position.quantity -= quantity
            position.cost -= closed_cost
            if position.quantity <= EPSILON:
                position.quantity = position.cost = 0.0
            cash_flow = gross - fees
            sold += cash_flow
            realised += cash_flow - closed_cost
            quantity = -quantity
        cash_flows.append((trade.day, cash_flow))
        movements.append((trade.day, trade.ticker, quantity))
    return Ledger(dict(positions), invested, sold, realised, cash_flows, movements)


def value_history(ledger, closes, fx):
    changes = pd.DataFrame(ledger.movements, columns=["Date", "Ticker", "Shares"])
    movements = changes.pivot_table(index="Date", columns="Ticker", values="Shares", aggfunc="sum")
    movements.index = pd.to_datetime(movements.index)
    prices = pd.DataFrame(closes).sort_index()
    days = prices.index.union(movements.index).sort_values()
    days = days[days >= movements.index.min()]
    holdings = movements.reindex(days).fillna(0).cumsum()
    prices = prices.reindex(prices.index.union(days)).ffill().reindex(days)
    if fx is not None:
        daily_fx = fx.reindex(fx.index.union(days)).ffill().reindex(days)
        us_tickers = [ticker for ticker in prices if not ticker.endswith(".AX")]
        prices[us_tickers] = prices[us_tickers].div(daily_fx, axis=0)
    held = holdings.abs() > EPSILON
    values = (prices * holdings).where(held, 0)
    return values.sum(axis=1, skipna=False).rename("Portfolio value (AUD)")


def xirr(cash_flows):
    """Annualized money-weighted return using actual days and a 365-day year."""
    totals = defaultdict(float)
    for day, amount in cash_flows:
        totals[day] += amount
    flows = sorted((day, amount) for day, amount in totals.items() if amount)
    if len(flows) < 2 or not any(value < 0 for _, value in flows) or not any(value > 0 for _, value in flows):
        return None
    origin = flows[0][0]
    years = [(day - origin).days / 365 for day, _ in flows]
    scale = max(abs(amount) for _, amount in flows)
    amounts = [amount / scale for _, amount in flows]

    def npv(log_rate):
        exponents = [-year * log_rate for year in years]
        offset = max(exponents)
        return math.fsum(amount * math.exp(exponent - offset) for amount, exponent in zip(amounts, exponents))

    # Search in log(1+rate) space to cover negative and large positive returns.
    roots = []
    left, left_value = -30.0, npv(-30.0)
    for step in range(-299, 301):
        right = step / 10
        right_value = npv(right)
        if left_value * right_value < 0:
            low, high = left, right
            for _ in range(55):
                mid = (low + high) / 2
                if npv(mid) * left_value > 0:
                    low = mid
                else:
                    high = mid
            roots.append((low + high) / 2)
        elif right_value == 0:
            roots.append(right)
        left, left_value = right, right_value
    return math.expm1(roots[0]) if len(roots) == 1 else None

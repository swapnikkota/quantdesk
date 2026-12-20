"""Performance statistics."""
from __future__ import annotations

import calendar
import math

import numpy as np
import pandas as pd

PERIODS = {"1d": 252, "1wk": 52, "1h": 252 * 6.5, "30m": 252 * 13, "15m": 252 * 26, "5m": 252 * 78}


def drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1.0


def compute(equity: pd.Series, trades: pd.DataFrame, interval: str = "1d",
            benchmark: pd.Series | None = None, rf: float = 0.0) -> dict[str, float]:
    ppy = PERIODS.get(interval, 252)
    eq = equity.dropna()
    out: dict[str, float] = {}
    if len(eq) < 2:
        return out
    rets = eq.pct_change().dropna()
    total = eq.iloc[-1] / eq.iloc[0] - 1
    days = max(1, (eq.index[-1] - eq.index[0]).days)
    years = days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1 if eq.iloc[-1] > 0 else -1.0
    vol = rets.std() * math.sqrt(ppy)
    ex = rets - rf / ppy
    sharpe = ex.mean() / rets.std() * math.sqrt(ppy) if rets.std() > 0 else 0.0
    downside = rets[rets < 0].std()
    sortino = ex.mean() / downside * math.sqrt(ppy) if downside and downside > 0 else 0.0
    dd = drawdown(eq)
    mdd = dd.min()
    out.update({
        "Total return %": total * 100,
        "CAGR %": cagr * 100,
        "Volatility %": vol * 100,
        "Sharpe": sharpe,
        "Sortino": sortino,
        "Max drawdown %": mdd * 100,
        "Calmar": cagr / abs(mdd) if mdd < 0 else 0.0,
        "Final equity": eq.iloc[-1],
    })
    # longest drawdown in days
    under = dd < 0
    longest, start = 0, None
    for ts, u in under.items():
        if u and start is None:
            start = ts
        elif not u and start is not None:
            longest = max(longest, (ts - start).days)
            start = None
    if start is not None:
        longest = max(longest, (eq.index[-1] - start).days)
    out["Longest drawdown (days)"] = longest

    if benchmark is not None and len(benchmark.dropna()) > 1:
        b = benchmark.dropna()
        out["Benchmark return %"] = (b.iloc[-1] / b.iloc[0] - 1) * 100
        br = b.pct_change().reindex(rets.index).fillna(0)
        if br.var() > 0:
            beta = np.cov(rets, br)[0, 1] / br.var()
            out["Beta"] = beta
            out["Alpha % (ann.)"] = (rets.mean() - beta * br.mean()) * ppy * 100

    closed = trades.dropna(subset=["realized_pnl"]) if trades is not None and len(trades) else pd.DataFrame()
    n = len(closed)
    out["Closed trades"] = n
    if n:
        pnl = closed["realized_pnl"]
        wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
        out["Win rate %"] = len(wins) / n * 100
        out["Avg trade P&L"] = pnl.mean()
        out["Avg win"] = wins.mean() if len(wins) else 0.0
        out["Avg loss"] = losses.mean() if len(losses) else 0.0
        gl = -losses.sum()
        out["Profit factor"] = wins.sum() / gl if gl > 0 else float("inf")
    if trades is not None and len(trades):
        out["Commissions"] = trades["commission"].sum()
    return out


def monthly_returns(equity: pd.Series) -> pd.DataFrame:
    m = equity.resample("ME").last().pct_change().dropna() * 100
    if m.empty:
        return pd.DataFrame()
    table = pd.DataFrame({"year": m.index.year, "month": m.index.month, "ret": m.values})
    pivot = table.pivot(index="year", columns="month", values="ret")
    pivot.columns = [calendar.month_abbr[int(c)] for c in pivot.columns]
    yearly = equity.resample("YE").last()
    yr = (yearly / yearly.shift(1).fillna(equity.iloc[0]) - 1) * 100
    yr.index = yr.index.year
    pivot["Year"] = yr.reindex(pivot.index)
    return pivot

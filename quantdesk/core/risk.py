"""Risk statistics computed from a backtest's equity curve (plain pandas/numpy)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import metrics as metrics_mod


def bar_returns(equity: pd.Series) -> pd.Series:
    return equity.pct_change().dropna()


def var_cvar(rets: pd.Series, level: float = 0.95) -> tuple[float, float]:
    """Historical value-at-risk and expected shortfall, as (negative) fractions of equity.

    VaR 95% is the loss that was exceeded on 5% of bars; CVaR is the average loss on those bars.
    """
    if len(rets) < 20:
        return float("nan"), float("nan")
    q = rets.quantile(1 - level)
    tail = rets[rets <= q]
    return float(q), float(tail.mean()) if len(tail) else float(q)


def rolling_sharpe(rets: pd.Series, window: int = 60, interval: str = "1d") -> pd.Series:
    ppy = metrics_mod.PERIODS.get(interval, 252)
    sd = rets.rolling(window).std()
    return (rets.rolling(window).mean() / sd.replace(0, np.nan)) * math.sqrt(ppy)


def rolling_volatility(rets: pd.Series, window: int = 60, interval: str = "1d") -> pd.Series:
    ppy = metrics_mod.PERIODS.get(interval, 252)
    return rets.rolling(window).std() * math.sqrt(ppy) * 100


def longest_losing_streak(rets: pd.Series) -> int:
    best = cur = 0
    for r in rets.values:
        cur = cur + 1 if r < 0 else 0
        best = max(best, cur)
    return best


def drawdown_periods(equity: pd.Series, top: int = 5) -> pd.DataFrame:
    """The deepest drawdown episodes: peak date, trough, recovery date, depth and length."""
    eq = equity.dropna()
    if len(eq) < 2:
        return pd.DataFrame(columns=["Peak", "Trough", "Recovered", "Depth %", "Days"])
    idx = eq.index
    below = (eq < eq.cummax()).values
    rows, start = [], None
    for i, u in enumerate(below):
        if u and start is None:
            start = max(i - 1, 0)           # last bar at the old high
        elif not u and start is not None:
            rows.append(_episode(eq, start, i))
            start = None
    if start is not None:
        rows.append(_episode(eq, start, None))
    df = pd.DataFrame(rows, columns=["Peak", "Trough", "Recovered", "Depth %", "Days"])
    return df.sort_values("Depth %").head(top).reset_index(drop=True)


def _episode(eq: pd.Series, start: int, end: int | None) -> tuple:
    seg = eq.iloc[start:end]
    trough_ts = seg.idxmin()
    depth = (seg.min() / eq.iloc[start] - 1) * 100
    last = eq.index[end] if end is not None else eq.index[-1]
    return (eq.index[start], trough_ts, eq.index[end] if end is not None else pd.NaT,
            depth, (last - eq.index[start]).days)


def exposure(equity_df: pd.DataFrame) -> dict[str, float]:
    """How much of the time and capital was actually at work."""
    invested = ((equity_df["stock_value"].abs() > 1e-9) | (equity_df["option_value"].abs() > 1e-9))
    out = {"Time invested %": float(invested.mean() * 100)}
    eq = equity_df["equity"].replace(0, np.nan)
    out["Avg stock exposure % of equity"] = float((equity_df["stock_value"] / eq).abs().mean() * 100)
    out["Avg capital reserved for options %"] = float((equity_df["margin_reserved"] / eq).mean() * 100)
    return out


def summary(equity_df: pd.DataFrame, interval: str = "1d") -> dict[str, float | str]:
    """Everything the Risk report tab shows in its statistics table."""
    eq = equity_df["equity"]
    rets = bar_returns(eq)
    v, c = var_cvar(rets)
    dd = equity_df["drawdown"] * 100 if "drawdown" in equity_df else (eq / eq.cummax() - 1) * 100
    out: dict[str, float | str] = {
        "Best bar %": float(rets.max() * 100) if len(rets) else float("nan"),
        "Worst bar %": float(rets.min() * 100) if len(rets) else float("nan"),
        "Positive bars %": float((rets > 0).mean() * 100) if len(rets) else float("nan"),
        "VaR 95% (1 bar) %": v * 100,
        "CVaR 95% (1 bar) %": c * 100,
        "Skewness": float(rets.skew()) if len(rets) > 2 else float("nan"),
        "Excess kurtosis": float(rets.kurt()) if len(rets) > 3 else float("nan"),
        "Ulcer index": float(math.sqrt((dd ** 2).mean())),
        "Longest losing streak (bars)": longest_losing_streak(rets),
    }
    out.update(exposure(equity_df))
    return out

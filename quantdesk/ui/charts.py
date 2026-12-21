"""Matplotlib chart builders for results."""
from __future__ import annotations

import matplotlib.dates as mdates
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

from . import theme


def _money(x, _pos=None):
    if abs(x) >= 1e6:
        return f"${x/1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"${x/1e3:.0f}k"
    return f"${x:.0f}"


def _date_axis(ax):
    loc = mdates.AutoDateLocator(minticks=4, maxticks=8)
    ax.xaxis.set_major_locator(loc)
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))


def equity_chart(fig, result) -> None:
    eq = result.equity
    gs = fig.add_gridspec(2, 1, height_ratios=[3, 1], hspace=0.08)
    ax = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax)
    if "benchmark" in eq:
        ax.plot(eq.index, eq["benchmark"], color=theme.BENCH, lw=1.1,
                label=f"Buy & hold {result.config.benchmark or result.config.symbols[0]}")
    ax.plot(eq.index, eq["equity"], color=theme.ACCENT, lw=1.8, label="Strategy")
    ax.axhline(result.config.initial_cash, color=theme.BORDER, lw=0.8, ls="--")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(_money))
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, borderaxespad=0.2)
    ax.set_title("Equity", loc="left", color=theme.TEXT, fontsize=10, fontweight="bold")
    ax.tick_params(labelbottom=False)
    dd = eq["drawdown"] * 100
    ax2.fill_between(dd.index, dd.values, 0, color=theme.DOWN, alpha=0.35, lw=0)
    ax2.plot(dd.index, dd.values, color=theme.DOWN, lw=0.8)
    ax2.set_ylabel("Drawdown %")
    _date_axis(ax2)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.93, bottom=0.08)


def _x(dates):
    """Matplotlib date numbers for a sequence of timestamps."""
    return mdates.date2num(pd.DatetimeIndex(pd.to_datetime(dates)).to_pydatetime())


def _candles(ax, df: pd.DataFrame) -> None:
    x = _x(df.index)
    o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
    up = c >= o
    colors = np.where(up, theme.UP, theme.DOWN)
    step = float(np.median(np.diff(x))) if len(x) > 1 else 1.0
    ax.vlines(x, l, h, colors=colors, lw=0.8, zorder=2)
    body = np.maximum(np.abs(c - o), (h - l).mean() * 0.02 + 1e-9)   # keep flat bars visible
    ax.bar(x, body, bottom=np.minimum(o, c), width=step * 0.7, color=colors, linewidth=0, zorder=3)


def price_chart(fig, result, symbol: str, style: str = "candles") -> None:
    """Price with trade markers. ``style`` is "candles" (with volume) or "line"."""
    df = result.prices.get(symbol)
    if df is None or df.empty:
        ax = fig.add_subplot(111)
        ax.text(0.5, 0.5, "No data", ha="center", va="center", transform=ax.transAxes)
        return
    candles = style == "candles"
    if candles:
        gs = fig.add_gridspec(2, 1, height_ratios=[5, 1], hspace=0.05)
        ax = fig.add_subplot(gs[0])
        vol = fig.add_subplot(gs[1], sharex=ax)
        _candles(ax, df)
        x = _x(df.index)
        vcol = np.where(df["close"].values >= df["open"].values, theme.UP, theme.DOWN)
        step = float(np.median(np.diff(x))) if len(x) > 1 else 1.0
        vol.bar(x, df["volume"].values, width=step * 0.7, color=vcol, alpha=0.55, linewidth=0)
        vol.set_ylabel("Volume")
        vol.yaxis.set_major_formatter(mticker.FuncFormatter(
            lambda v, _p: f"{v/1e6:.0f}M" if v >= 1e6 else (f"{v/1e3:.0f}k" if v >= 1e3 else f"{v:.0f}")))
        ax.tick_params(labelbottom=False)
        ax.margins(x=0.01)
    else:
        ax = fig.add_subplot(111)
        ax.plot(_x(df.index), df["close"], color=theme.TEXT, lw=1.0, alpha=0.85, label=symbol)
    f = result.fills
    if len(f):
        f = f[f["symbol"] == symbol].copy()
        f["date"] = pd.to_datetime(f["date"])
        span = float(df["high"].max() - df["low"].min()) or 1.0
        pad = span * 0.02

        def y_at(dates, col, sign=0):
            return df[col].reindex(pd.DatetimeIndex(dates), method="nearest").values + sign * pad

        stock = f[f["kind"] == "stock"]
        for side, col, mk, lab in (("BUY", theme.UP, "^", "Buy shares"), ("SELL", theme.DOWN, "v", "Sell shares")):
            sel = stock[stock["side"] == side]
            if len(sel):
                # in candle view keep arrows clear of the candle: buys under the low, sells over the high
                y = (y_at(sel["date"], "low" if side == "BUY" else "high", -1 if side == "BUY" else 1)
                     if candles else y_at(sel["date"], "close"))
                ax.scatter(_x(sel["date"]), y, marker=mk, color=col if not candles else theme.TEXT,
                           s=46, zorder=6, label=lab, edgecolors=col if candles else "none", linewidths=1.2)
        opt = f[(f["kind"] == "option") & (f["multiplier"] > 1)]
        if len(opt):
            first = opt.drop_duplicates(subset=["date", "tag"])
            ax.scatter(_x(first["date"]), y_at(first["date"], "high", 2) if candles else y_at(first["date"], "close"),
                       marker="D", s=22, color=theme.OPTION, zorder=5, label="Option trade", edgecolors="none")
        asg = f[f["kind"].isin(["assignment", "exercise"]) & (f["multiplier"] == 1)]
        if len(asg):
            ax.scatter(_x(asg["date"]), y_at(asg["date"], "low", -2) if candles else y_at(asg["date"], "close"),
                       marker="X", s=60, color=theme.ASSIGN, zorder=7, label="Assignment / exercise",
                       edgecolors="none")
    ax.set_title(f"{symbol} price & trades", loc="left", color=theme.TEXT, fontsize=10, fontweight="bold")
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=5, borderaxespad=0.2, handletextpad=0.3)
    _date_axis(vol if candles else ax)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.93, bottom=0.08)

"""Matplotlib chart builders for results."""
from __future__ import annotations

import matplotlib.dates as mdates
import matplotlib.ticker as mticker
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


def price_chart(fig, result, symbol: str) -> None:
    df = result.prices.get(symbol)
    ax = fig.add_subplot(111)
    if df is None or df.empty:
        ax.text(0.5, 0.5, "No data", ha="center", va="center", transform=ax.transAxes)
        return
    ax.plot(df.index, df["close"], color=theme.TEXT, lw=1.0, alpha=0.85, label=symbol)
    f = result.fills
    if len(f):
        f = f[f["symbol"] == symbol].copy()
        f["date"] = pd.to_datetime(f["date"])
        close = df["close"]

        def y_at(dates):
            return close.reindex(pd.DatetimeIndex(dates), method="nearest").values

        stock = f[f["kind"] == "stock"]
        for side, col, mk, lab in (("BUY", theme.UP, "^", "Buy shares"), ("SELL", theme.DOWN, "v", "Sell shares")):
            s = stock[stock["side"] == side]
            if len(s):
                ax.scatter(s["date"], y_at(s["date"]), marker=mk, color=col, s=46, zorder=5,
                           label=lab, edgecolors="none")
        opt = f[(f["kind"] == "option") & (f["multiplier"] > 1)]
        if len(opt):
            first = opt.drop_duplicates(subset=["date", "tag"])
            ax.scatter(first["date"], y_at(first["date"]), marker="D", s=22, color=theme.OPTION, zorder=4,
                       label="Option trade", edgecolors="none")
        asg = f[f["kind"].isin(["assignment", "exercise"]) & (f["multiplier"] == 1)]
        if len(asg):
            ax.scatter(asg["date"], y_at(asg["date"]), marker="X", s=60, color=theme.ASSIGN, zorder=6,
                       label="Assignment / exercise", edgecolors="none")
    ax.set_title(f"{symbol} price & trades", loc="left", color=theme.TEXT, fontsize=10, fontweight="bold")
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=5, borderaxespad=0.2, handletextpad=0.3)
    _date_axis(ax)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.93, bottom=0.08)

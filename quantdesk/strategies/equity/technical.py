"""Built-in equity strategies. Capital is split equally across the symbols."""
from __future__ import annotations

import math

from quantdesk.core import (BoolParam, ChoiceParam, FloatParam, IntParam, Strategy,
                            register_strategy)
from quantdesk.strategies.indicators import atr, ema, rsi, sma

ALLOC = FloatParam("allocation", 1.0, "Capital allocation", "Fraction of equity deployed, split across symbols",
                   min=0.01, max=1.0, step=0.05)


def weight(ctx, allocation: float) -> float:
    return allocation / max(1, len(ctx.symbols))


@register_strategy
class BuyAndHold(Strategy):
    key = "buy_hold"
    name = "Buy & Hold"
    category = "Equity"
    description = "Buys on the first bar and holds. Use as a baseline."
    params = [ALLOC]

    def on_bar(self, ctx):
        if ctx.bar_index == 0:
            for s in ctx.symbols:
                ctx.order_target_percent(s, weight(ctx, self.p.allocation), "entry")


@register_strategy
class MovingAverageCross(Strategy):
    key = "ma_cross"
    name = "Moving-average crossover"
    category = "Equity"
    description = ("Long while the fast moving average is above the slow one; flat (or short) otherwise. "
                   "Trades only when the signal flips.")
    params = [
        IntParam("fast", 20, "Fast period", min=2, max=400),
        IntParam("slow", 100, "Slow period", min=3, max=600),
        ChoiceParam("ma_type", "SMA", "Average type", choices=["SMA", "EMA"]),
        BoolParam("short_when_below", False, "Go short when below",
                  "Requires 'Allow short selling' in the backtest settings"),
        ALLOC,
    ]

    def warmup_bars(self):
        return self.p.slow + 5

    def on_bar(self, ctx):
        f = ema if self.p.ma_type == "EMA" else sma
        w = weight(ctx, self.p.allocation)
        for s in ctx.symbols:
            if not ctx.has_data(s):
                continue
            c = ctx.history(s, "close", self.p.slow * 3 if self.p.ma_type == "EMA" else self.p.slow + 1)
            if len(c) < self.p.slow:
                continue
            fast, slow = f(c, self.p.fast).iloc[-1], f(c, self.p.slow).iloc[-1]
            sig = 1 if fast > slow else (-1 if self.p.short_when_below else 0)
            if ctx.state.get(s) != sig:
                ctx.state[s] = sig
                ctx.order_target_percent(s, sig * w, "cross up" if sig > 0 else "cross down")


@register_strategy
class RsiMeanReversion(Strategy):
    key = "rsi_reversion"
    name = "RSI mean reversion"
    category = "Equity"
    description = ("Buys when RSI drops below the oversold level (optionally only above a long-term trend "
                   "average) and sells when RSI recovers or after a maximum holding period.")
    params = [
        IntParam("rsi_period", 14, "RSI period", min=2, max=100),
        FloatParam("oversold", 30, "Buy below RSI", min=1, max=99, step=1),
        FloatParam("exit_level", 55, "Sell above RSI", min=1, max=99, step=1),
        IntParam("trend_filter", 200, "Trend filter SMA (0 = off)", min=0, max=500),
        IntParam("max_hold", 20, "Max holding bars (0 = off)", min=0, max=1000),
        ALLOC,
    ]

    def warmup_bars(self):
        return max(self.p.trend_filter, self.p.rsi_period * 5) + 5

    def on_bar(self, ctx):
        w = weight(ctx, self.p.allocation)
        for s in ctx.symbols:
            if not ctx.has_data(s):
                continue
            c = ctx.history(s, "close", max(self.p.trend_filter, self.p.rsi_period * 5) + 1)
            r = rsi(c, self.p.rsi_period).iloc[-1]
            held = ctx.position(s) > 0
            if not held:
                trend_ok = self.p.trend_filter == 0 or (
                    len(c) >= self.p.trend_filter and c.iloc[-1] > c.iloc[-self.p.trend_filter:].mean())
                if r < self.p.oversold and trend_ok:
                    ctx.order_target_percent(s, w, f"RSI {r:.0f}")
                    ctx.state[s] = ctx.bar_index
            else:
                held_for = ctx.bar_index - ctx.state.get(s, ctx.bar_index)
                if r > self.p.exit_level or (self.p.max_hold and held_for >= self.p.max_hold):
                    ctx.close_position(s, f"exit RSI {r:.0f}")


@register_strategy
class MomentumRotation(Strategy):
    key = "momentum_rotation"
    name = "Momentum rotation"
    category = "Equity"
    description = ("Every N bars ranks the symbols by trailing return (skipping the most recent month) "
                   "and holds the top N. With the absolute filter on, only positive-momentum names "
                   "are held; the rest sits in cash. Works best with several symbols, e.g. sector ETFs.")
    params = [
        IntParam("lookback", 126, "Lookback bars", min=5, max=600),
        IntParam("skip", 21, "Skip recent bars", min=0, max=100),
        IntParam("top_n", 2, "Hold top N", min=1, max=50),
        IntParam("rebalance_every", 21, "Rebalance every N bars", min=1, max=252),
        BoolParam("absolute_filter", True, "Require positive momentum"),
        ALLOC,
    ]

    def warmup_bars(self):
        return self.p.lookback + self.p.skip + 2

    def on_bar(self, ctx):
        if ctx.bar_index % self.p.rebalance_every != 0:
            return
        scores = {}
        for s in ctx.symbols:
            c = ctx.history(s, "close", self.p.lookback + self.p.skip + 1)
            if len(c) < self.p.lookback + self.p.skip + 1:
                continue
            scores[s] = c.iloc[-1 - self.p.skip] / c.iloc[0] - 1
        ranked = sorted(scores, key=scores.get, reverse=True)
        picks = [s for s in ranked[: self.p.top_n] if not self.p.absolute_filter or scores[s] > 0]
        w = self.p.allocation / self.p.top_n
        for s in ctx.symbols:  # sells first so cash is free for buys at the next open
            if s not in picks and ctx.position(s) != 0:
                ctx.close_position(s, "rotate out")
        for s in picks:
            ctx.order_target_percent(s, w, f"mom {scores[s]*100:.1f}%", tolerance=0.05)


@register_strategy
class DonchianBreakout(Strategy):
    key = "donchian_breakout"
    name = "Donchian breakout"
    category = "Equity"
    description = ("Turtle-style trend following: buy a close above the N-bar high, exit on a close "
                   "below the M-bar low. Optional ATR position sizing risks a fixed % of equity.")
    params = [
        IntParam("entry_bars", 55, "Entry channel", min=5, max=400),
        IntParam("exit_bars", 20, "Exit channel", min=2, max=400),
        FloatParam("risk_pct", 1.0, "Risk per trade % (0 = fixed weight)", min=0, max=10, step=0.25),
        FloatParam("atr_mult", 2.0, "ATR stop multiple", min=0.5, max=10, step=0.5),
        ALLOC,
    ]

    def warmup_bars(self):
        return max(self.p.entry_bars, self.p.exit_bars) + 20

    def on_bar(self, ctx):
        w = weight(ctx, self.p.allocation)
        n = max(self.p.entry_bars, self.p.exit_bars) + 20
        for s in ctx.symbols:
            if not ctx.has_data(s):
                continue
            hi, lo, c = ctx.history(s, "high", n), ctx.history(s, "low", n), ctx.history(s, "close", n)
            if len(c) < self.p.entry_bars + 1:
                continue
            upper = hi.iloc[-self.p.entry_bars - 1:-1].max()
            lower = lo.iloc[-self.p.exit_bars - 1:-1].min()
            px = c.iloc[-1]
            if ctx.position(s) <= 0 and px > upper:
                if self.p.risk_pct > 0:
                    a = atr(hi, lo, c).iloc[-1]
                    shares = math.floor(ctx.equity * self.p.risk_pct / 100 / (self.p.atr_mult * a)) if a > 0 else 0
                    shares = min(shares, math.floor(ctx.equity * w / px))
                    ctx.order_target_shares(s, shares, "breakout")
                else:
                    ctx.order_target_percent(s, w, "breakout")
            elif ctx.position(s) > 0 and px < lower:
                ctx.close_position(s, "channel exit")

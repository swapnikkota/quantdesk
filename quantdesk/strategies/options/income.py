"""Built-in options income strategies.

Option prices come from the data source when it has them (Alpaca, 2024+) and
otherwise from Black-Scholes on realized volatility (see the Options model
settings). Contracts are 100 shares and settle physically at expiry by default.
"""
from __future__ import annotations

import math

from quantdesk.core import (BoolParam, ChoiceParam, FloatParam, IntParam, Strategy,
                            register_strategy)

ALLOC = FloatParam("allocation", 1.0, "Capital allocation", "Fraction of equity used, split across symbols",
                   min=0.01, max=1.0, step=0.05)
EXPIRY = ChoiceParam("expiry_style", "monthly", "Expiry cycle", choices=["weekly", "monthly"])


def _weight(ctx, alloc):
    return alloc / max(1, len(ctx.symbols))


@register_strategy
class CoveredCall(Strategy):
    key = "covered_call"
    name = "Covered call"
    category = "Options"
    description = ("Holds shares in 100-share lots and writes one call per lot at the target delta. "
                   "Buys back early at the profit target, rolls near expiry, and re-buys shares if "
                   "they are called away.")
    params = [
        ALLOC,
        FloatParam("call_delta", 0.30, "Call delta", min=0.05, max=0.9, step=0.05),
        IntParam("dte", 30, "Days to expiry", min=1, max=365),
        EXPIRY,
        FloatParam("take_profit_pct", 50, "Buy back at % profit (0 = hold)", min=0, max=100, step=5),
        IntParam("roll_dte", 0, "Roll at DTE (0 = let expire)", min=0, max=60),
    ]

    def warmup_bars(self):
        return 30

    def on_bar(self, ctx):
        for s in ctx.symbols:
            if not ctx.has_data(s) or ctx.has_pending(s):
                continue
            px = ctx.close(s)
            shares = ctx.position(s)
            calls = [h for h in ctx.option_positions(s) if h.qty < 0 and h.contract.right == "C"]
            lots = math.floor(ctx.equity * _weight(ctx, self.p.allocation) / (px * 100))
            if not calls and shares < lots * 100:
                ctx.order_target_shares(s, lots * 100, "buy lots")
                continue
            for h in calls:
                if h.dte <= 0:  # expires tonight; an order now would fill after expiry
                    continue
                tp = self.p.take_profit_pct and h.pnl_pct >= self.p.take_profit_pct
                roll = self.p.roll_dte and 0 < h.dte <= self.p.roll_dte
                if tp or roll:
                    new = ctx.find_option(s, "C", self.p.dte, delta=self.p.call_delta,
                                          expiry_style=self.p.expiry_style)
                    ctx.trade_combo([(h.contract, -h.qty), (new, h.qty)],
                                    f"roll ({'profit' if tp else 'dte'})")
            covered = sum(-h.qty for h in calls)
            free_lots = int(shares // 100 - covered)
            if not calls and free_lots > 0:
                c = ctx.find_option(s, "C", self.p.dte, delta=self.p.call_delta,
                                    expiry_style=self.p.expiry_style)
                ctx.trade_option(c, -free_lots, "write call")


@register_strategy
class WheelStrategy(Strategy):
    key = "wheel"
    name = "Cash-secured puts / wheel"
    category = "Options"
    description = ("Sells cash-secured puts at the target delta. If assigned, either sells covered calls "
                   "on the shares until they are called away (the wheel) or sells the shares at once.")
    params = [
        ALLOC,
        FloatParam("put_delta", 0.30, "Put delta", min=0.05, max=0.9, step=0.05),
        FloatParam("call_delta", 0.30, "Call delta (wheel)", min=0.05, max=0.9, step=0.05),
        IntParam("dte", 30, "Days to expiry", min=1, max=365),
        EXPIRY,
        FloatParam("take_profit_pct", 50, "Buy back at % profit (0 = hold)", min=0, max=100, step=5),
        BoolParam("wheel", True, "Sell calls after assignment"),
    ]

    def warmup_bars(self):
        return 30

    def on_bar(self, ctx):
        for s in ctx.symbols:
            if not ctx.has_data(s) or ctx.has_pending(s):
                continue
            shares = ctx.position(s)
            shorts = [h for h in ctx.option_positions(s) if h.qty < 0]
            for h in shorts:
                if h.dte > 0 and self.p.take_profit_pct and h.pnl_pct >= self.p.take_profit_pct:
                    ctx.close_option(h.contract, "take profit")
            if shorts:
                continue
            if shares % 100:
                ctx.order_target_shares(s, shares - shares % 100, "odd lot")
            if shares >= 100:
                if self.p.wheel:
                    c = ctx.find_option(s, "C", self.p.dte, delta=self.p.call_delta,
                                        expiry_style=self.p.expiry_style)
                    ctx.trade_option(c, -int(shares // 100), "wheel call")
                else:
                    ctx.close_position(s, "sell assigned")
                continue
            if shares < 0:
                ctx.close_position(s, "cover")
                continue
            p = ctx.find_option(s, "P", self.p.dte, delta=self.p.put_delta, expiry_style=self.p.expiry_style)
            budget = ctx.equity * _weight(ctx, self.p.allocation)
            n = math.floor(min(budget, ctx.buying_power) / (p.strike * 100))
            if n > 0:
                ctx.trade_option(p, -n, "sell put")


@register_strategy
class IronCondor(Strategy):
    key = "iron_condor"
    name = "Iron condor"
    category = "Options"
    description = ("Sells an out-of-the-money put spread and call spread on the same expiry. Sized so the "
                   "maximum loss is a fixed % of equity. Exits at the profit target, the stop loss, or "
                   "at the exit DTE, then opens a new condor.")
    params = [
        FloatParam("short_delta", 0.16, "Short strikes delta", min=0.03, max=0.5, step=0.01),
        FloatParam("wing_width_pct", 5.0, "Wing width (% of spot)", min=0.5, max=30, step=0.5),
        IntParam("dte", 45, "Days to expiry", min=5, max=365),
        EXPIRY,
        FloatParam("risk_pct", 10.0, "Max loss % of equity", min=0.5, max=100, step=0.5),
        FloatParam("take_profit_pct", 50, "Take profit (% of credit)", min=0, max=100, step=5),
        FloatParam("stop_loss_pct", 200, "Stop loss (% of credit, 0 = off)", min=0, max=1000, step=25),
        IntParam("exit_dte", 21, "Close at DTE (0 = hold to expiry)", min=0, max=200),
    ]

    def warmup_bars(self):
        return 30

    def on_bar(self, ctx):
        for s in ctx.symbols:
            if not ctx.has_data(s) or ctx.has_pending(s):
                continue
            if ctx.position(s) != 0:  # partial assignment left shares behind
                ctx.close_position(s, "flatten assignment")
                continue
            legs = ctx.option_positions(s)
            if legs:
                credit = -sum(h.qty * h.avg_price for h in legs)   # per share, positive for a condor
                cost = -sum(h.qty * h.mid for h in legs)            # cost to close now
                pnl = credit - cost
                dte = min(h.dte for h in legs)
                reason = None
                if credit > 0 and self.p.take_profit_pct and pnl >= credit * self.p.take_profit_pct / 100:
                    reason = "take profit"
                elif credit > 0 and self.p.stop_loss_pct and -pnl >= credit * self.p.stop_loss_pct / 100:
                    reason = "stop loss"
                elif self.p.exit_dte and dte <= self.p.exit_dte:
                    reason = "exit dte"
                if reason and dte > 0:
                    ctx.trade_combo([(h.contract, -h.qty) for h in legs], reason)
                continue
            spot = ctx.close(s)
            width = spot * self.p.wing_width_pct / 100
            sp = ctx.find_option(s, "P", self.p.dte, delta=self.p.short_delta, expiry_style=self.p.expiry_style)
            sc = ctx.find_option(s, "C", self.p.dte, delta=self.p.short_delta, expiry_style=self.p.expiry_style)
            lp = ctx.find_option(s, "P", self.p.dte, strike=sp.strike - width, expiry_style=self.p.expiry_style)
            lc = ctx.find_option(s, "C", self.p.dte, strike=sc.strike + width, expiry_style=self.p.expiry_style)
            if lp.strike >= sp.strike or lc.strike <= sc.strike:
                continue
            credit = (ctx.option_price(sp) + ctx.option_price(sc)
                      - ctx.option_price(lp) - ctx.option_price(lc))
            max_loss = (max(sp.strike - lp.strike, lc.strike - sc.strike) - credit) * 100
            if credit <= 0.05 or max_loss <= 0:
                continue
            budget = ctx.equity * self.p.risk_pct / 100
            n = math.floor(min(budget, ctx.buying_power * 0.95) / max_loss)
            if n > 0:
                ctx.trade_combo([(sp, -n), (sc, -n), (lp, n), (lc, n)], f"open condor cr {credit:.2f}")

"""Example strategy plugin: Bollinger-band mean reversion with an optional protective put.

Copy this file into ~/.quantdesk/plugins/ (Plugins > Open plugins folder) and
choose Plugins > Reload plugins. It shows up under the "Examples" category.
"""
from quantdesk.core import BoolParam, FloatParam, IntParam, Strategy, register_strategy
from quantdesk.strategies.indicators import bollinger


@register_strategy
class BollingerReversion(Strategy):
    key = "example_bollinger"
    name = "Bollinger reversion (example plugin)"
    category = "Examples"
    description = ("Buys when the close falls below the lower Bollinger band and exits at the middle band. "
                   "Optionally buys a protective put for each 100 shares while in the trade.")
    params = [
        IntParam("period", 20, "Band period", min=5, max=200),
        FloatParam("width", 2.0, "Band width (std devs)", min=0.5, max=4, step=0.1),
        BoolParam("hedge", False, "Buy protective puts"),
        FloatParam("put_delta", 0.20, "Put delta", min=0.05, max=0.5, step=0.05),
        FloatParam("allocation", 1.0, "Capital allocation", min=0.05, max=1, step=0.05),
    ]

    def warmup_bars(self):
        return self.p.period + 1

    def on_bar(self, ctx):
        w = self.p.allocation / len(ctx.symbols)
        for s in ctx.symbols:
            if ctx.has_pending(s):
                continue
            c = ctx.history(s, "close", self.p.period + 1)
            if len(c) < self.p.period:
                continue
            lower, mid, _ = bollinger(c, self.p.period, self.p.width)
            px = c.iloc[-1]
            puts = [h for h in ctx.option_positions(s) if h.qty > 0 and h.contract.right == "P"]
            if ctx.position(s) <= 0 and px < lower.iloc[-1]:
                ctx.order_target_percent(s, w * (0.97 if self.p.hedge else 1.0), "below band")
            elif ctx.position(s) > 0:
                if px > mid.iloc[-1]:
                    ctx.close_position(s, "back to mid")
                    for h in puts:
                        ctx.close_option(h.contract, "unwind hedge")
                elif self.p.hedge and not puts and ctx.position(s) >= 100:
                    put = ctx.find_option(s, "P", dte=30, delta=self.p.put_delta)
                    ctx.trade_option(put, int(ctx.position(s) // 100), "protective put")

def strategy_template(key: str, name: str) -> str:
    return f'''"""{name} - QuantDesk strategy plugin.

Edit on_bar(), save, then Plugins > Reload plugins (Ctrl+Shift+R).
Context API (ctx):
  data      ctx.symbols, ctx.today, ctx.close(sym), ctx.history(sym, "close", n)
  account   ctx.equity, ctx.cash, ctx.buying_power, ctx.position(sym)
  equities  ctx.order_target_percent(sym, 0.5), ctx.buy(sym, qty), ctx.sell(sym, qty)
  options   c = ctx.find_option(sym, "P", dte=30, delta=0.25)
            ctx.option_price(c), ctx.option_delta(c), ctx.option_positions(sym)
            ctx.trade_option(c, -1)          # sell 1 contract
            ctx.trade_combo([(c1, -1), (c2, 1)])
  misc      ctx.state (dict that persists across bars), ctx.log("message")
Orders fill at the next bar's open by default.
"""
from quantdesk.core import FloatParam, IntParam, Strategy, register_strategy


@register_strategy
class {"".join(w.capitalize() for w in key.split("_"))}(Strategy):
    key = "{key}"
    name = "{name}"
    category = "Custom"
    description = "Describe what the strategy does here."
    params = [
        IntParam("lookback", 50, "Lookback bars", min=2, max=500),
        FloatParam("allocation", 1.0, "Capital allocation", min=0.0, max=1.0, step=0.05),
    ]

    def warmup_bars(self):
        return self.p.lookback + 1

    def on_bar(self, ctx):
        weight = self.p.allocation / len(ctx.symbols)
        for sym in ctx.symbols:
            closes = ctx.history(sym, "close", self.p.lookback)
            if len(closes) < self.p.lookback:
                continue
            if closes.iloc[-1] > closes.mean():
                ctx.order_target_percent(sym, weight, "above average", tolerance=0.05)
            elif ctx.position(sym) > 0:
                ctx.close_position(sym, "below average")
'''

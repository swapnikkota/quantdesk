"""Strategy base class.

A strategy declares ``params`` and implements ``on_bar(ctx)``. Everything it
can see or do goes through the ``Context`` (see ``engine.Context``)::

    @register_strategy
    class MyStrategy(Strategy):
        key = "my_strategy"
        name = "My strategy"
        category = "Equity"
        params = [IntParam("lookback", 20, min=2)]

        def warmup_bars(self):
            return self.p.lookback

        def on_bar(self, ctx):
            for sym in ctx.symbols:
                closes = ctx.history(sym, "close", self.p.lookback)
                ...
                ctx.order_target_percent(sym, 0.5)
"""
from __future__ import annotations

from .params import Configurable


class Strategy(Configurable):
    key = "strategy"
    name = "Strategy"
    category = "Equity"      # "Equity", "Options" or anything a plugin wants
    description = ""

    def warmup_bars(self) -> int:
        """Bars of history needed before the first trade (fetched before start)."""
        return 0

    def on_start(self, ctx) -> None:
        pass

    def on_bar(self, ctx) -> None:
        raise NotImplementedError

    def on_fill(self, ctx, fill) -> None:
        pass

    def on_finish(self, ctx) -> None:
        pass

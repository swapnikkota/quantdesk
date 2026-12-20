import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantdesk.core import (REGISTRY, BacktestConfig, Engine, OptionContract, Strategy, bs_price,
                            run_backtest)
from quantdesk.core.portfolio import Portfolio

REGISTRY.load_builtins()
ROOT = Path(__file__).resolve().parents[1]


def frame(closes, start="2024-01-01", opens=None):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, float)
    o = np.asarray(opens, float) if opens is not None else c
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.5, "low": np.minimum(o, c) - 0.5,
                         "close": c, "volume": 1e6}, index=idx)


# ---------------------------------------------------------------- pricing
def test_put_call_parity():
    S, K, T, r, v = 100, 95, 0.5, 0.04, 0.3
    c, p = bs_price(S, K, T, r, v, "C"), bs_price(S, K, T, r, v, "P")
    assert c - p == pytest.approx(S - K * math.exp(-r * T), abs=1e-9)


def test_expired_option_is_intrinsic():
    assert bs_price(110, 100, 0, 0.04, 0.3, "C") == 10
    assert bs_price(110, 100, 0, 0.04, 0.3, "P") == 0


def test_occ_symbol():
    c = OptionContract("SPY", date(2024, 3, 15), 512.5, "C")
    assert c.occ_symbol == "SPY240315C00512500"


# ---------------------------------------------------------------- portfolio
def test_realized_pnl_and_flip():
    pf = Portfolio(10_000)
    pf.apply(date(2024, 1, 1), "X", 10, 100)
    f = pf.apply(date(2024, 1, 2), "X", -15, 110)
    assert f.realized_pnl == pytest.approx(100)
    assert pf.qty("X") == -5 and pf.positions["X"].avg_price == 110
    assert pf.cash == pytest.approx(10_000 - 1000 + 1650)


def test_requirement_models():
    exp = date(2024, 2, 16)
    sp = OptionContract("X", exp, 95, "P")
    lp = OptionContract("X", exp, 90, "P")
    sc = OptionContract("X", exp, 105, "C")
    lc = OptionContract("X", exp, 110, "C")
    spot = {"X": 100}
    assert Portfolio.requirement({sp: -1}, spot) == pytest.approx(9500)            # cash-secured put
    assert Portfolio.requirement({sc: -1, "X": 100}, spot) == pytest.approx(0)      # covered call
    assert Portfolio.requirement({sp: -1, lp: 1, sc: -1, lc: 1}, spot) == pytest.approx(500)  # condor
    assert Portfolio.requirement({sc: -1}, spot) > 10_000                          # naked call


# ---------------------------------------------------------------- engine
class Script(Strategy):
    """Runs a dict of {bar_index: callable(ctx)}."""
    key = "script"
    name = "script"

    def __init__(self, steps):
        super().__init__()
        self.steps = steps

    def on_bar(self, ctx):
        if ctx.bar_index in self.steps:
            self.steps[ctx.bar_index](ctx)


def run(steps, closes, opens=None, **cfg):
    data = {"X": frame(closes, opens=opens)}
    c = BacktestConfig(symbols=["X"], start=data["X"].index[0].date(), end=data["X"].index[-1].date(),
                       slippage_bps=0, commission_per_contract=0, option_half_spread_pct=0, **cfg)
    return Engine(c, data).run(Script(steps))


def test_fills_at_next_open_no_lookahead():
    res = run({0: lambda ctx: ctx.buy("X", 10)}, closes=[100, 101, 102], opens=[99, 105, 103])
    f = res.fills.iloc[0]
    assert f["price"] == 105 and str(f["date"]) == str(res.equity.index[1].date())


def test_fill_at_close_mode():
    res = run({0: lambda ctx: ctx.buy("X", 10)}, closes=[100, 101], opens=[99, 105], fill_mode="close")
    assert res.fills.iloc[0]["price"] == 100


def test_cash_limits_stock_buys():
    res = run({0: lambda ctx: ctx.buy("X", 10_000)}, closes=[100, 100, 100])
    assert res.fills.iloc[0]["qty"] == 1000


def test_short_put_assigned_at_expiry():
    holder = {}

    def sell_put(ctx):
        holder["c"] = c = ctx.find_option("X", "P", dte=5, strike=100)
        ctx.trade_option(c, -1)

    closes = [100] * 3 + [90] * 12
    res = run({0: sell_put}, closes=closes)
    f = res.fills
    assigned = f[(f["kind"] == "assignment") & (f["multiplier"] == 1)]
    assert len(assigned) == 1
    assert assigned.iloc[0]["qty"] == 100 and assigned.iloc[0]["price"] == 100


def test_short_put_expires_worthless():
    def sell_put(ctx):
        ctx.trade_option(ctx.find_option("X", "P", dte=5, strike=90), -1)

    res = run({0: sell_put}, closes=[100] * 15)
    f = res.fills
    assert (f["kind"] == "expiry").sum() == 1
    assert f["realized_pnl"].dropna().iloc[0] > 0


def test_naked_put_rejected_without_cash():
    def sell(ctx):
        ctx.trade_option(ctx.find_option("X", "P", dte=20, strike=100), -50)  # needs $500k

    res = run({0: sell}, closes=[100] * 5)
    assert res.fills.empty and any("insufficient" in l for l in res.log)


def test_delta_strike_selection():
    seen = {}

    def pick(ctx):
        c = ctx.find_option("X", "C", dte=30, delta=0.30)
        seen["delta"] = ctx.option_delta(c)
        seen["k"] = c.strike

    rng = np.random.default_rng(0)
    closes = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, 60)))
    run({40: pick}, closes=closes)
    assert abs(seen["delta"] - 0.30) < 0.05


# ---------------------------------------------------------------- strategies & plugins
@pytest.mark.parametrize("key", sorted(REGISTRY.strategies))
def test_every_builtin_strategy_runs(key):
    cls = REGISTRY.strategies[key]
    src = REGISTRY.datasources["synthetic"]()
    syms = ["AAA", "BBB", "CCC"] if cls.category == "Equity" else ["AAA"]
    res = run_backtest(cls(), src, BacktestConfig(symbols=syms, start=date(2022, 1, 1), end=date(2023, 12, 31)))
    assert len(res.equity) > 400
    assert np.isfinite(res.equity["equity"]).all()
    assert not any("REJECT" in l for l in res.log), [l for l in res.log if "REJECT" in l][:3]
    if key != "rsi_reversion":
        assert len(res.fills) > 0


def test_plugin_directory_loading(tmp_path):
    from quantdesk.core.registry import Registry

    reg = Registry()
    import quantdesk.core.registry as rmod
    old = rmod.REGISTRY
    (tmp_path / "broken.py").write_text("raise RuntimeError('boom')\n")
    for name in ("bollinger_reversion.py", "pnl_histogram_panel.py"):
        (tmp_path / name).write_text((ROOT / "examples" / "plugins" / name).read_text())
    # plugins call the module-level decorators, so point them at our registry
    import quantdesk.core as core
    saved = (core.register_strategy, core.register_panel)
    core.register_strategy, core.register_panel = reg.strategy, reg.panel
    try:
        reg.load_directory(tmp_path)
    finally:
        core.register_strategy, core.register_panel = saved
        rmod.REGISTRY = old
    ok = {p.name: p.ok for p in reg.plugins}
    assert ok == {"bollinger_reversion.py": True, "broken.py": False, "pnl_histogram_panel.py": True}
    assert "example_bollinger" in reg.strategies and "example_pnl_histogram" in reg.panels


def test_cli_run(tmp_path, capsys):
    from quantdesk.cli import main

    rc = main(["run", "-s", "wheel", "-d", "synthetic", "--symbols", "AAA", "--start", "2022-01-01",
               "--end", "2022-12-31", "-p", "put_delta=0.2", "--set", "initial_cash=50000",
               "--out", str(tmp_path)])
    assert rc == 0
    assert (tmp_path / "equity.csv").exists() and (tmp_path / "fills.csv").exists()
    assert "Sharpe" in capsys.readouterr().out

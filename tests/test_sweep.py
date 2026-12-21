from datetime import date

import numpy as np
import pandas as pd
import pytest

from quantdesk.core import REGISTRY, BacktestConfig, IntParam
from quantdesk.core import sweep
from quantdesk.core.sweep import Axis, SweepCancelled, run_sweep

REGISTRY.load_builtins()
MA = REGISTRY.strategies["ma_cross"]
SRC = REGISTRY.datasources["synthetic"]()
CFG = BacktestConfig(symbols=["AAA"], start=date(2021, 1, 1), end=date(2023, 12, 31))


def test_axis_values_int_dedupes_and_clamps():
    p = IntParam("n", 10, min=2, max=50)
    assert sweep.axis_values(p, 2, 4, 5) == [2, 3, 4]          # rounding collapses duplicates
    assert sweep.axis_values(p, 40, 80, 3) == [40, 50]          # clamped to max=50
    with pytest.raises(ValueError):
        sweep.axis_values(p, 1, 10, 1)


def test_sweep_one_axis_in_sample_only():
    res = run_sweep(MA, {"slow": 100}, [Axis("fast", [5, 10, 20, 40])], CFG, SRC, "Sharpe")
    t = res.table
    assert list(t["fast"].sort_values()) == [5, 10, 20, 40]
    assert t["Sharpe"].is_monotonic_decreasing                  # sorted best first
    assert not res.has_holdout and "OOS Sharpe" not in t
    assert res.best()["fast"] == t.iloc[0]["fast"]
    assert "in-sample" in res.verdict()


def test_sweep_two_axes_with_holdout_matches_standalone_runs():
    from quantdesk.core import run_backtest

    axes = [Axis("fast", [10, 20]), Axis("slow", [60, 120])]
    res = run_sweep(MA, {}, axes, CFG, SRC, "Total return %", holdout=0.3)
    assert len(res.table) == 4 and res.has_holdout
    assert res.split_date == sweep.split_dates(CFG.start, CFG.end, 0.3)
    row = res.table[(res.table.fast == 20) & (res.table.slow == 120)].iloc[0]
    # the in-sample number equals a normal backtest over the in-sample dates
    from dataclasses import replace
    solo = run_backtest(MA(fast=20, slow=120), SRC, replace(CFG, end=res.split_date))
    assert row["Total return %"] == pytest.approx(solo.metrics["Total return %"])
    assert np.isfinite(row["OOS Total return %"])
    assert "held-out" in res.verdict()


def test_holdout_period_never_sees_future_but_may_use_past_for_indicators():
    # the OOS run starts at the split but its moving averages are warmed up from earlier data,
    # so it trades from day one instead of waiting for 100 new bars
    res = run_sweep(MA, {"fast": 20, "slow": 100}, [Axis("slow", [100, 120])], CFG, SRC, "Sharpe", holdout=0.3)
    assert res.table["OOS Sharpe"].notna().all()


def test_cancel_and_limits_and_bad_objective():
    with pytest.raises(SweepCancelled):
        run_sweep(MA, {}, [Axis("fast", [5, 10])], CFG, SRC, cancelled=lambda: True)
    big = [Axis("fast", list(range(2, 20))), Axis("slow", list(range(30, 50)))]
    with pytest.raises(ValueError, match="too many"):
        run_sweep(MA, {}, big, CFG, SRC)
    with pytest.raises(ValueError):
        run_sweep(MA, {}, [Axis("fast", [5, 10])], CFG, SRC, objective="nonsense")
    with pytest.raises(ValueError):
        run_sweep(MA, {}, [Axis("nope", [1, 2])], CFG, SRC)      # unknown parameter fails fast


def test_failing_setting_is_recorded_not_fatal(monkeypatch):
    calls = {"n": 0}
    orig = MA.on_bar

    def flaky(self, ctx):
        if self.p.fast == 10:
            raise RuntimeError("boom")
        return orig(self, ctx)

    monkeypatch.setattr(MA, "on_bar", flaky)
    res = run_sweep(MA, {"slow": 100}, [Axis("fast", [10, 20])], CFG, SRC, "Sharpe")
    assert np.isnan(res.table[res.table.fast == 10]["Sharpe"].iloc[0])
    assert np.isfinite(res.table[res.table.fast == 20]["Sharpe"].iloc[0])
    assert any("boom" in e for e in res.errors.values())


def test_progress_reports_to_one():
    seen = []
    run_sweep(MA, {}, [Axis("fast", [5, 10])], CFG, SRC, holdout=0.2, progress=lambda f, m: seen.append(f))
    assert seen[-1] == pytest.approx(1.0) and len(seen) == 4


def test_synthetic_prices_do_not_depend_on_requested_range():
    a = SRC.fetch_bars("AAA", date(2021, 1, 1), date(2022, 6, 30), "1d")
    b = SRC.fetch_bars("AAA", date(2020, 6, 1), date(2024, 12, 31), "1d")
    common = a.index.intersection(b.index)
    assert len(common) > 300
    pd.testing.assert_frame_equal(a.loc[common], b.loc[common])


def _fake(objective, ins, oos):
    t = pd.DataFrame({"fast": [1], objective: [ins], f"OOS {objective}": [oos]})
    return sweep.SweepResult([Axis("fast", [1])], objective, t, date(2023, 1, 1))


def test_verdict_wording():
    assert "overfitting" in _fake("Sharpe", 1.2, 0.3).verdict()
    assert "overfitting" not in _fake("Sharpe", 1.2, 1.0).verdict()
    losing = _fake("Sharpe", -0.3, -0.8).verdict()
    assert "overfitting" not in losing and "doesn't work" in losing
    assert "overfitting" in _fake("Max drawdown %", -10, -20).verdict()
    assert "overfitting" not in _fake("Max drawdown %", -10, -6).verdict()

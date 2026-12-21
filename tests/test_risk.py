import math

import numpy as np
import pandas as pd
import pytest

from quantdesk.core import risk


def curve(values, start="2024-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_drawdown_periods_depth_recovery_and_open_episode():
    eq = curve([100, 110, 99, 105, 120, 108, 90, 100])
    d = risk.drawdown_periods(eq, top=5)
    assert len(d) == 2
    worst, other = d.iloc[0], d.iloc[1]
    # worst: from the 120 high down to 90, never recovered
    assert worst["Depth %"] == pytest.approx(-25.0)
    assert worst["Peak"] == eq.index[4] and worst["Trough"] == eq.index[6]
    assert pd.isna(worst["Recovered"])
    # earlier: 110 -> 99, back above 110 when equity reached 120
    assert other["Depth %"] == pytest.approx(-10.0)
    assert other["Recovered"] == eq.index[4]
    assert other["Days"] == (eq.index[4] - eq.index[1]).days


def test_drawdown_periods_monotonic_has_none():
    assert risk.drawdown_periods(curve([100, 101, 102, 103])).empty


def test_var_cvar_ordering_and_small_sample():
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0, 0.01, 2000))
    v, c = risk.var_cvar(r)
    assert v == pytest.approx(-0.01645, abs=0.002)   # about -1.645 sigma
    assert c < v < 0
    assert all(math.isnan(x) for x in risk.var_cvar(pd.Series([0.01] * 5)))


def test_losing_streak():
    assert risk.longest_losing_streak(pd.Series([0.1, -1, -1, -1, 0.5, -1])) == 3


def test_summary_and_exposure_on_a_real_run():
    from datetime import date

    from quantdesk.core import REGISTRY, BacktestConfig, run_backtest

    REGISTRY.load_builtins()
    res = run_backtest(REGISTRY.strategies["ma_cross"](), REGISTRY.datasources["synthetic"](),
                       BacktestConfig(symbols=["AAA"], start=date(2022, 1, 1), end=date(2023, 12, 31)))
    s = risk.summary(res.equity, "1d")
    assert s["Worst bar %"] < 0 < s["Best bar %"]
    assert 0 < s["Time invested %"] <= 100
    assert s["Ulcer index"] > 0

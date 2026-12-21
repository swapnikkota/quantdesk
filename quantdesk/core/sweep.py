"""Parameter sweeps: run a strategy over a grid of settings and compare the results.

Optimizing settings on the same data you then judge them on flatters the result (overfitting).
So a sweep can hold back the last part of the date range: every setting is scored on the
first part ("in-sample") and again on the held-back part ("out-of-sample"), which the
settings were never chosen on. A setting that is great in-sample and poor out-of-sample was
most likely fitted to noise.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Callable

import numpy as np
import pandas as pd

from .data import DataSource
from .engine import BacktestConfig, Engine, load_data
from .params import FloatParam, IntParam, Param

MAX_RUNS = 150

# Every objective is "higher is better" (Max drawdown % is negative, so closer to 0 is better).
OBJECTIVES = ["Sharpe", "Total return %", "CAGR %", "Calmar", "Sortino", "Max drawdown %", "Profit factor"]
SHOWN = ["Total return %", "Max drawdown %", "Sharpe", "Closed trades"]


class SweepCancelled(Exception):
    pass


@dataclass
class Axis:
    name: str
    values: list


@dataclass
class SweepResult:
    axes: list[Axis]
    objective: str
    table: pd.DataFrame            # one row per setting, sorted best first
    split_date: date | None        # start of the held-out period, if any
    errors: dict = field(default_factory=dict)

    @property
    def has_holdout(self) -> bool:
        return self.split_date is not None

    @property
    def oos_col(self) -> str:
        return f"OOS {self.objective}"

    def best(self) -> dict:
        return {a.name: self.table.iloc[0][a.name] for a in self.axes} if len(self.table) else {}

    def verdict(self) -> str:
        """Plain-language read of how the best in-sample setting held up out-of-sample."""
        if not len(self.table):
            return "Every setting failed to run."
        best = self.table.iloc[0]
        ins = best[self.objective]
        if not self.has_holdout:
            return (f"Best {self.objective}: {ins:.2f}. These numbers are in-sample, so they are "
                    f"optimistic. Turn on the hold-out check to see how settings fare on unseen data.")
        oos = best[self.oos_col]
        if not np.isfinite(oos):
            return f"Best in-sample {self.objective}: {ins:.2f}. The held-out period produced no result."
        oos_all = self.table[self.oos_col].dropna()
        rank = int((oos_all > oos).sum()) + 1
        msg = (f"Best in-sample {self.objective}: {ins:.2f}. On the held-out period (from "
               f"{self.split_date}) that same setting scored {oos:.2f}, ranking #{rank} of "
               f"{len(oos_all)} out-of-sample.")
        if self.objective == "Max drawdown %":          # negative numbers: deeper is worse
            overfit = oos < ins * 1.5
        elif ins <= 0:
            return msg + (" No setting had a positive score even on the data it was chosen on, so there is "
                          "nothing here worth tuning; the strategy itself doesn't work on this data.")
        else:
            overfit = oos < ins * 0.5
        if overfit:
            msg += " That is a big drop, a typical sign of overfitting. Prefer settings that do well in both periods."
        return msg


def axis_values(param: Param, lo: float, hi: float, steps: int) -> list:
    """Evenly spaced values for a parameter, validated and de-duplicated."""
    if not isinstance(param, (IntParam, FloatParam)):
        raise ValueError(f"{param.name} is not numeric")
    if steps < 2:
        raise ValueError("a sweep needs at least 2 values per parameter")
    raw = np.linspace(lo, hi, steps)
    out, seen = [], set()
    for v in raw:
        c = param.coerce(round(v) if isinstance(param, IntParam) else v)
        if isinstance(c, float):
            c = round(c, 6)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def split_dates(start: date, end: date, holdout: float) -> date:
    total = (end - start).days
    return start + timedelta(days=int(round(total * (1 - holdout))))


def _score(metrics: dict, name: str) -> float:
    v = metrics.get(name)
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return float("nan")
    return 99.0 if v == float("inf") else float(v)


def run_sweep(strategy_cls, base_params: dict, axes: list[Axis], cfg: BacktestConfig,
              source: DataSource, objective: str = "Sharpe", holdout: float = 0.0,
              data: dict | None = None, progress: Callable[[float, str], None] | None = None,
              cancelled: Callable[[], bool] | None = None) -> SweepResult:
    if objective not in OBJECTIVES:
        raise ValueError(f"unknown objective '{objective}'")
    if not axes or len(axes) > 2:
        raise ValueError("choose one or two parameters to sweep")
    if not 0 <= holdout < 0.9:
        raise ValueError("hold-out must be between 0% and 90%")
    combos = list(itertools.product(*[a.values for a in axes]))
    if len(combos) > MAX_RUNS:
        raise ValueError(f"{len(combos)} combinations is too many (limit {MAX_RUNS}). Use fewer steps.")

    names = [a.name for a in axes]
    settings = [{**base_params, **dict(zip(names, c))} for c in combos]
    strategies = [strategy_cls(**s) for s in settings]     # also validates every setting up-front
    if data is None:
        warm = max(max(s.warmup_bars() for s in strategies), cfg.iv_lookback + 5)
        data = load_data(source, cfg.symbols, cfg.start, cfg.end, cfg.interval, warm)

    split = split_dates(cfg.start, cfg.end, holdout) if holdout > 0 else None
    periods = [("", replace(cfg, end=split))] if split else [("", cfg)]
    if split:
        periods.append(("OOS ", replace(cfg, start=split)))

    rows, errors = [], {}
    total = len(combos) * len(periods)
    done = 0
    for combo, params in zip(combos, settings):
        row = dict(zip(names, combo))
        for prefix, pcfg in periods:
            if cancelled and cancelled():
                raise SweepCancelled()
            try:
                strat = strategy_cls(**params)
                res = Engine(replace(pcfg, symbols=list(cfg.symbols)), data, source).run(strat)
                m = res.metrics
                for k in ([objective] + [c for c in SHOWN if c != objective]):
                    if prefix == "" or k == objective:
                        row[f"{prefix}{k}"] = _score(m, k)
            except Exception as exc:
                errors[tuple(combo) + (prefix,)] = str(exc)
                for k in ([objective] + SHOWN if prefix == "" else [objective]):
                    row.setdefault(f"{prefix}{k}", float("nan"))
            done += 1
            if progress:
                progress(done / total, f"{done}/{total} runs")
        rows.append(row)

    table = pd.DataFrame(rows)
    table = table.sort_values(objective, ascending=False, na_position="last").reset_index(drop=True)
    return SweepResult(axes, objective, table, split, errors)

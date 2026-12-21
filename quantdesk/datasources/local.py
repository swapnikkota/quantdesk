"""Offline data sources: CSV files and a synthetic price generator."""
from __future__ import annotations

import zlib
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from quantdesk.core import DataError, DataSource, FloatParam, IntParam, StrParam, register_datasource


@register_datasource
class CsvFolder(DataSource):
    key = "csv"
    name = "CSV files"
    description = ("Reads <folder>/<SYMBOL>.csv with a date/datetime column plus open, high, low, "
                   "close and (optionally) volume. Good for data exported from a broker or vendor.")
    cacheable = False
    params = [StrParam("folder", "", "Folder with CSV files")]

    def fetch_bars(self, symbol: str, start: date, end: date, interval: str) -> pd.DataFrame:
        folder = Path(self.p.folder).expanduser()
        candidates = [folder / f"{symbol}.csv", folder / f"{symbol.lower()}.csv"]
        path = next((p for p in candidates if p.exists()), None)
        if path is None:
            raise DataError(f"CSV file not found: {candidates[0]}")
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        dcol = next((cols[c] for c in ("date", "datetime", "timestamp", "time") if c in cols), df.columns[0])
        df.index = pd.to_datetime(df.pop(dcol))
        df = df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end) + pd.Timedelta(days=1))]
        return df


@register_datasource
class Synthetic(DataSource):
    key = "synthetic"
    name = "Synthetic (offline demo)"
    description = ("Random-walk prices with volatility regimes, reproducible per symbol. "
                   "Useful for trying strategies with no internet or API keys.")
    cacheable = False
    params = [
        FloatParam("annual_drift", 0.08, "Annual drift", min=-1, max=1, step=0.01),
        FloatParam("annual_vol", 0.25, "Annual volatility", min=0.01, max=3, step=0.01),
        FloatParam("start_price", 100.0, "Price on 2015-01-02", min=1, max=100000, step=1),
        IntParam("seed", 7, "Random seed"),
    ]

    def fetch_bars(self, symbol: str, start: date, end: date, interval: str) -> pd.DataFrame:
        if interval not in ("1d", "1wk"):
            raise DataError("Synthetic source supports daily/weekly bars only")
        # Simulate one fixed path per symbol (fixed start and a far-off fixed end) and return the
        # requested slice, so the same dates always give the same prices whatever range is asked for.
        anchor = min(pd.Timestamp("2015-01-02"), pd.Timestamp(start))
        horizon = max(pd.Timestamp(end), pd.Timestamp("2040-12-31"))
        idx = pd.bdate_range(anchor, horizon, freq="W-FRI" if interval == "1wk" else "B")
        if len(idx) == 0:
            raise DataError("empty date range")
        rng = np.random.default_rng(self.p.seed + zlib.crc32(symbol.encode()) % 100000)
        n = len(idx)
        dt = 1 / (52 if interval == "1wk" else 252)
        # two-state volatility regime
        regime = np.zeros(n)
        state = 0
        for i in range(n):
            if rng.random() < (0.01 if state == 0 else 0.04):
                state = 1 - state
            regime[i] = state
        vol = self.p.annual_vol * np.where(regime == 1, 1.8, 0.8)
        rets = (self.p.annual_drift - 0.5 * vol ** 2) * dt + vol * np.sqrt(dt) * rng.standard_normal(n)
        close = self.p.start_price * np.exp(np.cumsum(rets))
        gap = vol * np.sqrt(dt) * 0.3 * rng.standard_normal(n)
        open_ = np.r_[self.p.start_price, close[:-1]] * np.exp(gap)
        span = np.abs(vol * np.sqrt(dt) * rng.standard_normal(n)) * close * 0.6
        high = np.maximum(open_, close) + span
        low = np.maximum(0.01, np.minimum(open_, close) - span)
        volume = rng.integers(500_000, 5_000_000, n)
        df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume},
                          index=idx)
        return df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]

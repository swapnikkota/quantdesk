"""Market data source interface and a simple on-disk cache."""
from __future__ import annotations

import hashlib
from datetime import date

import pandas as pd

from . import config
from .params import Configurable

OHLCV = ["open", "high", "low", "close", "volume"]

INTERVALS = ["1d", "1h", "30m", "15m", "5m", "1wk"]


class DataError(RuntimeError):
    pass


class DataSource(Configurable):
    """Base class for market data connectors.

    Subclasses implement ``fetch_bars``. Sources that can supply historical
    option prices set ``supports_options = True`` and implement
    ``fetch_option_bars``; otherwise options are priced with the model.
    """

    key = "base"
    name = "Base"
    description = ""
    supports_options = False
    cacheable = True
    intervals = INTERVALS

    def fetch_bars(self, symbol: str, start: date, end: date, interval: str) -> pd.DataFrame:
        raise NotImplementedError

    def fetch_option_bars(self, occ_symbol: str, start: date, end: date) -> pd.DataFrame | None:
        return None

    # ------------------------------------------------------------------
    def get_bars(self, symbol: str, start: date, end: date, interval: str = "1d",
                 use_cache: bool = True) -> pd.DataFrame:
        symbol = symbol.strip().upper()
        path = None
        if use_cache and self.cacheable:
            from .params import SecretParam
            secret = {p.name for p in self.params if isinstance(p, SecretParam)}
            plain = sorted((k, v) for k, v in self.param_values().items() if k not in secret)
            tag = hashlib.md5(repr(plain).encode()).hexdigest()[:8]
            path = config.cache_dir() / f"{self.key}_{symbol}_{interval}_{start}_{end}_{tag}.csv"
            if path.exists():
                return normalize(pd.read_csv(path, index_col=0, parse_dates=True))
        df = normalize(self.fetch_bars(symbol, start, end, interval))
        if df.empty:
            raise DataError(f"{self.name}: no data returned for {symbol} {start}..{end} ({interval})")
        if path is not None and pd.Timestamp(end) < pd.Timestamp.today().normalize():
            df.to_csv(path)  # only cache completed history
        return df


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case OHLCV columns, tz-naive sorted DatetimeIndex, no NaN closes."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=OHLCV)
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    if "adj_close" in df.columns and "close" not in df.columns:
        df["close"] = df["adj_close"]
    missing = [c for c in ("open", "high", "low", "close") if c not in df.columns]
    if missing:
        raise DataError(f"data is missing columns {missing}")
    if "volume" not in df.columns:
        df["volume"] = 0
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_convert(None)
    df = df[OHLCV].astype(float).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df.dropna(subset=["close"])

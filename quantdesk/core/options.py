"""Option contracts, Black-Scholes pricing and expiry/strike helpers."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

SQRT2 = math.sqrt(2.0)


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def _d1d2(S, K, T, r, sigma, q=0.0):
    vt = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / vt
    return d1, d1 - vt


def bs_price(S: float, K: float, T: float, r: float, sigma: float, right: str, q: float = 0.0) -> float:
    if T <= 0 or sigma <= 0 or S <= 0:
        return max(0.0, S - K) if right == "C" else max(0.0, K - S)
    d1, d2 = _d1d2(S, K, T, r, sigma, q)
    if right == "C":
        return S * math.exp(-q * T) * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    return K * math.exp(-r * T) * norm_cdf(-d2) - S * math.exp(-q * T) * norm_cdf(-d1)


def bs_delta(S: float, K: float, T: float, r: float, sigma: float, right: str, q: float = 0.0) -> float:
    if T <= 0 or sigma <= 0 or S <= 0:
        if right == "C":
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0
    d1, _ = _d1d2(S, K, T, r, sigma, q)
    if right == "C":
        return math.exp(-q * T) * norm_cdf(d1)
    return -math.exp(-q * T) * norm_cdf(-d1)


@dataclass(frozen=True, order=True)
class OptionContract:
    underlying: str
    expiry: date
    strike: float
    right: str  # "C" or "P"
    multiplier: int = 100

    @property
    def occ_symbol(self) -> str:
        return f"{self.underlying}{self.expiry:%y%m%d}{self.right}{int(round(self.strike * 1000)):08d}"

    @property
    def label(self) -> str:
        k = f"{self.strike:g}"
        return f"{self.underlying} {self.expiry:%Y-%m-%d} {k}{self.right}"

    def __str__(self) -> str:
        return self.label

    def intrinsic(self, spot: float) -> float:
        return max(0.0, spot - self.strike) if self.right == "C" else max(0.0, self.strike - spot)

    def years_to_expiry(self, on: date) -> float:
        return max(0, (self.expiry - on).days) / 365.0


def strike_increment(spot: float) -> float:
    if spot < 25:
        return 0.5
    if spot < 200:
        return 1.0
    if spot < 500:
        return 5.0
    return 10.0


def round_strike(x: float, spot: float) -> float:
    inc = strike_increment(spot)
    return round(round(x / inc) * inc, 2)


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def pick_expiry(today: date, dte: int, style: str = "weekly") -> date:
    """First Friday (weekly) or third Friday (monthly) on/after today + dte."""
    target = today + timedelta(days=max(1, dte))
    if style == "monthly":
        exp = third_friday(target.year, target.month)
        if exp < target:
            y, m = (target.year + 1, 1) if target.month == 12 else (target.year, target.month + 1)
            exp = third_friday(y, m)
        return exp
    return target + timedelta(days=(4 - target.weekday()) % 7)


def realized_vol(close: pd.Series, lookback: int = 20, periods_per_year: float = 252) -> pd.Series:
    rets = np.log(close).diff()
    return rets.rolling(lookback, min_periods=max(5, lookback // 2)).std() * math.sqrt(periods_per_year)

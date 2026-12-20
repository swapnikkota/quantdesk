"""Backtest settings as Param lists, so the UI and CLI build them like any plugin's params."""
from __future__ import annotations

from .params import BoolParam, ChoiceParam, FloatParam, IntParam, StrParam

BACKTEST_PARAMS = [
    FloatParam("initial_cash", 100_000.0, "Starting capital", min=100, max=1e10, step=1000),
    ChoiceParam("fill_mode", "next_open", "Fill orders at",
                "next_open avoids look-ahead: signals on today's close fill at tomorrow's open",
                choices=["next_open", "close"]),
    FloatParam("slippage_bps", 5.0, "Stock slippage (bps)", min=0, max=500, step=1),
    FloatParam("commission_per_share", 0.0, "Commission / share", min=0, max=1, step=0.001, decimals=4),
    FloatParam("commission_min", 0.0, "Min commission / order", min=0, max=100, step=0.5),
    FloatParam("commission_per_contract", 0.65, "Commission / contract", min=0, max=20, step=0.05),
    BoolParam("allow_short", False, "Allow short selling"),
    StrParam("benchmark", "", "Benchmark symbol", "Blank = first symbol"),
]

OPTION_MODEL_PARAMS = [
    BoolParam("use_market_option_prices", True, "Use real option prices if source has them",
              "Alpaca provides daily option bars from Feb 2024; otherwise the model is used"),
    FloatParam("iv_multiplier", 1.10, "IV = realized vol ×", "Implied vol is usually above realized vol",
               min=0.3, max=3, step=0.05),
    IntParam("iv_lookback", 20, "Realized vol lookback", min=5, max=252),
    FloatParam("iv_floor", 0.10, "IV floor", min=0.01, max=2, step=0.01),
    FloatParam("put_skew", 0.10, "Put skew (+IV per 10% OTM)", min=0, max=2, step=0.01),
    FloatParam("option_half_spread_pct", 3.0, "Half spread (% of mid)", min=0, max=50, step=0.5),
    FloatParam("risk_free_rate", 0.04, "Risk-free rate", min=0, max=0.25, step=0.005),
    ChoiceParam("option_settlement", "physical", "Settlement at expiry", choices=["physical", "cash"]),
]

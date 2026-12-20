from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from quantdesk.core import BoolParam, DataError, DataSource, register_datasource


@register_datasource
class YahooFinance(DataSource):
    key = "yahoo"
    name = "Yahoo Finance"
    description = ("Free daily and intraday stock/ETF history via yfinance. No API key. "
                   "Intraday history is limited (about 60 days below 1h, 730 days for 1h). "
                   "No historical option prices, so options are priced with the model.")
    params = [
        BoolParam("auto_adjust", True, "Adjust for splits/dividends"),
    ]

    def fetch_bars(self, symbol: str, start: date, end: date, interval: str) -> pd.DataFrame:
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover
            raise DataError("yfinance is not installed: pip install yfinance") from exc
        try:
            df = yf.Ticker(symbol).history(start=start, end=end + timedelta(days=1), interval=interval,
                                           auto_adjust=self.p.auto_adjust, actions=False, raise_errors=True)
        except Exception as exc:
            msg = str(exc).splitlines()[0][:200]
            raise DataError(f"Could not download {symbol} from Yahoo Finance: {msg}") from exc
        if df is None or df.empty:
            raise DataError(f"Yahoo Finance returned no data for {symbol}. Check the ticker and dates.")
        idx = pd.to_datetime(df.index)
        if idx.tz is not None:
            idx = idx.tz_convert("America/New_York").tz_localize(None)
        if interval in ("1d", "1wk"):
            idx = idx.normalize()
        df.index = idx
        return df

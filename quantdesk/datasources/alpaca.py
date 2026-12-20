from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone

import pandas as pd

from quantdesk.core import ChoiceParam, DataError, DataSource, SecretParam, register_datasource

TIMEFRAMES = {"1d": "1Day", "1wk": "1Week", "1h": "1Hour", "30m": "30Min", "15m": "15Min", "5m": "5Min"}


@register_datasource
class Alpaca(DataSource):
    key = "alpaca"
    name = "Alpaca"
    description = ("Alpaca Market Data API (free account works). Stocks back to 2016; real historical "
                   "option bars from Feb 2024 are used when a matching contract traded, otherwise "
                   "the model price is used. Keys can also come from APCA_API_KEY_ID / "
                   "APCA_API_SECRET_KEY environment variables.")
    supports_options = True
    params = [
        SecretParam("api_key", "", "API key ID"),
        SecretParam("api_secret", "", "API secret key"),
        ChoiceParam("feed", "iex", "Stock feed", "iex = free; sip = paid full-market feed",
                    choices=["iex", "sip"]),
        ChoiceParam("adjustment", "all", "Price adjustment", choices=["raw", "split", "dividend", "all"]),
    ]
    BASE = "https://data.alpaca.markets"

    def _headers(self) -> dict:
        key = self.p.api_key or os.environ.get("APCA_API_KEY_ID", "")
        secret = self.p.api_secret or os.environ.get("APCA_API_SECRET_KEY", "")
        if not key or not secret:
            raise DataError("Alpaca needs an API key and secret (Settings > Data source keys, "
                            "or the APCA_API_KEY_ID / APCA_API_SECRET_KEY environment variables).")
        return {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "accept": "application/json"}

    def _paged(self, url: str, params: dict, extract) -> list[dict]:
        import requests

        out, token = [], None
        for _ in range(500):
            q = dict(params)
            if token:
                q["page_token"] = token
            try:
                r = requests.get(url, headers=self._headers(), params=q, timeout=30)
            except requests.RequestException as exc:
                raise DataError(f"Could not reach Alpaca: {str(exc)[:200]}") from exc
            if r.status_code == 403:
                raise DataError("Alpaca rejected the request (403). Check your keys and feed/subscription.")
            if r.status_code == 422:
                raise DataError(f"Alpaca: invalid request - {r.text[:200]}")
            r.raise_for_status()
            js = r.json()
            out.extend(extract(js) or [])
            token = js.get("next_page_token")
            if not token:
                break
        return out

    @staticmethod
    def _to_frame(bars: list[dict], daily: bool) -> pd.DataFrame:
        if not bars:
            return pd.DataFrame()
        df = pd.DataFrame(bars).rename(columns={"o": "open", "h": "high", "l": "low", "c": "close",
                                                "v": "volume"})
        idx = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
        if daily:
            idx = idx.dt.normalize()
        df.index = pd.DatetimeIndex(idx)
        return df[["open", "high", "low", "close", "volume"]]

    @staticmethod
    def _iso(d: date, end: bool = False) -> str:
        t = time(23, 59, 59) if end else time(0, 0)
        return datetime.combine(d, t).strftime("%Y-%m-%dT%H:%M:%SZ")

    def fetch_bars(self, symbol: str, start: date, end: date, interval: str) -> pd.DataFrame:
        tf = TIMEFRAMES.get(interval)
        if not tf:
            raise DataError(f"Alpaca does not support interval {interval}")
        # the free plan cannot query the most recent 15 minutes
        end_dt = min(datetime.combine(end, time(23, 59, 59)), datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=16))
        bars = self._paged(
            f"{self.BASE}/v2/stocks/{symbol}/bars",
            {"timeframe": tf, "start": self._iso(start), "end": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "limit": 10000, "adjustment": self.p.adjustment, "feed": self.p.feed},
            lambda js: js.get("bars"))
        df = self._to_frame(bars, interval in ("1d", "1wk"))
        if df.empty:
            raise DataError(f"Alpaca returned no bars for {symbol}")
        return df

    def fetch_option_bars(self, occ_symbol: str, start: date, end: date) -> pd.DataFrame | None:
        if start < date(2024, 2, 1):
            start = date(2024, 2, 1)
        if end < start:
            return None
        bars = self._paged(
            f"{self.BASE}/v1beta1/options/bars",
            {"symbols": occ_symbol, "timeframe": "1Day", "start": self._iso(start),
             "end": self._iso(min(end, date.today())), "limit": 10000},
            lambda js: (js.get("bars") or {}).get(occ_symbol))
        df = self._to_frame(bars, True)
        return df if not df.empty else None

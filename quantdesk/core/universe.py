"""Stock universes: build "top N per sector" lists from the S&P 500 and save them by name.

    cons = fetch_constituents()                       # Symbol, Name, Sector
    scores = fetch_scores(cons.symbol, "market_cap")  # symbol -> number
    uni = build_universe(cons, scores, top_n=7, metric="market_cap")
    save_universe("sp500_top7", uni)

Saved universes live in ``~/.quantdesk/universes/<name>.json`` and can be used in the
symbols box (``@sp500_top7``) or on the command line.
"""
from __future__ import annotations

import csv
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from quantdesk.core import config

CONSTITUENTS_URL = ("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
                    "main/data/constituents.csv")
METRICS = {"market_cap": "Market capitalisation", "dollar_volume": "Average daily dollar volume (3 months)"}
DEFAULT_TOP_N = 7
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,60}$")


class UniverseError(Exception):
    pass


@dataclass
class Universe:
    name: str = ""
    metric: str = "market_cap"
    top_n: int = DEFAULT_TOP_N
    created: str = ""
    by_sector: dict[str, list[str]] = field(default_factory=dict)

    @property
    def symbols(self) -> list[str]:
        return [s for syms in self.by_sector.values() for s in syms]

    def to_json(self) -> dict:
        return {"name": self.name, "metric": self.metric, "top_n": self.top_n,
                "created": self.created, "by_sector": self.by_sector}


def yahoo_symbol(sym: str) -> str:
    """Yahoo writes index share classes with a dash (BRK-B); the index lists use a dot."""
    return sym.strip().upper().replace(".", "-")


def parse_constituents(text: str) -> list[dict]:
    """Parse the S&P 500 constituents CSV into [{symbol, name, sector}]."""
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        sym, sector = (r.get("Symbol") or "").strip(), (r.get("GICS Sector") or "").strip()
        if sym and sector:
            rows.append({"symbol": yahoo_symbol(sym), "name": (r.get("Security") or "").strip(), "sector": sector})
    if not rows:
        raise UniverseError("The constituents list was empty or in an unexpected format.")
    return rows


def fetch_constituents(url: str | None = None, timeout: float = 30) -> list[dict]:
    import os

    import requests

    import certifi

    url = url or os.environ.get("QUANTDESK_UNIVERSE_URL") or CONSTITUENTS_URL
    verify = os.environ.get("SSL_CERT_FILE") if os.environ.get("SSL_CERT_FILE") and os.path.exists(
        os.environ.get("SSL_CERT_FILE", "")) else certifi.where()
    try:
        resp = requests.get(url, timeout=timeout, verify=verify, headers={"User-Agent": "QuantDesk"})
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise UniverseError(f"Could not download the S&P 500 list: {exc}") from exc
    return parse_constituents(resp.text)


def _market_cap(sym: str) -> float | None:
    import yfinance as yf

    try:
        fi = yf.Ticker(sym).fast_info
        for getter in (lambda: fi.market_cap, lambda: fi["marketCap"]):
            try:
                v = getter()
                if v and v > 0:
                    return float(v)
            except Exception:
                continue
    except Exception:
        pass
    return None


def _dollar_volumes(symbols: list[str]) -> dict[str, float]:
    import yfinance as yf

    df = yf.download(symbols, period="3mo", interval="1d", auto_adjust=False, progress=False,
                     group_by="column", threads=True)
    out: dict[str, float] = {}
    if df is None or df.empty:
        return out
    close, vol = df["Close"], df["Volume"]
    for s in symbols:
        try:
            dv = (close[s] * vol[s]).dropna()
            if len(dv):
                out[s] = float(dv.mean())
        except KeyError:
            continue
    return out


def fetch_scores(symbols: list[str], metric: str = "market_cap",
                 progress: Callable[[int, int], None] | None = None,
                 cancelled: Callable[[], bool] | None = None,
                 workers: int = 12) -> dict[str, float]:
    """Return {symbol: score} for the ranking metric. Symbols with no data are left out."""
    if metric not in METRICS:
        raise UniverseError(f"Unknown metric '{metric}'. Choose from: {', '.join(METRICS)}")
    if metric == "dollar_volume":
        if progress:
            progress(0, 1)
        scores = _dollar_volumes(symbols)
        if progress:
            progress(1, 1)
        return scores
    scores, done = {}, 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for s in symbols:
            futures[pool.submit(_market_cap, s)] = s
        for fut, s in futures.items():
            if cancelled and cancelled():
                for f in futures:
                    f.cancel()
                raise UniverseError("Cancelled.")
            v = fut.result()
            if v:
                scores[s] = v
            done += 1
            if progress:
                progress(done, len(symbols))
    return scores


def build_universe(constituents: list[dict], scores: dict[str, float], top_n: int = DEFAULT_TOP_N,
                   metric: str = "market_cap", name: str = "") -> Universe:
    """Keep the ``top_n`` highest-scoring symbols of every sector. Symbols without a score are skipped."""
    if top_n < 1:
        raise UniverseError("Keep at least 1 stock per sector.")
    sectors: dict[str, list[dict]] = {}
    for c in constituents:
        if c["symbol"] in scores:
            sectors.setdefault(c["sector"], []).append(c)
    if not sectors:
        raise UniverseError("No prices or market caps came back, so nothing could be ranked.")
    by_sector = {}
    for sector in sorted(sectors):
        ranked = sorted(sectors[sector], key=lambda c: (-scores[c["symbol"]], c["symbol"]))
        by_sector[sector] = [c["symbol"] for c in ranked[:top_n]]
    return Universe(name=name, metric=metric, top_n=top_n,
                    created=datetime.now(timezone.utc).strftime("%Y-%m-%d"), by_sector=by_sector)


# --------------------------------------------------------------------- storage
def universes_dir():
    d = config.app_dir() / "universes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_name(name: str) -> str:
    name = name.strip()
    if not _NAME_RE.match(name):
        raise UniverseError("Use 1-60 letters, digits, '_', '-' or '.' for the universe name.")
    return name


def save_universe(name: str, uni: Universe) -> str:
    name = check_name(name)
    uni.name = name
    path = universes_dir() / f"{name}.json"
    path.write_text(json.dumps(uni.to_json(), indent=2))
    return str(path)


def list_universes() -> list[str]:
    return sorted(p.stem for p in universes_dir().glob("*.json"))


def load_universe(name: str) -> Universe:
    path = universes_dir() / f"{check_name(name)}.json"
    if not path.exists():
        have = ", ".join(list_universes()) or "none saved yet"
        raise UniverseError(f"No universe called '{name}'. Saved: {have}")
    try:
        d = json.loads(path.read_text())
        return Universe(name=d.get("name", name), metric=d.get("metric", "market_cap"),
                        top_n=int(d.get("top_n", 0)), created=d.get("created", ""),
                        by_sector={k: list(v) for k, v in d["by_sector"].items()})
    except (OSError, ValueError, KeyError) as exc:
        raise UniverseError(f"Universe '{name}' is unreadable: {exc}") from exc


def delete_universe(name: str) -> None:
    (universes_dir() / f"{check_name(name)}.json").unlink(missing_ok=True)


def expand_symbols(text: str) -> list[str]:
    """Turn a symbols box into a symbol list. ``@name`` expands to a saved universe."""
    out: list[str] = []
    for tok in re.split(r"[,\s;]+", text.strip()):
        if not tok:
            continue
        syms = load_universe(tok[1:]).symbols if tok.startswith("@") else [tok.upper()]  # typed symbols are kept as-is (e.g. SHOP.TO)
        out.extend(s for s in syms if s not in out)
    return out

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
    filters: dict = field(default_factory=dict)       # the rules used to build it
    removed: list = field(default_factory=list)       # [dropped, kept instead, correlation]
    rejected: int = 0                                  # stocks removed by the price/volume/history rules

    @property
    def symbols(self) -> list[str]:
        return [s for syms in self.by_sector.values() for s in syms]

    def to_json(self) -> dict:
        return {"name": self.name, "metric": self.metric, "top_n": self.top_n,
                "created": self.created, "by_sector": self.by_sector,
                "filters": self.filters, "removed": self.removed, "rejected": self.rejected}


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


@dataclass
class Filters:
    """Rules applied before ranking. A value of 0 switches a rule off (max_corr: 1.0 switches it off)."""
    min_price: float = 10.0              # last close, dollars
    min_dollar_volume: float = 20e6      # average daily shares x price over the last 3 months
    min_years: float = 5.0               # trading history required
    max_corr: float = 0.90               # drop a stock this correlated with a larger one already kept
    corr_years: float = 2.0              # window used to measure correlation

    @property
    def uses_stats(self) -> bool:
        return self.min_price > 0 or self.min_dollar_volume > 0 or self.min_years > 0

    @property
    def uses_corr(self) -> bool:
        return 0 < self.max_corr < 1


def fetch_stats(symbols: list[str], years: float = 5.0) -> dict[str, dict]:
    """One batch download -> {symbol: {price, dollar_volume, first_date}} (first_date: first bar seen)."""
    import pandas as pd
    import yfinance as yf

    years = max(years, 0.3)
    start = (datetime.now(timezone.utc) - pd.Timedelta(days=int(years * 365.25) + 10)).strftime("%Y-%m-%d")
    df = yf.download(symbols, start=start, interval="1d", auto_adjust=False, progress=False,
                     group_by="column", threads=True)
    out: dict[str, dict] = {}
    if df is None or df.empty:
        return out
    close, vol = df["Close"], df["Volume"]
    for s in symbols:
        try:
            c = close[s].dropna()
            if c.empty:
                continue
            dv = (c * vol[s].reindex(c.index)).tail(63).dropna()
            out[s] = {"price": float(c.iloc[-1]), "dollar_volume": float(dv.mean()) if len(dv) else 0.0,
                      "first_date": c.index[0].strftime("%Y-%m-%d"), "last_date": c.index[-1].strftime("%Y-%m-%d"),
                      "window_start": start}
        except KeyError:
            continue
    return out


def apply_filters(stats: dict[str, dict], symbols: list[str], f: Filters) -> tuple[list[str], dict[str, str]]:
    """Split ``symbols`` into (kept, {rejected: reason}). A stock with no data is rejected."""
    from datetime import date, timedelta

    kept, rejected = [], {}
    for s in symbols:
        st = stats.get(s)
        if not st:
            rejected[s] = "no price data"
        elif f.min_price > 0 and st["price"] < f.min_price:
            rejected[s] = f"price {st['price']:.2f} below {f.min_price:g}"
        elif f.min_dollar_volume > 0 and st["dollar_volume"] < f.min_dollar_volume:
            rejected[s] = f"dollar volume {st['dollar_volume'] / 1e6:.1f}M below {f.min_dollar_volume / 1e6:g}M"
        elif f.min_years > 0 and date.fromisoformat(st["first_date"]) > (
                date.fromisoformat(st["window_start"]) + timedelta(days=14)):
            rejected[s] = f"history starts {st['first_date']} (needs {f.min_years:g} years)"
        else:
            kept.append(s)
    return kept, rejected


def fetch_returns(symbols: list[str], years: float = 2.0):
    """Daily returns table (one column per symbol) for correlation work."""
    import pandas as pd
    import yfinance as yf

    start = (datetime.now(timezone.utc) - pd.Timedelta(days=int(years * 365.25))).strftime("%Y-%m-%d")
    df = yf.download(symbols, start=start, interval="1d", auto_adjust=True, progress=False,
                     group_by="column", threads=True)
    if df is None or df.empty:
        raise UniverseError("No price data came back for the correlation check.")
    close = df["Close"]
    if getattr(close, "ndim", 2) == 1:  # a single symbol comes back as a Series
        close = close.to_frame(symbols[0])
    return close.pct_change(fill_method=None).dropna(how="all")


def correlated_pairs(returns, threshold: float = 0.90, min_overlap: int = 60) -> list[tuple[str, str, float]]:
    """Pairs whose daily-return correlation is at least ``threshold``, strongest first."""
    import numpy as np

    c = returns.corr(min_periods=min_overlap)
    cols = list(c.columns)
    vals = c.to_numpy()
    out = []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            v = vals[i, j]
            if not np.isnan(v) and v >= threshold:
                out.append((cols[i], cols[j], round(float(v), 4)))
    return sorted(out, key=lambda t: -t[2])


def build_universe(constituents: list[dict], scores: dict[str, float], top_n: int = DEFAULT_TOP_N,
                   metric: str = "market_cap", name: str = "", returns=None,
                   max_corr: float | None = None) -> Universe:
    """Keep the ``top_n`` highest-scoring symbols of every sector.

    Symbols without a score are skipped. With ``returns`` and ``max_corr`` a symbol is also skipped
    when it is at least that correlated with a higher-ranked symbol already kept (in any sector), and
    the next-best stock of its sector takes the slot.
    """
    if top_n < 1:
        raise UniverseError("Keep at least 1 stock per sector.")
    cand = [c for c in constituents if c["symbol"] in scores]
    if not cand:
        raise UniverseError("No prices or market caps came back, so nothing could be ranked.")
    corr = returns.corr(min_periods=60) if (returns is not None and max_corr and max_corr < 1) else None
    kept: list[dict] = []
    counts: dict[str, int] = {}
    removed: list = []
    for c in sorted(cand, key=lambda c: (-scores[c["symbol"]], c["symbol"])):
        if counts.get(c["sector"], 0) >= top_n:
            continue
        twin = None
        if corr is not None and c["symbol"] in corr.columns:
            for k in kept:
                if k["symbol"] in corr.columns:
                    v = corr.at[c["symbol"], k["symbol"]]
                    if v == v and v >= max_corr:  # v == v: not NaN
                        twin = (k["symbol"], round(float(v), 4))
                        break
        if twin:
            removed.append([c["symbol"], twin[0], twin[1]])
            continue
        kept.append(c)
        counts[c["sector"]] = counts.get(c["sector"], 0) + 1
    by_sector = {s: [c["symbol"] for c in kept if c["sector"] == s] for s in sorted(counts)}
    return Universe(name=name, metric=metric, top_n=top_n,
                    created=datetime.now(timezone.utc).strftime("%Y-%m-%d"), by_sector=by_sector,
                    removed=removed)


def build_pipeline(top_n: int = DEFAULT_TOP_N, metric: str = "market_cap", filters: Filters | None = None,
                   constituents: list[dict] | None = None,
                   progress: Callable[[str, int, int], None] | None = None,
                   cancelled: Callable[[], bool] | None = None) -> Universe:
    """Download -> filter -> rank -> (de-duplicate by correlation) -> Universe. Shared by the app and the CLI."""
    from dataclasses import asdict

    f = filters or Filters()
    say = progress or (lambda *_: None)

    def stop():
        if cancelled and cancelled():
            raise UniverseError("Cancelled.")

    say("Downloading the S&P 500 list", 0, 0)
    cons = constituents or fetch_constituents()
    syms = [c["symbol"] for c in cons]
    rejected: dict[str, str] = {}
    stop()
    if f.uses_stats:
        say("Checking price, volume and history", 0, 0)
        syms, rejected = apply_filters(fetch_stats(syms, f.min_years), syms, f)
        stop()
    scores = fetch_scores(syms, metric, progress=lambda d, t: say("Ranking", d, t), cancelled=cancelled)
    stop()
    returns = None
    if f.uses_corr:
        say("Measuring correlations", 0, 0)
        returns = fetch_returns(list(scores), f.corr_years)
        stop()
    uni = build_universe(cons, scores, top_n, metric, returns=returns, max_corr=f.max_corr if f.uses_corr else None)
    uni.filters, uni.rejected = asdict(f), len(rejected)
    return uni


# ------------------------------------------------------------- import / export
_SYM_RE = re.compile(r"^[A-Z0-9^][A-Z0-9^.=\-]{0,14}$")


def parse_symbol_file(text: str, name: str = "") -> Universe:
    """Read a CSV or plain-text symbol list into a Universe.

    Accepts one symbol per line, comma/space separated symbols, or a CSV with a ``Symbol``/``Ticker``
    column and an optional ``Sector`` column. Lines starting with ``#`` are ignored.
    """
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    by_sector: dict[str, list[str]] = {}

    def add(sector: str, sym: str):
        sym = sym.strip().upper()
        if not _SYM_RE.match(sym):
            raise UniverseError(f"'{sym}' does not look like a ticker symbol.")
        if not any(sym in v for v in by_sector.values()):
            by_sector.setdefault(sector or "Imported", []).append(sym)

    header = [h.strip().lower() for h in next(csv.reader([lines[0]]))] if lines else []
    sym_col = next((i for i, h in enumerate(header) if h in ("symbol", "ticker", "symbols")), None)
    if sym_col is not None:
        sec_col = next((i for i, h in enumerate(header) if h in ("sector", "gics sector")), None)
        for row in csv.reader(lines[1:]):
            if len(row) > sym_col and row[sym_col].strip():
                add(row[sec_col].strip() if sec_col is not None and len(row) > sec_col else "", row[sym_col])
    else:
        for tok in re.split(r"[,\s;]+", "\n".join(lines)):
            if tok:
                add("", tok)
    if not by_sector:
        raise UniverseError("No symbols found in the file.")
    return Universe(name=name, metric="imported", top_n=0,
                    created=datetime.now(timezone.utc).strftime("%Y-%m-%d"), by_sector=by_sector)


def universe_to_csv(uni: Universe) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Sector", "Rank", "Symbol"])
    for sector, syms in uni.by_sector.items():
        for i, s in enumerate(syms, 1):
            w.writerow([sector, i, s])
    return buf.getvalue()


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
                        by_sector={k: list(v) for k, v in d["by_sector"].items()},
                        filters=d.get("filters", {}), removed=d.get("removed", []),
                        rejected=int(d.get("rejected", 0)))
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

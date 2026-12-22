import pytest

from quantdesk.core import universe as u

CSV = """Symbol,Security,GICS Sector,GICS Sub-Industry
AAA,A Co,Tech,x
BBB,B Co,Tech,x
CCC,C Co,Tech,x
DDD,D Co,Energy,x
EEE,E Co,Energy,x
BRK.B,Berkshire,Financials,x
NOPE,No Data,Financials,x
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTDESK_HOME", str(tmp_path))


def test_parse_constituents_uses_yahoo_symbols():
    rows = u.parse_constituents(CSV)
    assert [r["symbol"] for r in rows][-2:] == ["BRK-B", "NOPE"]
    assert rows[0] == {"symbol": "AAA", "name": "A Co", "sector": "Tech"}


def test_parse_rejects_garbage():
    with pytest.raises(u.UniverseError):
        u.parse_constituents("foo,bar\n1,2\n")


def test_top_n_per_sector_ranked_and_skips_unscored():
    cons = u.parse_constituents(CSV)
    scores = {"AAA": 1, "BBB": 30, "CCC": 20, "DDD": 5, "EEE": 6, "BRK-B": 9}
    uni = u.build_universe(cons, scores, top_n=2)
    assert uni.by_sector == {"Energy": ["EEE", "DDD"], "Financials": ["BRK-B"], "Tech": ["BBB", "CCC"]}
    assert uni.symbols == ["EEE", "DDD", "BRK-B", "BBB", "CCC"]
    assert u.build_universe(cons, scores, top_n=7).by_sector["Tech"] == ["BBB", "CCC", "AAA"]


def test_ties_are_broken_by_symbol_for_stable_lists():
    cons = u.parse_constituents(CSV)
    uni = u.build_universe(cons, {"AAA": 1, "BBB": 1, "CCC": 1}, top_n=2)
    assert uni.by_sector["Tech"] == ["AAA", "BBB"]


def test_nothing_ranked_is_an_error():
    with pytest.raises(u.UniverseError):
        u.build_universe(u.parse_constituents(CSV), {}, top_n=3)
    with pytest.raises(u.UniverseError):
        u.build_universe(u.parse_constituents(CSV), {"AAA": 1}, top_n=0)


def test_save_load_and_expand():
    uni = u.build_universe(u.parse_constituents(CSV), {"AAA": 3, "BBB": 2, "DDD": 1}, top_n=1)
    u.save_universe("mine", uni)
    assert u.list_universes() == ["mine"]
    back = u.load_universe("mine")
    assert back.by_sector == uni.by_sector and back.name == "mine"
    assert u.expand_symbols("spy, @mine  shop.to; AAA") == ["SPY", "DDD", "AAA", "SHOP.TO"]
    u.delete_universe("mine")
    assert u.list_universes() == []


def test_unknown_universe_and_bad_names():
    with pytest.raises(u.UniverseError, match="No universe called"):
        u.expand_symbols("@missing")
    for bad in ("", "../x", "a/b", "a b"):
        with pytest.raises(u.UniverseError):
            u.check_name(bad)


def test_fetch_scores_market_cap_and_cancel(monkeypatch):
    monkeypatch.setattr(u, "_market_cap", lambda s: None if s == "BBB" else float(ord(s[0])))
    assert u.fetch_scores(["AAA", "BBB", "CCC"], "market_cap") == {"AAA": 65.0, "CCC": 67.0}
    with pytest.raises(u.UniverseError):
        u.fetch_scores(["AAA"], "market_cap", cancelled=lambda: True)
    with pytest.raises(u.UniverseError):
        u.fetch_scores(["AAA"], "pe_ratio")


def test_fetch_constituents_downloads_and_parses(monkeypatch):
    import requests

    class R:
        text = CSV

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    assert len(u.fetch_constituents("http://x")) == 7

    def boom(*a, **k):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(requests, "get", boom)
    with pytest.raises(u.UniverseError, match="Could not download"):
        u.fetch_constituents("http://x")


# ------------------------------------------------------------------ v2: filters, correlation, files
def _returns(n=200, seed=1):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    base = rng.normal(0, 0.01, n)
    df = pd.DataFrame({"AAA": base, "BBB": base + rng.normal(0, 0.0005, n),  # BBB ~ AAA
                       "CCC": rng.normal(0, 0.01, n), "DDD": rng.normal(0, 0.01, n),
                       "EEE": rng.normal(0, 0.01, n)})
    return df


def test_correlated_pairs_finds_twins_only():
    pairs = u.correlated_pairs(_returns(), 0.9)
    assert [(a, b) for a, b, _ in pairs] == [("AAA", "BBB")] and pairs[0][2] > 0.95
    assert u.correlated_pairs(_returns(), 0.999) == []


def test_build_drops_near_duplicate_and_backfills_sector():
    cons = u.parse_constituents(CSV)
    scores = {"AAA": 50, "BBB": 40, "CCC": 30, "DDD": 5, "EEE": 6}
    plain = u.build_universe(cons, scores, top_n=2)
    assert plain.by_sector["Tech"] == ["AAA", "BBB"]
    uni = u.build_universe(cons, scores, top_n=2, returns=_returns(), max_corr=0.9)
    assert uni.by_sector["Tech"] == ["AAA", "CCC"]          # BBB dropped, CCC backfills the slot
    assert uni.removed[0][:2] == ["BBB", "AAA"] and uni.removed[0][2] > 0.95
    assert u.build_universe(cons, scores, top_n=2, returns=_returns(), max_corr=1.0).by_sector["Tech"] == ["AAA", "BBB"]


def test_twin_in_another_sector_is_also_dropped():
    cons = [{"symbol": "AAA", "name": "", "sector": "Tech"}, {"symbol": "BBB", "name": "", "sector": "Comm"}]
    uni = u.build_universe(cons, {"AAA": 2, "BBB": 1}, 5, returns=_returns(), max_corr=0.9)
    assert uni.symbols == ["AAA"]  # e.g. GOOG / GOOGL


def test_apply_filters_reasons():
    st = {"OK": dict(price=50, dollar_volume=5e7, first_date="2015-01-05", window_start="2015-01-01"),
          "CHEAP": dict(price=3, dollar_volume=5e7, first_date="2015-01-05", window_start="2015-01-01"),
          "THIN": dict(price=50, dollar_volume=1e6, first_date="2015-01-05", window_start="2015-01-01"),
          "NEW": dict(price=50, dollar_volume=5e7, first_date="2022-06-01", window_start="2015-01-01")}
    kept, rej = u.apply_filters(st, ["OK", "CHEAP", "THIN", "NEW", "GONE"], u.Filters())
    assert kept == ["OK"]
    assert "price" in rej["CHEAP"] and "dollar volume" in rej["THIN"] and "history" in rej["NEW"]
    assert rej["GONE"] == "no price data"
    kept, _ = u.apply_filters(st, ["OK", "CHEAP", "THIN", "NEW"], u.Filters(0, 0, 0))
    assert kept == ["OK", "CHEAP", "THIN", "NEW"]  # all rules off


def test_pipeline_end_to_end_with_fakes(monkeypatch):
    cons = u.parse_constituents(CSV)
    stats = {s["symbol"]: dict(price=50, dollar_volume=5e7, first_date="2015-01-05", window_start="2015-01-01")
             for s in cons}
    stats["EEE"]["price"] = 2                                   # filtered out
    monkeypatch.setattr(u, "fetch_stats", lambda syms, years: stats)
    monkeypatch.setattr(u, "fetch_scores", lambda syms, metric, progress=None, cancelled=None:
                        {s: {"AAA": 50, "BBB": 40, "CCC": 30, "DDD": 5, "EEE": 6}.get(s, 1) for s in syms})
    monkeypatch.setattr(u, "fetch_returns", lambda syms, years: _returns())
    stages = []
    uni = u.build_pipeline(2, filters=u.Filters(), constituents=cons, progress=lambda s, d, t: stages.append(s))
    assert uni.by_sector["Tech"] == ["AAA", "CCC"] and uni.by_sector["Energy"] == ["DDD"]
    assert uni.rejected == 1 and uni.filters["min_price"] == 10 and uni.removed
    assert {"Checking price, volume and history", "Measuring correlations"} <= set(stages)
    with pytest.raises(u.UniverseError, match="Cancelled"):
        u.build_pipeline(2, constituents=cons, cancelled=lambda: True)


def test_filters_and_removed_survive_save_load():
    uni = u.Universe(by_sector={"Tech": ["AAA"]}, filters={"min_price": 10}, removed=[["B", "A", 0.97]], rejected=4)
    u.save_universe("x", uni)
    back = u.load_universe("x")
    assert (back.filters, back.removed, back.rejected) == ({"min_price": 10}, [["B", "A", 0.97]], 4)


def test_import_plain_text_and_csv_variants():
    a = u.parse_symbol_file("# my list\naapl, msft\nshop.to  AAPL\n^GSPC")
    assert a.symbols == ["AAPL", "MSFT", "SHOP.TO", "^GSPC"] and list(a.by_sector) == ["Imported"]
    b = u.parse_symbol_file("Ticker,Sector,Note\nxom,Energy,x\ncvx,Energy,y\nnvda,Tech,z\n")
    assert b.by_sector == {"Energy": ["XOM", "CVX"], "Tech": ["NVDA"]}
    c = u.parse_symbol_file(u.universe_to_csv(b))                # export -> import round trip
    assert c.by_sector == b.by_sector
    for bad in ("", "# only a comment", "AAPL, not a ticker!"):
        with pytest.raises(u.UniverseError):
            u.parse_symbol_file(bad)


def test_export_csv_layout():
    uni = u.Universe(by_sector={"Tech": ["AAA", "BBB"], "Energy": ["CCC"]})
    assert u.universe_to_csv(uni).splitlines() == ["Sector,Rank,Symbol", "Tech,1,AAA", "Tech,2,BBB", "Energy,1,CCC"]


def _fake_download(tickers, **kw):
    """Shaped like yfinance.download(group_by='column'): MultiIndex columns (field, ticker)."""
    import numpy as np
    import pandas as pd

    idx = pd.bdate_range(end=pd.Timestamp.now().normalize(), periods=1400)  # ~5.5 years
    rng = np.random.default_rng(0)
    cols = {}
    for t in tickers:
        px = 50 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
        v = np.full(len(idx), 1e6)
        if t == "MISSING":                   # yfinance returns an all-NaN column for unknown tickers
            px, v = px * np.nan, v * np.nan
        if t == "NEW":                       # listed 100 days ago
            px[:-100] = np.nan
            v = np.where(np.isnan(px), np.nan, v)
        cols[("Close", t)], cols[("Volume", t)] = px, v
    df = pd.DataFrame(cols, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    return df


def test_fetch_stats_and_returns_parse_yfinance_shape(monkeypatch):
    import yfinance as yf

    monkeypatch.setattr(yf, "download", _fake_download)
    st = u.fetch_stats(["AAA", "NEW", "MISSING"], years=5)
    assert set(st) == {"AAA", "NEW"} and st["AAA"]["dollar_volume"] > 1e7
    kept, rej = u.apply_filters(st, ["AAA", "NEW", "MISSING"], u.Filters(min_years=5))
    assert kept == ["AAA"] and "history" in rej["NEW"] and rej["MISSING"] == "no price data"
    r = u.fetch_returns(["AAA", "NEW"], 2)
    assert list(r.columns) == ["AAA", "NEW"] and len(r) > 400
    r1 = u.fetch_returns(["AAA"], 2)
    assert list(r1.columns) == ["AAA"]

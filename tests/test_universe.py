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

"""Command line entry point.

    quantdesk                      launch the desktop app
    quantdesk list                 list strategies, data sources and plugins
    quantdesk universe build sp500_top7 --top 7     save the 7 largest S&P 500 stocks per sector
    quantdesk run --symbols @sp500_top7 ...         use a saved universe
    quantdesk run -s covered_call -d yahoo --symbols SPY --start 2020-01-01 --end 2024-12-31 \
                  -p call_delta=0.25 --set initial_cash=50000 --out results/
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta


def _kv(items: list[str]) -> dict:
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"expected key=value, got '{it}'")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _coerce(params, values: dict) -> dict:
    known = {p.name: p for p in params}
    out = {}
    for k, v in values.items():
        if k not in known:
            raise SystemExit(f"unknown setting '{k}'. Valid: {', '.join(known)}")
        out[k] = known[k].coerce(v)
    return out


def cmd_list(_args) -> int:
    from quantdesk.core import REGISTRY

    REGISTRY.discover()
    print("Data sources:")
    for k, c in REGISTRY.datasources.items():
        print(f"  {k:20s} {c.name}")
    print("\nStrategies:")
    for k, c in sorted(REGISTRY.strategies.items(), key=lambda kv: (kv[1].category, kv[0])):
        params = ", ".join(f"{p.name}={p.default}" for p in c.params)
        print(f"  {k:20s} [{c.category}] {c.name}\n  {'':20s} {params}")
    print("\nPanels:", ", ".join(REGISTRY.panels) or "-")
    bad = [p for p in REGISTRY.plugins if not p.ok]
    for p in bad:
        print(f"\nFAILED plugin {p.name} ({p.origin}):\n{p.error}")
    return 1 if bad else 0


def cmd_run(args) -> int:
    from quantdesk.core import REGISTRY, BacktestConfig, config, run_backtest
    from quantdesk.core.settings import BACKTEST_PARAMS, OPTION_MODEL_PARAMS

    REGISTRY.discover()
    if args.strategy not in REGISTRY.strategies:
        raise SystemExit(f"unknown strategy '{args.strategy}'. Try: quantdesk list")
    if args.source not in REGISTRY.datasources:
        raise SystemExit(f"unknown data source '{args.source}'")
    scls = REGISTRY.strategies[args.strategy]
    dcls = REGISTRY.datasources[args.source]
    src_values = dict(config.get(f"source.{args.source}", {}) or {})
    src_values.update(_kv(args.source_param))
    source = dcls(**{k: v for k, v in src_values.items() if k in {p.name for p in dcls.params}})
    strategy = scls(**_kv(args.param))
    settings = _coerce(BACKTEST_PARAMS + OPTION_MODEL_PARAMS, _kv(args.set))
    from quantdesk.core import universe

    try:
        symbols = universe.expand_symbols(args.symbols)
    except universe.UniverseError as exc:
        raise SystemExit(str(exc))
    cfg = BacktestConfig(
        symbols=symbols,
        start=datetime.strptime(args.start, "%Y-%m-%d").date(),
        end=datetime.strptime(args.end, "%Y-%m-%d").date() if args.end else date.today() - timedelta(days=1),
        interval=args.interval, **settings)
    from quantdesk.core import DataError

    try:
        res = run_backtest(strategy, source, cfg, log=lambda m: print(m, file=sys.stderr))
    except (DataError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"\n{res.title}\n" + "-" * len(res.title))
    for k, v in res.metrics.items():
        print(f"  {k:28s} {v:>14,.2f}" if isinstance(v, float) else f"  {k:28s} {v:>14}")
    if args.out:
        paths = res.export(args.out)
        print("\nWrote:", *paths, sep="\n  ")
    return 0


def cmd_universe(args) -> int:
    from quantdesk.core import universe as u

    try:
        if args.action == "list":
            for n in u.list_universes() or ["(none saved)"]:
                print(n)
            return 0
        if args.action == "show":
            uni = u.load_universe(args.name)
            for sec, syms in uni.by_sector.items():
                print(f"{sec:26s} {', '.join(syms)}")
            print(f"\n{len(uni.symbols)} symbols, top {uni.top_n} per sector by {uni.metric}, built {uni.created}")
            return 0
        cons = u.fetch_constituents()
        print(f"Ranking {len(cons)} stocks by {args.metric}…", file=sys.stderr)
        scores = u.fetch_scores([c["symbol"] for c in cons], args.metric,
                                progress=lambda d, t: print(f"\r  {d}/{t}", end="", file=sys.stderr))
        print(file=sys.stderr)
        uni = u.build_universe(cons, scores, args.top, args.metric)
        path = u.save_universe(args.name, uni)
    except u.UniverseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for sec, syms in uni.by_sector.items():
        print(f"{sec:26s} {', '.join(syms)}")
    print(f"\n{len(uni.symbols)} symbols saved to {path}. Use it with --symbols @{args.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("gui", "app"):
        from quantdesk.ui.app import main as gui

        return gui()
    ap = argparse.ArgumentParser(prog="quantdesk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list plugins").set_defaults(fn=cmd_list)
    un = sub.add_parser("universe", help="build, list or show top-N-per-sector stock lists")
    un.add_argument("action", choices=["build", "list", "show"])
    un.add_argument("name", nargs="?", default="sp500_top7")
    un.add_argument("--top", type=int, default=7, help="stocks to keep per sector (default 7)")
    un.add_argument("--metric", default="market_cap", choices=["market_cap", "dollar_volume"])
    un.set_defaults(fn=cmd_universe)
    r = sub.add_parser("run", help="run a backtest headless")
    r.add_argument("-s", "--strategy", required=True)
    r.add_argument("-d", "--source", default="yahoo")
    r.add_argument("--symbols", required=True, help="comma separated")
    r.add_argument("--start", required=True, help="YYYY-MM-DD")
    r.add_argument("--end", help="YYYY-MM-DD (default yesterday)")
    r.add_argument("--interval", default="1d")
    r.add_argument("-p", "--param", action="append", help="strategy param key=value")
    r.add_argument("--source-param", action="append", help="data source param key=value")
    r.add_argument("--set", action="append", help="backtest setting key=value, e.g. initial_cash=50000")
    r.add_argument("--out", help="folder to export CSVs")
    r.set_defaults(fn=cmd_run)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())

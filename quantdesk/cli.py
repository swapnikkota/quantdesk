"""Command line entry point.

    quantdesk                      launch the desktop app
    quantdesk list                 list strategies, data sources and plugins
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
    cfg = BacktestConfig(
        symbols=[s for s in args.symbols.replace(" ", ",").split(",") if s],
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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("gui", "app"):
        from quantdesk.ui.app import main as gui

        return gui()
    ap = argparse.ArgumentParser(prog="quantdesk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list plugins").set_defaults(fn=cmd_list)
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

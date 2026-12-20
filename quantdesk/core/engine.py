"""Event-driven bar-by-bar backtest engine for equities and listed options."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Callable

import numpy as np
import pandas as pd

from . import metrics as metrics_mod
from .data import DataSource
from .options import (OptionContract, bs_delta, bs_price, pick_expiry, realized_vol,
                      round_strike, strike_increment)
from .portfolio import Fill, Instrument, Portfolio, multiplier
from .strategy import Strategy


@dataclass
class BacktestConfig:
    symbols: list[str]
    start: date
    end: date
    interval: str = "1d"
    initial_cash: float = 100_000.0
    # execution
    fill_mode: str = "next_open"          # next_open | close
    slippage_bps: float = 5.0             # equities, per side
    commission_per_share: float = 0.0
    commission_min: float = 0.0
    commission_per_contract: float = 0.65
    option_half_spread_pct: float = 3.0   # % of mid paid per side on options
    allow_short: bool = False
    # option model
    risk_free_rate: float = 0.04
    iv_lookback: int = 20
    iv_multiplier: float = 1.10           # implied vol ~ realized vol x this
    iv_floor: float = 0.10
    put_skew: float = 0.10                # +10% IV per 10% OTM on the put side
    use_market_option_prices: bool = True # use source option bars when available
    option_settlement: str = "physical"   # physical | cash
    benchmark: str = ""                   # defaults to first symbol


@dataclass
class Order:
    legs: list[tuple[Instrument, float]]
    tag: str = ""
    placed: date | None = None


@dataclass
class OptionHolding:
    contract: OptionContract
    qty: float
    avg_price: float
    mid: float
    dte: int

    @property
    def pnl_pct(self) -> float:
        """Profit as % of entry premium (positive = profitable, for longs and shorts)."""
        if self.avg_price <= 0:
            return 0.0
        return (self.mid - self.avg_price) / self.avg_price * (1 if self.qty > 0 else -1) * 100


@dataclass
class BacktestResult:
    strategy_name: str
    strategy_params: dict
    source_name: str
    config: BacktestConfig
    equity: pd.DataFrame
    fills: pd.DataFrame
    metrics: dict
    prices: dict[str, pd.DataFrame]
    log: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        syms = ",".join(self.config.symbols)
        return f"{self.strategy_name} | {syms} | {self.config.start}..{self.config.end}"

    def export(self, folder) -> list[str]:
        from pathlib import Path
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for name, df in (("equity", self.equity), ("fills", self.fills)):
            p = folder / f"{name}.csv"
            df.to_csv(p)
            paths.append(str(p))
        p = folder / "summary.csv"
        rows = [("strategy", self.strategy_name), ("source", self.source_name)]
        rows += [(f"param.{k}", v) for k, v in self.strategy_params.items()]
        rows += [(f"config.{k}", v) for k, v in asdict(self.config).items()]
        rows += [(k, v) for k, v in self.metrics.items()]
        pd.DataFrame(rows, columns=["field", "value"]).to_csv(p, index=False)
        paths.append(str(p))
        (folder / "log.txt").write_text("\n".join(self.log))
        return paths


class OptionPricer:
    """Model prices (Black-Scholes on realized vol) with optional market data override."""

    def __init__(self, engine: "Engine", source: DataSource | None) -> None:
        self.e = engine
        cfg = engine.cfg
        self.cfg = cfg
        self.source = source if (source is not None and source.supports_options
                                 and cfg.use_market_option_prices) else None
        ppy = metrics_mod.PERIODS.get(cfg.interval, 252)
        self.rv = {s: realized_vol(df["close"], cfg.iv_lookback, ppy) for s, df in engine.data.items()}
        self._market: dict[str, pd.DataFrame | None] = {}
        self.market_hits = 0
        self.model_hits = 0

    def iv(self, sym: str, ts: pd.Timestamp, spot: float, strike: float, at_open: bool) -> float:
        rv = self.rv[sym]
        loc = rv.index.searchsorted(ts, side="left" if at_open else "right") - 1
        base = rv.iloc[loc] if loc >= 0 else np.nan
        if not np.isfinite(base):
            base = 0.25
        iv = max(self.cfg.iv_floor, base * self.cfg.iv_multiplier)
        if strike < spot and self.cfg.put_skew:
            iv *= 1 + self.cfg.put_skew * ((spot - strike) / spot) / 0.10
        return iv

    def _market_bar(self, c: OptionContract, ts: pd.Timestamp) -> pd.Series | None:
        if self.source is None:
            return None
        key = c.occ_symbol
        if key not in self._market:
            try:
                df = self.source.fetch_option_bars(key, self.cfg.start - timedelta(days=60), c.expiry)
                self._market[key] = df if df is not None and len(df) else None
            except Exception as exc:  # network / entitlement problems -> model
                self.e.log(f"option data unavailable for {key}: {exc}")
                self._market[key] = None
        df = self._market[key]
        if df is None:
            return None
        day = ts.normalize()
        if day in df.index:
            return df.loc[day]
        return None

    def mid(self, c: OptionContract, ts: pd.Timestamp, spot: float, at_open: bool) -> float:
        bar = self._market_bar(c, ts)
        if bar is not None:
            v = bar["open"] if at_open else bar["close"]
            if np.isfinite(v) and v > 0:
                self.market_hits += 1
                return float(v)
        self.model_hits += 1
        T = c.years_to_expiry(ts.date())
        if at_open:
            T += 0.75 / 365.0  # most of the session left
        return bs_price(spot, c.strike, T, self.cfg.risk_free_rate,
                        self.iv(c.underlying, ts, spot, c.strike, at_open), c.right)

    def delta(self, c: OptionContract, ts: pd.Timestamp, spot: float) -> float:
        T = c.years_to_expiry(ts.date())
        return bs_delta(spot, c.strike, T, self.cfg.risk_free_rate,
                        self.iv(c.underlying, ts, spot, c.strike, False), c.right)


class Context:
    """The strategy's view of the world on the current bar."""

    def __init__(self, engine: "Engine") -> None:
        self._e = engine
        self.state: dict = {}

    # -- time & data -----------------------------------------------------
    @property
    def symbols(self) -> list[str]:
        return list(self._e.cfg.symbols)

    @property
    def now(self) -> pd.Timestamp:
        return self._e.ts

    @property
    def today(self) -> date:
        return self._e.ts.date()

    @property
    def bar_index(self) -> int:
        return self._e.i

    def has_data(self, sym: str) -> bool:
        return np.isfinite(self._e.px(sym, "close"))

    def close(self, sym: str) -> float:
        return self._e.px(sym, "close")

    def open(self, sym: str) -> float:
        return self._e.px(sym, "open")

    def high(self, sym: str) -> float:
        return self._e.px(sym, "high")

    def low(self, sym: str) -> float:
        return self._e.px(sym, "low")

    def volume(self, sym: str) -> float:
        return self._e.px(sym, "volume")

    def history(self, sym: str, fld: str = "close", n: int | None = None) -> pd.Series:
        """Bars up to and including the current one (never the future)."""
        df = self._e.data[sym]
        end = df.index.searchsorted(self._e.ts, side="right")
        s = df[fld].iloc[:end]
        return s if n is None else s.iloc[-n:]

    # -- account -----------------------------------------------------------
    @property
    def cash(self) -> float:
        return self._e.pf.cash

    @property
    def equity(self) -> float:
        return self._e.equity_now()

    @property
    def buying_power(self) -> float:
        """Cash not reserved against short options / short stock."""
        return self._e.pf.cash - self._e.requirement_now()

    def position(self, sym: str) -> float:
        return self._e.pf.qty(sym)

    def option_positions(self, sym: str | None = None) -> list[OptionHolding]:
        out = []
        for c, p in self._e.pf.option_positions(sym).items():
            mid = self.option_price(c)
            out.append(OptionHolding(c, p.qty, p.avg_price, mid, (c.expiry - self.today).days))
        return sorted(out, key=lambda h: (h.contract.expiry, h.contract.strike))

    def has_pending(self, sym: str | None = None) -> bool:
        for o in self._e.pending:
            for inst, _ in o.legs:
                u = inst.underlying if isinstance(inst, OptionContract) else inst
                if sym is None or u == sym:
                    return True
        return False

    # -- equity orders -------------------------------------------------------
    def buy(self, sym: str, qty: float, tag: str = "") -> None:
        if qty > 0:
            self._e.submit(Order([(sym, float(qty))], tag))

    def sell(self, sym: str, qty: float, tag: str = "") -> None:
        if qty > 0:
            self._e.submit(Order([(sym, -float(qty))], tag))

    def order_target_shares(self, sym: str, target: float, tag: str = "") -> None:
        delta = float(target) - self.position(sym)
        if abs(delta) >= 1:
            self._e.submit(Order([(sym, delta)], tag))

    def order_target_value(self, sym: str, value: float, tag: str = "", tolerance: float = 0.0) -> None:
        """Trade to hold ``value`` dollars of ``sym``. Skips changes smaller than
        ``tolerance`` (fraction of the target) to avoid tiny rebalancing trades."""
        px = self.close(sym)
        if not (px > 0 and np.isfinite(px)):
            return
        target = math.floor(value / px) if value >= 0 else -math.floor(-value / px)
        held = self.position(sym)
        if tolerance and target and abs(target - held) <= abs(target) * tolerance:
            return
        self.order_target_shares(sym, target, tag)

    def order_target_percent(self, sym: str, pct: float, tag: str = "", tolerance: float = 0.0) -> None:
        self.order_target_value(sym, self.equity * pct, tag, tolerance)

    def close_position(self, sym: str, tag: str = "") -> None:
        self.order_target_shares(sym, 0, tag)

    # -- options ---------------------------------------------------------------
    def find_option(self, sym: str, right: str, dte: int = 30, delta: float | None = None,
                    strike: float | None = None, moneyness: float | None = None,
                    expiry_style: str = "weekly") -> OptionContract:
        """Build a listed-style contract.

        Choose the strike by absolute ``delta`` (e.g. 0.30), by ``moneyness``
        (strike / spot, e.g. 1.05) or by an explicit ``strike``; default ATM.
        """
        right = right.upper()[0]
        spot = self.close(sym)
        expiry = pick_expiry(self.today, dte, expiry_style)
        if strike is not None:
            k = round_strike(strike, spot)
        elif moneyness is not None:
            k = round_strike(spot * moneyness, spot)
        elif delta is not None:
            inc = strike_increment(spot)
            lo, hi = round_strike(spot * 0.4, spot), round_strike(spot * 1.6, spot)
            ks = np.arange(lo, hi + inc / 2, inc)
            target = abs(delta)
            best, best_err = round_strike(spot, spot), 9e9
            for kk in ks:
                c = OptionContract(sym, expiry, round(float(kk), 2), right)
                err = abs(abs(self._e.pricer.delta(c, self.now, spot)) - target)
                if err < best_err:
                    best, best_err = round(float(kk), 2), err
            k = best
        else:
            k = round_strike(spot, spot)
        return OptionContract(sym, expiry, float(k), right)

    def option_price(self, c: OptionContract) -> float:
        return self._e.pricer.mid(c, self.now, self.close(c.underlying), at_open=False)

    def option_delta(self, c: OptionContract) -> float:
        return self._e.pricer.delta(c, self.now, self.close(c.underlying))

    def implied_vol(self, sym: str) -> float:
        s = self.close(sym)
        return self._e.pricer.iv(sym, self.now, s, s, at_open=False)

    def trade_option(self, c: OptionContract, qty: float, tag: str = "") -> None:
        """qty > 0 buys, qty < 0 sells (writes) contracts."""
        if qty:
            self._e.submit(Order([(c, float(qty))], tag))

    def trade_combo(self, legs: list[tuple[Instrument, float]], tag: str = "") -> None:
        """Multi-leg order filled atomically (buying power checked on the net position)."""
        legs = [(i, float(q)) for i, q in legs if q]
        if legs:
            self._e.submit(Order(legs, tag))

    def close_option(self, c: OptionContract, tag: str = "") -> None:
        q = self._e.pf.qty(c)
        if q:
            self.trade_option(c, -q, tag)

    def margin_for(self, legs: list[tuple[Instrument, float]]) -> float:
        """Extra cash that opening ``legs`` would tie up (before premium)."""
        e = self._e
        spot = {s: e.px(s, "close") for s in e.cfg.symbols}
        before = Portfolio.requirement(e.pf.qty_map(), spot)
        q = e.pf.qty_map()
        for i, d in legs:
            q[i] = q.get(i, 0.0) + d
        return Portfolio.requirement(q, spot) - before

    def log(self, msg: str) -> None:
        self._e.log(msg)


class Engine:
    def __init__(self, cfg: BacktestConfig, data: dict[str, pd.DataFrame],
                 source: DataSource | None = None) -> None:
        self.cfg = cfg
        cfg.symbols = [s.strip().upper() for s in cfg.symbols if s.strip()]
        missing = [s for s in cfg.symbols if s not in data]
        if missing:
            raise ValueError(f"no data for {missing}")
        self.data = {s: data[s] for s in cfg.symbols}
        self.source = source
        idx = sorted(set().union(*[set(df.index) for df in self.data.values()]))
        idx = pd.DatetimeIndex(idx)
        self.full_index = idx
        start, end = pd.Timestamp(cfg.start), pd.Timestamp(cfg.end) + pd.Timedelta(days=1)
        self.index = idx[(idx >= start) & (idx < end)]
        if len(self.index) < 2:
            raise ValueError("not enough bars in the selected date range")
        # aligned arrays (forward-filled after each symbol's first bar)
        self.aligned = {s: df.reindex(idx).ffill() for s, df in self.data.items()}
        self.pf = Portfolio(cfg.initial_cash)
        self.pending: list[Order] = []
        self.logs: list[str] = []
        self.i = 0
        self.ts = self.index[0]
        self.pricer = OptionPricer(self, source)
        self.ctx = Context(self)
        self.strategy: Strategy | None = None

    # -- helpers ---------------------------------------------------------------
    def log(self, msg: str) -> None:
        self.logs.append(f"{self.ts:%Y-%m-%d} {msg}")

    def px(self, sym: str, fld: str) -> float:
        try:
            return float(self.aligned[sym].at[self.ts, fld])
        except KeyError:
            return float("nan")

    def spot_map(self, fld: str = "close") -> dict[str, float]:
        return {s: self.px(s, fld) for s in self.cfg.symbols}

    def requirement_now(self, fld: str = "close") -> float:
        return Portfolio.requirement(self.pf.qty_map(), self.spot_map(fld))

    def equity_now(self, fld: str = "close") -> float:
        eq = self.pf.cash
        at_open = fld == "open"
        for inst, pos in self.pf.positions.items():
            if isinstance(inst, OptionContract):
                s = self.px(inst.underlying, fld)
                eq += pos.qty * self.pricer.mid(inst, self.ts, s, at_open) * inst.multiplier
            else:
                p = self.px(inst, fld)
                if np.isfinite(p):
                    eq += pos.qty * p
        return eq

    def submit(self, order: Order) -> None:
        order.placed = self.ts.date()
        self.pending.append(order)

    def _commission(self, inst: Instrument, qty: float) -> float:
        if isinstance(inst, OptionContract):
            return self.cfg.commission_per_contract * abs(qty)
        c = self.cfg.commission_per_share * abs(qty)
        return max(self.cfg.commission_min, c) if qty else 0.0

    def _exec_price(self, inst: Instrument, qty: float, fld: str) -> float:
        side = 1 if qty > 0 else -1
        if isinstance(inst, OptionContract):
            s = self.px(inst.underlying, fld)
            mid = self.pricer.mid(inst, self.ts, s, at_open=(fld == "open"))
            half = max(0.01, mid * self.cfg.option_half_spread_pct / 100)
            return max(0.0, round(mid + side * half, 2))
        p = self.px(inst, fld)
        return p * (1 + side * self.cfg.slippage_bps / 1e4)

    def _execute(self, order: Order, fld: str) -> None:
        legs = []
        for inst, q in order.legs:
            if isinstance(inst, OptionContract) and inst.expiry < self.ts.date():
                self.log(f"SKIP {order.tag or 'order'}: {inst} expired before it could fill")
                return
            u = inst.underlying if isinstance(inst, OptionContract) else inst
            if not np.isfinite(self.px(u, fld)):
                self.log(f"REJECT {inst}: no price")
                return
            legs.append([inst, q])
        # shorting check
        if not self.cfg.allow_short:
            for leg in legs:
                inst, q = leg
                if isinstance(inst, str) and q < 0:
                    have = self.pf.qty(inst)
                    if have + q < -1e-9:
                        leg[1] = -max(0.0, have)
            legs = [l for l in legs if abs(l[1]) > 1e-9]
            if not legs:
                return
        prices = [self._exec_price(i, q, fld) for i, q in legs]
        spot = self.spot_map(fld)
        q_now = self.pf.qty_map()

        def reduces(i, q):
            h = q_now.get(i, 0.0)
            return h != 0 and (h > 0) != (q > 0) and abs(q) <= abs(h) + 1e-9

        # writing an option nobody bids on is impossible; abandoning a worthless long is fine
        if any(isinstance(i, OptionContract) and q < 0 and p <= 0 and not reduces(i, q)
               for (i, q), p in zip(legs, prices)):
            self.log(f"REJECT {order.tag or 'order'}: option has no bid")
            return

        if not all(reduces(i, q) for i, q in legs):
            def free_after(scale: float) -> float:
                qm = dict(q_now)
                cash = self.pf.cash
                for (i, q), p in zip(legs, prices):
                    qq = q * scale
                    qm[i] = qm.get(i, 0.0) + qq
                    cash -= qq * p * multiplier(i) + self._commission(i, qq)
                return cash - Portfolio.requirement(qm, spot)

            if free_after(1.0) < -1e-6:
                single_stock_buy = len(legs) == 1 and isinstance(legs[0][0], str) and legs[0][1] > 0
                if single_stock_buy:
                    i, q = legs[0]
                    unit = prices[0] + self.cfg.commission_per_share
                    avail = self.pf.cash - Portfolio.requirement(q_now, spot) - self.cfg.commission_min
                    new_q = math.floor(max(0.0, avail) / unit)
                    if new_q < 1:
                        self.log(f"REJECT buy {i}: insufficient cash")
                        return
                    legs[0][1] = float(new_q)
                else:
                    self.log(f"REJECT {order.tag or 'order'}: insufficient buying power "
                             f"({', '.join(f'{q:+g} {i}' for i, q in legs)})")
                    return
        for (inst, q), p in zip(legs, prices):
            fill = self.pf.apply(self.ts.date(), inst, q, p, self._commission(inst, q), tag=order.tag)
            if self.strategy is not None:
                self.strategy.on_fill(self.ctx, fill)

    def _process_pending(self, fld: str) -> None:
        orders, self.pending = self.pending, []
        for o in orders:
            self._execute(o, fld)

    def _settle_expiries(self, next_ts: pd.Timestamp | None) -> None:
        today = self.ts.date()
        for c, pos in list(self.pf.option_positions().items()):
            last_session = c.expiry <= today or (next_ts is not None and next_ts.date() > c.expiry)
            if not last_session:
                continue
            s = self.px(c.underlying, "close")
            intrinsic = c.intrinsic(s)
            q = pos.qty
            if intrinsic > 0 and self.cfg.option_settlement == "physical":
                assigned = q < 0
                kind = "assignment" if assigned else "exercise"
                self.pf.apply(today, c, -q, 0.0, 0.0, kind=kind, tag="expiry")
                shares = q * c.multiplier * (1 if c.right == "C" else -1)
                f = self.pf.apply(today, c.underlying, shares, c.strike, 0.0, kind=kind, tag=str(c))
                self.log(f"{kind.upper()} {q:+g} {c} @ spot {s:.2f} -> {shares:+g} sh @ {c.strike:g}")
                if self.strategy is not None:
                    self.strategy.on_fill(self.ctx, f)
            else:
                self.pf.apply(today, c, -q, intrinsic, 0.0, kind="expiry", tag="expiry")
                if intrinsic > 0:
                    self.log(f"CASH SETTLE {q:+g} {c} @ {intrinsic:.2f}")

    # -- main loop ---------------------------------------------------------------
    def run(self, strategy: Strategy, progress: Callable[[float], None] | None = None,
            source_name: str = "") -> BacktestResult:
        self.strategy = strategy
        ctx = self.ctx
        strategy.on_start(ctx)
        rows = []
        n = len(self.index)
        for i, ts in enumerate(self.index):
            self.i, self.ts = i, ts
            if self.cfg.fill_mode == "next_open":
                self._process_pending("open")
            strategy.on_bar(ctx)
            if self.cfg.fill_mode == "close":
                self._process_pending("close")
            next_ts = self.index[i + 1] if i + 1 < n else None
            self._settle_expiries(next_ts)
            eq = self.equity_now()
            stock_val = sum(p.qty * self.px(s, "close") for s, p in self.pf.stock_positions().items())
            rows.append((ts, eq, self.pf.cash, stock_val, eq - self.pf.cash - stock_val,
                         self.requirement_now()))
            if progress and (i % 25 == 0 or i == n - 1):
                progress((i + 1) / n)
        strategy.on_finish(ctx)
        if self.pending:
            self.log(f"{len(self.pending)} order(s) still pending at end of test (not filled)")

        eq = pd.DataFrame(rows, columns=["date", "equity", "cash", "stock_value", "option_value",
                                         "margin_reserved"]).set_index("date")
        bench_sym = (self.cfg.benchmark or self.cfg.symbols[0]).upper()
        if bench_sym in self.aligned:
            b = self.aligned[bench_sym]["close"].reindex(eq.index)
            first = b.dropna().iloc[0] if b.notna().any() else np.nan
            eq["benchmark"] = b / first * self.cfg.initial_cash
        eq["drawdown"] = metrics_mod.drawdown(eq["equity"])
        fills = pd.DataFrame([f.as_dict() for f in self.pf.fills])
        if fills.empty:
            fills = pd.DataFrame(columns=["date", "symbol", "instrument", "kind", "side", "qty", "price",
                                          "multiplier", "value", "commission", "realized_pnl", "tag"])
        m = metrics_mod.compute(eq["equity"], fills, self.cfg.interval,
                                eq.get("benchmark"), self.cfg.risk_free_rate)
        if any(isinstance(i, OptionContract) for i in (f.instrument for f in self.pf.fills)):
            total = self.pricer.market_hits + self.pricer.model_hits
            if total:
                m["Option prices from market %"] = self.pricer.market_hits / total * 100
        return BacktestResult(
            strategy_name=strategy.name, strategy_params=strategy.param_values(),
            source_name=source_name, config=self.cfg, equity=eq, fills=fills, metrics=m,
            prices={s: df.loc[(df.index >= self.index[0]) & (df.index <= self.index[-1])]
                    for s, df in self.data.items()},
            log=self.logs)


def load_data(source: DataSource, symbols: list[str], start: date, end: date, interval: str,
              warmup_bars: int = 0, log: Callable[[str], None] | None = None) -> dict[str, pd.DataFrame]:
    """Fetch every symbol, including enough history before ``start`` for indicators."""
    per_year = metrics_mod.PERIODS.get(interval, 252)
    days = int(warmup_bars / per_year * 365 * 1.5) + 10 if warmup_bars else 10
    if interval != "1d" and interval != "1wk":
        days = max(days, 5)
    fetch_start = start - timedelta(days=days)
    out = {}
    for s in symbols:
        s = s.strip().upper()
        if not s:
            continue
        if log:
            log(f"Loading {s} from {source.name}...")
        out[s] = source.get_bars(s, fetch_start, end, interval)
    return out


def run_backtest(strategy: Strategy, source: DataSource, cfg: BacktestConfig,
                 progress: Callable[[float], None] | None = None,
                 log: Callable[[str], None] | None = None) -> BacktestResult:
    """Convenience wrapper: fetch data, run the engine, return results."""
    data = load_data(source, cfg.symbols, cfg.start, cfg.end, cfg.interval,
                     max(strategy.warmup_bars(), cfg.iv_lookback + 5), log)
    engine = Engine(cfg, data, source)
    return engine.run(strategy, progress, source.name)

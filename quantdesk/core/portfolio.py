"""Cash, positions, fills and a payoff-based buying-power model."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Mapping, Union

import numpy as np

from .options import OptionContract

Instrument = Union[str, OptionContract]


def multiplier(inst: Instrument) -> int:
    return inst.multiplier if isinstance(inst, OptionContract) else 1


@dataclass
class Position:
    qty: float
    avg_price: float


@dataclass
class Fill:
    date: date
    instrument: Instrument
    kind: str          # stock | option | assignment | exercise | expiry
    qty: float
    price: float
    commission: float
    realized_pnl: float | None  # None for fills that only open/add
    tag: str = ""

    @property
    def symbol(self) -> str:
        return self.instrument.underlying if isinstance(self.instrument, OptionContract) else self.instrument

    def as_dict(self) -> dict:
        inst = self.instrument
        return {
            "date": self.date,
            "symbol": self.symbol,
            "instrument": str(inst),
            "kind": self.kind,
            "side": "BUY" if self.qty > 0 else "SELL",
            "qty": abs(self.qty),
            "price": round(self.price, 4),
            "multiplier": multiplier(inst),
            "value": round(self.qty * self.price * multiplier(inst), 2),
            "commission": round(self.commission, 2),
            "realized_pnl": None if self.realized_pnl is None else round(self.realized_pnl, 2),
            "tag": self.tag,
        }


class Portfolio:
    SHORT_STOCK_MARGIN = 1.5  # Reg-T style: proceeds + 50%

    def __init__(self, cash: float) -> None:
        self.cash = float(cash)
        self.positions: dict[Instrument, Position] = {}
        self.fills: list[Fill] = []

    # ------------------------------------------------------------------
    def qty(self, inst: Instrument) -> float:
        pos = self.positions.get(inst)
        return pos.qty if pos else 0.0

    def option_positions(self, underlying: str | None = None) -> dict[OptionContract, Position]:
        return {i: p for i, p in self.positions.items()
                if isinstance(i, OptionContract) and (underlying is None or i.underlying == underlying)}

    def stock_positions(self) -> dict[str, Position]:
        return {i: p for i, p in self.positions.items() if isinstance(i, str)}

    def apply(self, when: date, inst: Instrument, qty: float, price: float,
              commission: float = 0.0, kind: str = "", tag: str = "") -> Fill:
        m = multiplier(inst)
        self.cash -= qty * price * m + commission
        pos = self.positions.get(inst)
        realized = None
        if pos is None or abs(pos.qty) < 1e-12:
            self.positions[inst] = Position(qty, price)
        elif (pos.qty > 0) == (qty > 0):
            new = pos.qty + qty
            pos.avg_price = (pos.qty * pos.avg_price + qty * price) / new
            pos.qty = new
        else:
            closing = min(abs(pos.qty), abs(qty))
            sign = 1.0 if pos.qty > 0 else -1.0
            realized = closing * (price - pos.avg_price) * m * sign - commission
            new = pos.qty + qty
            if abs(new) < 1e-9:
                del self.positions[inst]
            elif (new > 0) != (pos.qty > 0):
                pos.qty, pos.avg_price = new, price
            else:
                pos.qty = new
        if not kind:
            kind = "option" if isinstance(inst, OptionContract) else "stock"
        fill = Fill(when, inst, kind, qty, price, commission, realized, tag)
        self.fills.append(fill)
        return fill

    # ------------------------------------------------------------------
    @classmethod
    def requirement(cls, qtys: Mapping[Instrument, float], spot: Mapping[str, float]) -> float:
        """Cash that must be held against open risk.

        Short stock: 150% of market value (cash already holds 100% proceeds).
        Options: the worst expiry payoff of each underlying's option legs over
        a wide price grid, after letting long shares cover short calls. This
        gives cash-secured puts their strike, defined-risk spreads their
        width and covered calls zero, without special-casing strategies.
        """
        req = 0.0
        shares: dict[str, float] = defaultdict(float)
        legs: dict[str, list[tuple[float, str, float]]] = defaultdict(list)
        for inst, q in qtys.items():
            if abs(q) < 1e-12:
                continue
            if isinstance(inst, OptionContract):
                legs[inst.underlying].append((inst.strike, inst.right, q * inst.multiplier))
            else:
                shares[inst] += q
                if q < 0:
                    req += cls.SHORT_STOCK_MARGIN * abs(q) * spot.get(inst, 0.0)
        for und, ls in legs.items():
            cover = max(0.0, shares.get(und, 0.0))
            adjusted = []
            for k, r, q in sorted(ls, key=lambda x: (x[1] != "C", x[0])):
                if r == "C" and q < 0 and cover > 0:
                    used = min(cover, -q)
                    cover -= used
                    q += used
                if abs(q) > 1e-12:
                    adjusted.append((k, r, q))
            if not adjusted:
                continue
            s = spot.get(und, 0.0)
            top = 3.0 * max(s, max(k for k, _, _ in adjusted))
            grid = np.concatenate([np.linspace(0.0, top, 601), [k for k, _, _ in adjusted]])
            payoff = np.zeros_like(grid)
            for k, r, q in adjusted:
                payoff += q * (np.maximum(grid - k, 0) if r == "C" else np.maximum(k - grid, 0))
            req += max(0.0, -float(payoff.min()))
        return req

    def qty_map(self) -> dict[Instrument, float]:
        return {i: p.qty for i, p in self.positions.items()}

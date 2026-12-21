"""Lot-level simulator for a sector-weighted direct index with tax-loss harvesting
and periodic rebalancing back to sector targets.

The question: how much harvestable loss does a sector-sleeve direct index throw off
in each year after funding, and how much of the gain realized by rebalancing trims
do those losses cover?

Rules (monthly check on the first trading day of each month):
  1. Optional contribution: new cash goes to the sleeves furthest below target.
  2. Harvest: sell any lot down >= threshold from its cost basis, unless that ticker
     was bought in the prior 30 calendar days (wash sale). A sold ticker cannot be
     bought for the next 31 calendar days. Proceeds stay in the same sleeve and are
     spread over sleeve peers that are not blocked.
  3. Rebalance (if enabled, on quarter starts): overweight sleeves are trimmed back
     to target, highest-basis lots first (HIFO). The realized gain or loss is logged
     as rebalance P&L. Proceeds buy the underweight sleeves.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import pandas as pd

WASH_DAYS = 30


@dataclass
class Lot:
    ticker: str
    shares: float
    basis: float  # per share
    date: pd.Timestamp


@dataclass
class Config:
    start: pd.Timestamp
    years: int = 5
    threshold: float = 0.05
    contrib_pct: float = 0.0  # monthly contribution as a share of initial value
    rebalance: bool = True
    wash_aware: bool = False  # new buys skip names that hold a losing lot
    initial: float = 1_000_000.0


@dataclass
class Portfolio:
    sleeves: dict[str, list[str]]
    targets: dict[str, float]
    lots: list[Lot] = field(default_factory=list)
    cash: dict[str, float] = field(default_factory=dict)
    last_buy: dict[str, pd.Timestamp] = field(default_factory=dict)
    blocked_until: dict[str, pd.Timestamp] = field(default_factory=dict)
    wash_aware: bool = False

    def sleeve_of(self) -> dict[str, str]:
        return {t: s for s, ts in self.sleeves.items() for t in ts}

    def value_by_sleeve(self, px: pd.Series) -> dict[str, float]:
        m = self.sleeve_of()
        v = {s: self.cash.get(s, 0.0) for s in self.sleeves}
        for lot in self.lots:
            v[m[lot.ticker]] += lot.shares * px[lot.ticker]
        return v

    def value(self, px: pd.Series) -> float:
        return sum(self.value_by_sleeve(px).values())

    def buyable(self, sleeve: str, date: pd.Timestamp) -> list[str]:
        return [t for t in self.sleeves[sleeve] if self.blocked_until.get(t, date) <= date]

    def buy(self, sleeve: str, amount: float, px: pd.Series, date: pd.Timestamp):
        names = self.buyable(sleeve, date)
        if self.wash_aware and self.lots:
            losing = {l.ticker for l in self.lots if px[l.ticker] < l.basis}
            pref = [t for t in names if t not in losing]
            names = pref or names
        if not names or amount <= 0:
            self.cash[sleeve] = self.cash.get(sleeve, 0.0) + max(amount, 0.0)
            return
        each = amount / len(names)
        for t in names:
            self.lots.append(Lot(t, each / px[t], px[t], date))
            self.last_buy[t] = date

    def sell_value(self, sleeve: str, amount: float, px: pd.Series) -> tuple[float, float, float]:
        """Sell `amount` of value from a sleeve pro rata by name, HIFO lots.
        Returns (proceeds, short-term P&L, long-term P&L)."""
        names = self.sleeves[sleeve]
        held = {t: 0.0 for t in names}
        for lot in self.lots:
            if lot.ticker in held:
                held[lot.ticker] += lot.shares * px[lot.ticker]
        total = sum(held.values())
        if total <= 0:
            return 0.0, 0.0, 0.0
        st = lt = proceeds = 0.0
        date = self._date
        for t, v in held.items():
            need = amount * v / total
            if need <= 0:
                continue
            tl = sorted([l for l in self.lots if l.ticker == t], key=lambda l: -l.basis)
            for lot in tl:
                if need <= 1e-9:
                    break
                lot_val = lot.shares * px[t]
                take = min(lot_val, need)
                sh = take / px[t]
                pnl = sh * (px[t] - lot.basis)
                if (date - lot.date).days > 365:
                    lt += pnl
                else:
                    st += pnl
                lot.shares -= sh
                need -= take
                proceeds += take
        self.lots = [l for l in self.lots if l.shares > 1e-12]
        return proceeds, st, lt


def check_dates(index: pd.DatetimeIndex, start: pd.Timestamp, years: int) -> list[pd.Timestamp]:
    end = start + pd.DateOffset(years=years)
    idx = index[(index >= start) & (index < end)]
    s = pd.Series(idx, index=idx)
    firsts = list(s.groupby([idx.year, idx.month]).first())
    return firsts[: 12 * years]


def simulate(prices: pd.DataFrame, universe: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    dates = check_dates(prices.index, cfg.start, cfg.years)
    d0 = dates[0]
    p0 = prices.loc[d0]
    elig = universe[universe["ticker"].isin(p0.dropna().index)]
    sleeves = {s: sorted(g["ticker"]) for s, g in elig.groupby("sleeve")}
    targets = {s: 1 / len(sleeves) for s in sleeves}
    pf = Portfolio(sleeves, targets, wash_aware=cfg.wash_aware)
    pf._date = d0
    for s in sleeves:
        pf.buy(s, cfg.initial * targets[s], p0, d0)

    rows = []
    year_start_value = cfg.initial
    for i, d in enumerate(dates):
        pf._date = d
        px = prices.loc[d]
        rec = {"date": d, "year": i // 12 + 1, "harvest_loss": 0.0,
               "harvest_count": 0, "reb_st": 0.0, "reb_lt": 0.0, "contrib": 0.0, "turnover": 0.0}
        if i == 0:
            rec["value"] = pf.value(px)
            rows.append(rec)
            continue

        # 1. contribution
        if cfg.contrib_pct > 0:
            c = cfg.contrib_pct * cfg.initial
            vs = pf.value_by_sleeve(px)
            tot = sum(vs.values()) + c
            short = {s: max(0.0, targets[s] * tot - vs[s]) for s in sleeves}
            k = sum(short.values()) or 1.0
            for s in sleeves:
                w = short[s] / k if sum(short.values()) > 0 else targets[s]
                pf.buy(s, c * w, px, d)
            rec["contrib"] = c

        # 2. harvest
        m = pf.sleeve_of()
        proceeds_by_sleeve: dict[str, float] = {}
        harvested: set[str] = set()
        by_ticker: dict[str, list[Lot]] = {}
        for lot in pf.lots:
            by_ticker.setdefault(lot.ticker, []).append(lot)
        for t, tl in by_ticker.items():
            losers = [l for l in tl if px[t] <= l.basis * (1 - cfg.threshold)]
            if not losers:
                continue
            keep = [l for l in tl if l not in losers]
            # wash sale: a share of t bought in the prior 30 days that we keep
            if any((d - l.date).days <= WASH_DAYS for l in keep):
                continue
            for lot in losers:
                rec["harvest_loss"] += lot.shares * (lot.basis - px[t])
                rec["harvest_count"] += 1
                proceeds_by_sleeve[m[t]] = proceeds_by_sleeve.get(m[t], 0.0) + lot.shares * px[t]
                lot.shares = 0.0
            harvested.add(t)
        pf.lots = [l for l in pf.lots if l.shares > 1e-12]
        for t in harvested:
            pf.blocked_until[t] = d + timedelta(days=WASH_DAYS + 1)
        for s, amt in proceeds_by_sleeve.items():
            rec["turnover"] += amt
            pf.buy(s, amt, px, d)

        # park any idle sleeve cash once names unblock
        for s in sleeves:
            c = pf.cash.get(s, 0.0)
            if c > 0 and pf.buyable(s, d):
                pf.cash[s] = 0.0
                pf.buy(s, c, px, d)

        # 3. quarterly rebalance
        if cfg.rebalance and d.month in (1, 4, 7, 10):
            vs = pf.value_by_sleeve(px)
            tot = sum(vs.values())
            freed = 0.0
            for s in sleeves:
                over = vs[s] - targets[s] * tot
                if over > 0.001 * tot:
                    p, st, lt = pf.sell_value(s, over, px)
                    rec["reb_st"] += st
                    rec["reb_lt"] += lt
                    freed += p
            rec["turnover"] += freed
            if freed > 0:
                vs = pf.value_by_sleeve(px)
                under = {s: max(0.0, targets[s] * tot - vs[s]) for s in sleeves}
                k = sum(under.values())
                for s in sleeves:
                    if k > 0:
                        pf.buy(s, freed * under[s] / k, px, d)
        rec["value"] = pf.value(px)
        rows.append(rec)
    out = pd.DataFrame(rows)
    out["vintage"] = d0.year
    return out


def yearly(df: pd.DataFrame) -> pd.DataFrame:
    """Per vintage-year totals, scaled by the value at the start of that year."""
    first = df.groupby("year")["value"].first()
    g = df.groupby("year").agg(harvest_loss=("harvest_loss", "sum"), harvest_count=("harvest_count", "sum"),
                               reb_st=("reb_st", "sum"), reb_lt=("reb_lt", "sum"), contrib=("contrib", "sum"))
    g["start_value"] = first
    g["harvest_pct"] = 100 * g["harvest_loss"] / g["start_value"]
    g["reb_gain"] = g["reb_st"] + g["reb_lt"]
    g["reb_gain_pct"] = 100 * g["reb_gain"] / g["start_value"]
    g["vintage"] = df["vintage"].iloc[0]
    return g.reset_index()

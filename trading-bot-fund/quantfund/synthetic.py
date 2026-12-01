"""Synthetic market for tests and the offline demo. Not evidence about real markets."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .data import PriceData

# asset -> (equity beta, bond beta, gold beta, commodity beta, dollar beta, idio vol, inception)
_ASSETS = {
    "SPY": (1.00, 0.0, 0.0, 0.0, 0.0, 0.02, None),
    "QQQ": (1.20, 0.0, 0.0, 0.0, 0.0, 0.08, None),
    "IWM": (1.15, 0.0, 0.0, 0.0, 0.0, 0.08, None),
    "DIA": (0.95, 0.0, 0.0, 0.0, 0.0, 0.04, None),
    "MDY": (1.10, 0.0, 0.0, 0.0, 0.0, 0.06, None),
    "EFA": (0.90, 0.0, 0.0, 0.0, -0.3, 0.08, None),
    "EEM": (1.20, 0.0, 0.0, 0.2, -0.4, 0.14, None),
    "VNQ": (1.00, 0.3, 0.0, 0.0, 0.0, 0.12, None),
    "XLK": (1.25, 0.0, 0.0, 0.0, 0.0, 0.10, None),
    "XLF": (1.20, 0.0, 0.0, 0.0, 0.0, 0.12, None),
    "XLE": (0.90, 0.0, 0.0, 0.8, 0.0, 0.14, None),
    "XLV": (0.75, 0.0, 0.0, 0.0, 0.0, 0.08, None),
    "XLI": (1.05, 0.0, 0.0, 0.0, 0.0, 0.07, None),
    "XLY": (1.10, 0.0, 0.0, 0.0, 0.0, 0.08, None),
    "TLT": (0.0, 2.2, 0.0, 0.0, 0.0, 0.03, None),
    "IEF": (0.0, 1.0, 0.0, 0.0, 0.0, 0.01, None),
    "TIP": (0.0, 0.8, 0.0, 0.2, 0.0, 0.02, None),
    "LQD": (0.25, 1.1, 0.0, 0.0, 0.0, 0.02, None),
    "GLD": (0.0, 0.2, 1.0, 0.0, -0.2, 0.03, None),
    "DBC": (0.3, 0.0, 0.0, 1.0, -0.2, 0.05, "2006-02-03"),
    "UUP": (-0.1, 0.0, 0.0, 0.0, 1.0, 0.02, "2007-03-01"),
}

# factor annual drift and vol in (calm, stressed) regimes
_FACTORS = {
    "eq": ((0.10, 0.13), (-0.25, 0.35)),
    "bond": ((0.02, 0.065), (0.06, 0.09)),
    "gold": ((0.05, 0.15), (0.15, 0.22)),
    "cmdty": ((0.03, 0.18), (-0.15, 0.30)),
    "usd": ((0.0, 0.07), (0.08, 0.10)),
}


def make_market(start: str = "2003-01-02", end: str = "2026-09-30", seed: int = 7, tbill: float = 0.02) -> PriceData:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, end)
    n = len(idx)
    # persistent regimes: stressed spells average ~6 months, calm spells ~4 years
    state = np.zeros(n, dtype=int)
    for t in range(1, n):
        p_switch = 1 / 126 if state[t - 1] == 1 else 1 / 1000
        state[t] = 1 - state[t - 1] if rng.random() < p_switch else state[t - 1]
    f = {}
    for name, (calm, stress) in _FACTORS.items():
        mu = np.where(state == 1, stress[0], calm[0]) / 252
        sd = np.where(state == 1, stress[1], calm[1]) / np.sqrt(252)
        f[name] = mu + sd * rng.standard_normal(n)
    # equity factor: mild short-term mean reversion (gives dip buying something to find)
    eq = f["eq"].copy()
    for t in range(1, n):
        eq[t] += -0.08 * eq[t - 1]
    f["eq"] = eq
    close, opn, high, low = {}, {}, {}, {}
    for sym, (be, bb, bg, bc, bu, idio, inception) in _ASSETS.items():
        r = be * f["eq"] + bb * f["bond"] + bg * f["gold"] + bc * f["cmdty"] + bu * f["usd"]
        r = r + idio / np.sqrt(252) * rng.standard_normal(n)
        px = 100 * np.exp(np.cumsum(np.log1p(r)))
        gap_share = rng.uniform(0.2, 0.5, n)
        o = np.r_[px[0], px[:-1]] * (1 + gap_share * r)
        span = np.abs(rng.standard_normal(n)) * np.abs(r).mean()
        h = np.maximum(o, px) * (1 + span)
        lo = np.minimum(o, px) * (1 - span)
        if inception:
            alive = idx >= pd.Timestamp(inception)
            px, o, h, lo = (np.where(alive, a, np.nan) for a in (px, o, h, lo))
        close[sym], opn[sym], high[sym], low[sym] = px, o, h, lo
    frames = [pd.DataFrame(d, index=idx) for d in (close, opn, high, low)]
    tb = pd.Series(tbill, index=idx)
    return PriceData(frames[0], frames[1], frames[2], frames[3], tb, None, ["synthetic market (not real data)"])


def make_stock_panel(data: PriceData, n_stocks: int = 60, seed: int = 11) -> pd.DataFrame:
    """Synthetic stocks with persistent drifts (so 12-1 momentum has something to find)."""
    rng = np.random.default_rng(seed)
    idx = data.index[data.index >= pd.Timestamp("2015-06-01")]
    spy = (data.close["SPY"] / data.close["SPY"].shift(1) - 1).reindex(idx).fillna(0).to_numpy()
    rows = []
    for k in range(n_stocks):
        beta = rng.uniform(0.6, 1.6)
        drift = np.repeat(rng.normal(0.0, 0.25, len(idx) // 250 + 1), 250)[: len(idx)] / 252
        r = beta * spy + drift + rng.normal(0, 0.25 / np.sqrt(252), len(idx))
        px = 30 * np.exp(np.cumsum(np.log1p(r)))
        vol = rng.uniform(1e6, 2e7) * np.exp(rng.normal(0, 0.3, len(idx)))
        rows.append(pd.DataFrame({"date": idx, "symbol": f"S{k:03d}", "open": px, "close": px, "dollar_volume": px * vol}))
    return pd.concat(rows, ignore_index=True)

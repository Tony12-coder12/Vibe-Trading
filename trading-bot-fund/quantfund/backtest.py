"""Daily simulator (pre-registration section 6): next-open fills, no-trade band, costs, cash and margin interest."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import FundConfig
from .data import PriceData


@dataclass
class RunResult:
    nav: pd.Series  # starts at 1.0 on the close before the first trading day
    returns: pd.Series
    gross: pd.Series  # longs + shorts at the close, as a fraction of capital
    net: pd.Series
    turnover: pd.Series  # value traded / capital, per day
    costs: pd.Series  # trading costs / capital, per day
    financing: pd.Series  # cash interest minus margin interest and borrow fees / capital, per day
    holdings: pd.DataFrame | None
    fill: str
    notes: list[str] = field(default_factory=list)


def _financing_rate(h: np.ndarray, tbill: float, cfg: FundConfig) -> float:
    """Annual financing on the current holdings, as a fraction of capital."""
    longs = h[h > 0].sum()
    shorts = -h[h < 0].sum()
    cash = 1.0 - longs  # short proceeds earn nothing
    if cash >= 0:
        rate = cash * max(tbill - cfg.cash_spread, 0.0)
    else:
        rate = cash * (tbill + cfg.margin_spread)
    return rate - shorts * cfg.short_fee


def simulate(
    targets: pd.DataFrame,
    data: PriceData,
    cfg: FundConfig,
    cost_bps: float | None = None,
    band: float | None = None,
    keep_holdings: bool | None = None,
    band_rel: float | None = None,
) -> RunResult:
    """Trade toward targets[t-1] (decided after the close of t-1) on day t.

    fill='open': holdings ride the overnight gap, then trade at day t's open and ride to the close.
    fill='close': holdings ride day t's close-to-close move, then trade at day t's close.
    A ticker with no open that day trades at its close instead. A position whose ticker has no price
    and whose target is 0 is closed at its last price (delisted).
    """
    cost = (cfg.cost_bps if cost_bps is None else cost_bps) / 1e4
    band = cfg.band if band is None else band
    band_rel = cfg.band_rel if band_rel is None else band_rel
    cols = list(targets.columns)
    idx = targets.index
    # per-asset costs (Round 4: crypto pays more); None keeps Round 3's single rate
    overrides = dict(getattr(cfg, "cost_bps_by_asset", ()) or ()) if cost_bps is None else {}
    cost_vec = np.array([overrides.get(c, cfg.cost_bps) / 1e4 for c in cols]) if overrides else None
    C = data.close[cols].reindex(idx).to_numpy()
    fill = cfg.fill
    notes: list[str] = []
    if fill == "open" and not data.has_opens(cols):
        notes.append("some opens missing: those tickers fill at the next close")
    O = data.open.reindex(index=idx, columns=cols).to_numpy() if fill == "open" else np.full_like(C, np.nan)
    T = np.nan_to_num(targets.to_numpy())
    tb = data.tbill.reindex(idx).ffill().fillna(0.0).to_numpy()
    start = int(np.searchsorted(idx.values, np.datetime64(pd.Timestamp(cfg.eval_start))))
    start = max(start, 1)
    n_days, n = C.shape
    keep = (n <= 120) if keep_holdings is None else keep_holdings

    nav = np.full(n_days, np.nan)
    gross = np.zeros(n_days)
    net = np.zeros(n_days)
    turn = np.zeros(n_days)
    costs = np.zeros(n_days)
    finance = np.zeros(n_days)
    H = np.zeros((n_days, n)) if keep else None
    nav[start - 1] = 1.0
    h = np.zeros(n)
    value = 1.0

    def trade(h: np.ndarray, tgt: np.ndarray, priced: np.ndarray) -> tuple[np.ndarray, float, float]:
        diff = tgt - h
        tol = np.maximum(band, band_rel * np.abs(tgt))
        do = ((np.abs(diff) > tol) | ((tgt == 0.0) & (h != 0.0))) & priced
        new = np.where(do, tgt, h)
        gone = (~priced) & (h != 0.0) & (tgt == 0.0)
        new[gone] = 0.0
        traded = float(np.abs(new - h)[do].sum())
        if cost_vec is None:
            return new, traded, traded * cost
        return new, traded, float(np.where(do, np.abs(new - h), 0.0) @ cost_vec)

    with np.errstate(invalid="ignore", divide="ignore"):
        for t in range(start, n_days):
            tgt = T[t - 1]
            cc = np.nan_to_num(C[t] / C[t - 1] - 1.0)
            # capital arrives at the first trading day's open, so no interest accrues before it
            fin = _financing_rate(h, tb[t - 1], cfg) / 252.0 if t > start else 0.0
            if fill == "open":
                has_open = ~np.isnan(O[t]) & ~np.isnan(C[t - 1])
                gap = np.where(has_open, O[t] / C[t - 1] - 1.0, cc)
                intra = np.where(has_open, C[t] / O[t] - 1.0, 0.0)
                gap, intra = np.nan_to_num(gap), np.nan_to_num(intra)
                r_gap = float(h @ gap)
                v_open = value * (1.0 + r_gap)
                h = h * (1.0 + gap) / (1.0 + r_gap) if 1.0 + r_gap > 0 else h * 0.0
                priced = ~np.isnan(O[t]) | ~np.isnan(C[t])
                h, traded, c_t = trade(h, tgt, priced)
                r_in = float(h @ intra)
                value_new = v_open * (1.0 - c_t) * (1.0 + r_in) + value * fin
                h = h * (1.0 + intra) / (1.0 + r_in) if 1.0 + r_in > 0 else h * 0.0
            else:
                r_p = float(h @ cc)
                v_close = value * (1.0 + r_p) + value * fin
                h = h * (1.0 + cc) / (1.0 + r_p) if 1.0 + r_p > 0 else h * 0.0
                priced = ~np.isnan(C[t])
                h, traded, c_t = trade(h, tgt, priced)
                value_new = v_close * (1.0 - c_t)
            finance[t] = fin
            costs[t] = c_t
            turn[t] = traded
            value = max(value_new, 0.0)
            nav[t] = value
            gross[t] = np.abs(h).sum()
            net[t] = h.sum()
            if keep:
                H[t] = h

    sl = slice(start - 1, n_days)
    nav_s = pd.Series(nav[sl], index=idx[sl], name="nav")
    return RunResult(
        nav=nav_s,
        returns=nav_s.pct_change().iloc[1:],
        gross=pd.Series(gross[sl], index=idx[sl]),
        net=pd.Series(net[sl], index=idx[sl]),
        turnover=pd.Series(turn[sl], index=idx[sl]),
        costs=pd.Series(costs[sl], index=idx[sl]),
        financing=pd.Series(finance[sl], index=idx[sl]),
        holdings=pd.DataFrame(H[sl], index=idx[sl], columns=cols) if keep else None,
        fill=fill,
        notes=notes,
    )


def constant_targets(weights: dict[str, float], index: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame({k: float(v) for k, v in weights.items()}, index=index)

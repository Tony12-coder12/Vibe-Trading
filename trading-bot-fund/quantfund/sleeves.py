"""The fund's sleeves (pre-registration section 4).

Each sleeve returns raw target weights, one row per trading day. The row for day t is decided after
the close of day t and uses only prices up to that close. The portfolio layer sizes the sleeves;
the raw weights only fix each sleeve's mix.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .calendar import next_trading_day
from .config import FundConfig
from .data import PriceData

ANNUAL = np.sqrt(252.0)


def simple_returns(close: pd.DataFrame) -> pd.DataFrame:
    return close / close.shift(1) - 1.0


def month_end_flags(index: pd.DatetimeIndex) -> np.ndarray:
    """True on the last trading day of each month (the final row counts if the next NYSE session is in a new month)."""
    s = index.to_series()
    flags = (s.shift(-1).dt.month != s.dt.month).to_numpy(copy=True)
    last = index[-1]
    flags[-1] = next_trading_day(last).month != last.month  # NYSE holidays known (quantfund.calendar)
    return flags


def tradable(close: pd.DataFrame, min_history: int) -> pd.DataFrame:
    """A ticker can be traded once it has min_history closes and has a close today."""
    have = close.notna()
    return have.cumsum().ge(min_history) & have


def hold_until_next_month_end(w: pd.DataFrame, flags: np.ndarray) -> pd.DataFrame:
    w = w.copy()
    w.loc[~flags, :] = np.nan
    return w.ffill().fillna(0.0)


def _present(tickers, data: PriceData) -> list[str]:
    return [t for t in tickers if t in data.close.columns and data.close[t].notna().any()]


# ---------------------------------------------------------------- S1


def core(data: PriceData, cfg: FundConfig) -> pd.DataFrame:
    """S1: SPY at 1 / (21-day realized vol), updated daily (Moreira and Muir 2017)."""
    c = data.close[_present(config.CORE_TICKERS, data)]
    vol = simple_returns(c).rolling(cfg.core_vol_days).std() * ANNUAL
    w = 1.0 / vol.clip(lower=cfg.core_vol_floor)
    return w.where(tradable(c, cfg.min_history)).fillna(0.0)


# ---------------------------------------------------------------- S2


def trend(data: PriceData, cfg: FundConfig, flags: np.ndarray) -> pd.DataFrame:
    """S2: average sign of 1-, 3- and 12-month returns, inverse-vol sized, monthly (Hurst, Ooi, Pedersen 2017)."""
    c = data.close[_present(config.TREND_TICKERS, data)]
    sig = sum(np.sign(c / c.shift(n) - 1.0) for n in cfg.trend_lookbacks) / len(cfg.trend_lookbacks)
    if not cfg.trend_long_short:
        sig = sig.clip(lower=0.0)
    vol = (simple_returns(c).rolling(cfg.trend_vol_days).std() * ANNUAL).clip(lower=cfg.trend_vol_floor)
    ok = tradable(c, cfg.min_history) & sig.notna() & vol.notna()
    n = ok.sum(axis=1).replace(0, np.nan)
    w = (sig / vol).where(ok, 0.0).div(n, axis=0).fillna(0.0)
    return hold_until_next_month_end(w, flags)


# ---------------------------------------------------------------- S3


def rotation(data: PriceData, cfg: FundConfig, flags: np.ndarray) -> pd.DataFrame:
    """S3: the bot's rotation. Top 3 of 8 by average 3/6/12-month return; below the 200-day average = cash."""
    c = data.close[_present(config.ROTATION_TICKERS, data)]
    score = sum(c / c.shift(n) - 1.0 for n in cfg.rotation_lookbacks) / len(cfg.rotation_lookbacks)
    sma = c.rolling(cfg.rotation_sma).mean()
    ok = tradable(c, cfg.min_history) & score.notna() & sma.notna()
    rank = score.where(ok).rank(axis=1, ascending=False, method="first")
    w = ((rank <= cfg.rotation_top) & (c > sma)).astype(float) / cfg.rotation_top
    return hold_until_next_month_end(w, flags)


# ---------------------------------------------------------------- S4


def rsi(close: pd.DataFrame, n: int) -> pd.DataFrame:
    """Wilder's RSI."""
    d = close.diff()
    up = d.clip(lower=0.0).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    dn = (-d).clip(lower=0.0).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    out = 100.0 - 100.0 / (1.0 + up / dn)
    return out.where(dn > 0, 100.0).where(up.notna())


def atr(close: pd.DataFrame, high: pd.DataFrame, low: pd.DataFrame, n: int) -> pd.DataFrame:
    """Wilder's average true range; falls back to |close change| where highs/lows are missing."""
    pc = close.shift(1)
    h = high.reindex(index=close.index, columns=close.columns)
    lo = low.reindex(index=close.index, columns=close.columns)
    tr = np.fmax(np.fmax(h - lo, (h - pc).abs()), (lo - pc).abs())
    tr = tr.fillna((close - pc).abs())
    return tr.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def dip(data: PriceData, cfg: FundConfig) -> pd.DataFrame:
    """S4: RSI-2 dip buying above the 200-day average (Connors and Alvarez 2009)."""
    tick = _present(config.DIP_TICKERS, data)
    c = data.close[tick]
    C = c.to_numpy()
    sma_trend = c.rolling(cfg.dip_trend_sma).mean().to_numpy()
    sma_exit = c.rolling(cfg.dip_exit_sma).mean().to_numpy()
    R = rsi(c, cfg.dip_rsi_days).to_numpy()
    A = atr(c, data.high, data.low, cfg.dip_atr_days).to_numpy()
    ok = tradable(c, cfg.min_history).to_numpy()
    W = np.zeros_like(C)
    held: dict[int, tuple[int, float]] = {}  # column -> (signal row, stop price)
    with np.errstate(invalid="ignore"):
        for t in range(len(C)):
            exited = set()
            for j, (t0, stop) in list(held.items()):
                px = C[t, j]
                if np.isnan(px):
                    continue
                if px > sma_exit[t, j] or t - t0 >= cfg.dip_max_days or px < stop:
                    del held[j]
                    exited.add(j)
            free = cfg.dip_slots - len(held)
            if free > 0:
                cand = [
                    j for j in range(C.shape[1])
                    if j not in held and j not in exited and ok[t, j]
                    and C[t, j] > sma_trend[t, j] and R[t, j] < cfg.dip_rsi_entry
                ]
                cand.sort(key=lambda j: R[t, j])
                for j in cand[:free]:
                    held[j] = (t, C[t, j] - cfg.dip_atr_mult * A[t, j])
            for j in held:
                W[t, j] = 1.0 / cfg.dip_slots
    return pd.DataFrame(W, index=c.index, columns=tick)


# ---------------------------------------------------------------- S5


def momentum(data: PriceData, cfg: FundConfig, flags: np.ndarray) -> pd.DataFrame:
    """S5: top 20 of the 500 most-traded stocks by 12-1 month return, monthly (Jegadeesh and Titman 1993)."""
    if data.dollar_volume is None:
        raise ValueError("sleeve 'momentum' needs the stock panel (--stock-panel)")
    stocks = list(data.dollar_volume.columns)
    c = data.close[stocks]
    rows = np.flatnonzero(flags)
    dv = data.dollar_volume[stocks].rolling(cfg.mom_dollar_vol_days, min_periods=cfg.mom_dollar_vol_days // 2).mean()
    ok = (tradable(c, cfg.min_history) & (c > cfg.mom_min_price) & dv.notna()).iloc[rows]
    univ = dv.iloc[rows].where(ok).rank(axis=1, ascending=False) <= cfg.mom_universe
    score = (c.shift(cfg.mom_skip) / c.shift(cfg.mom_lookback) - 1.0).iloc[rows].where(univ)
    top = score.rank(axis=1, ascending=False, method="first") <= cfg.mom_hold
    w_me = top.astype(float) / cfg.mom_hold
    w = w_me.reindex(c.index)
    return w.ffill().fillna(0.0)


def build_sleeves(data: PriceData, cfg: FundConfig) -> dict[str, pd.DataFrame]:
    flags = month_end_flags(data.index)
    makers = {
        "core": lambda: core(data, cfg),
        "trend": lambda: trend(data, cfg, flags),
        "rotation": lambda: rotation(data, cfg, flags),
        "dip": lambda: dip(data, cfg),
        "momentum": lambda: momentum(data, cfg, flags),
    }
    return {name: makers[name]() for name in cfg.sleeves}

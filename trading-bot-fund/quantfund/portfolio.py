"""The portfolio layer (pre-registration section 5): equal risk per sleeve, a volatility target, risk limits."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import FundConfig
from .sleeves import ANNUAL, month_end_flags, simple_returns


def sleeve_returns(w: pd.DataFrame, close: pd.DataFrame) -> pd.Series:
    """Close-to-close return of a sleeve's raw weights, held from one close to the next, before costs."""
    r = simple_returns(close[w.columns]).fillna(0.0)
    return (w.shift(1).fillna(0.0) * r).sum(axis=1)


def sleeve_scales(sleeves: dict[str, pd.DataFrame], close: pd.DataFrame, cfg: FundConfig) -> pd.DataFrame:
    """Scale = 1 / (vol of the sleeve's returns on days it held positions), set at month ends.

    Using only active days keeps part-time sleeves (dip buying) from looking riskless after a quiet stretch.
    """
    flags = month_end_flags(close.index)
    out = {}
    for name, w in sleeves.items():
        r = sleeve_returns(w, close)
        active = w.shift(1).abs().sum(axis=1) > 0
        vol = r[active].rolling(cfg.sleeve_vol_window, min_periods=cfg.sleeve_min_active).std() * ANNUAL
        vol = vol.reindex(close.index).ffill()
        scale = 1.0 / vol.clip(lower=cfg.sleeve_vol_floor)
        scale[~flags] = np.nan
        out[name] = scale.ffill().fillna(0.0)
    return pd.DataFrame(out, index=close.index)


def combine(sleeves: dict[str, pd.DataFrame], scales: pd.DataFrame) -> pd.DataFrame:
    cols = sorted(set().union(*(w.columns for w in sleeves.values())))
    book = pd.DataFrame(0.0, index=scales.index, columns=cols)
    for name, w in sleeves.items():
        book = book.add(w.reindex(columns=cols, fill_value=0.0).mul(scales[name], axis=0), fill_value=0.0)
    return book


def vol_target(book: pd.DataFrame, close: pd.DataFrame, cfg: FundConfig) -> tuple[pd.DataFrame, pd.Series]:
    """Scale each day's book to the target vol from a 63-day covariance, then apply the risk limits.

    Returns the final target weights and the expected (pre-limit) vol of the unscaled book.
    """
    R = simple_returns(close[book.columns]).to_numpy()
    B = book.to_numpy()
    # per-asset caps (Round 4: 15% per coin); None keeps Round 3's single cap
    caps = dict(getattr(cfg, "asset_caps", ()) or ())
    cap_vec = np.array([caps.get(c, cfg.asset_cap) for c in book.columns]) if caps else None
    out = np.zeros_like(B)
    exante = np.full(len(B), np.nan)
    n = cfg.cov_window
    for t in range(n, len(B)):
        nz = np.flatnonzero(B[t] != 0.0)
        if nz.size == 0:
            continue
        win = np.nan_to_num(R[t - n + 1 : t + 1][:, nz])
        cov = np.atleast_2d(np.cov(win, rowvar=False))
        b = B[t, nz]
        var = float(b @ cov @ b) * 252.0
        if not np.isfinite(var) or var <= 0.0:
            continue
        exante[t] = np.sqrt(var)
        w = B[t] * (cfg.vol_target / exante[t])
        if cap_vec is None:
            biggest = np.abs(w).max()
            if biggest > cfg.asset_cap:
                w *= cfg.asset_cap / biggest
        else:
            worst = (np.abs(w) / cap_vec).max()
            if worst > 1.0:
                w /= worst
        gross = np.abs(w).sum()
        if gross > cfg.gross_cap:
            w *= cfg.gross_cap / gross
        out[t] = w
    return pd.DataFrame(out, index=book.index, columns=book.columns), pd.Series(exante, index=book.index)


def build_targets(sleeves: dict[str, pd.DataFrame], close: pd.DataFrame, cfg: FundConfig):
    scales = sleeve_scales(sleeves, close, cfg)
    book = combine(sleeves, scales)
    targets, exante = vol_target(book, close, cfg)
    return targets, scales, exante

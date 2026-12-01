"""Today's target book: what the fund wants to hold at the next open, as weights, dollars and shares.

This only prints and saves orders. It never sends them; wiring it to the bot's Alpaca code is a
separate step, and paper trading comes first.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .config import FundConfig
from .data import PriceData
from .portfolio import build_targets
from .sleeves import build_sleeves


def todays_book(data: PriceData, cfg: FundConfig, equity: float, positions_csv: str | Path | None = None) -> tuple[pd.DataFrame, dict]:
    sleeves = build_sleeves(data, cfg)
    targets, scales, exante = build_targets(sleeves, data.close, cfg)
    asof = targets.index[-1]
    w = targets.iloc[-1]
    px = data.close.iloc[-1]
    current = pd.Series(dtype=float)
    if positions_csv:
        pos = pd.read_csv(positions_csv)
        cols = {c.lower(): c for c in pos.columns}
        current = pos.set_index(cols.get("symbol", cols.get("ticker")))[cols.get("qty", cols.get("quantity"))].astype(float)
    names = sorted(set(w[w != 0].index) | set(current.index))
    book = pd.DataFrame(index=pd.Index(names, name="symbol"))
    book["target_weight"] = w.reindex(names).fillna(0.0)
    book["last_close"] = px.reindex(names)
    book["target_value"] = book["target_weight"] * equity
    book["target_shares"] = np.trunc(book["target_value"] / book["last_close"])
    book["current_shares"] = current.reindex(names).fillna(0.0)
    cur_w = book["current_shares"] * book["last_close"] / equity
    move = (book["target_weight"] - cur_w).abs()
    trade = (move > cfg.band) | ((book["target_weight"] == 0) & (book["current_shares"] != 0))
    book["order_shares"] = np.where(trade, book["target_shares"] - book["current_shares"], 0.0)
    info = {
        "as_of_close": asof.date().isoformat(),
        "fill": f"next {cfg.fill}",
        "gross": float(book["target_weight"].abs().sum()),
        "net": float(book["target_weight"].sum()),
        "expected_vol_before_scaling": float(exante.iloc[-1]) if np.isfinite(exante.iloc[-1]) else None,
        "sleeve_scales": {k: round(float(v), 3) for k, v in scales.iloc[-1].items()},
    }
    return book.round(4), info

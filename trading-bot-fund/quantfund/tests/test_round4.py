"""Tests for Round 4 (crypto timing, crypto sleeve, per-asset costs and caps, end to end)."""
from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from quantfund.backtest import constant_targets, simulate
from quantfund.data import PriceData
from quantfund.portfolio import vol_target
from quantfund.round4 import (CRYPTO, PRIMARY4, add_crypto, align_crypto, crypto_raw_weights, crypto_sleeve,
                              run_exam4, todays_book4, week_end_flags)
from quantfund.synthetic import make_market


def make_crypto(start="2014-09-17", end="2026-11-30", seed=5) -> pd.DataFrame:
    """Synthetic coins on a 7-day calendar with persistent drift regimes (not real data)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, end, freq="D")
    out = {}
    for k, sym in enumerate(CRYPTO):
        drift = np.repeat(rng.normal(0.0, 1.0, len(idx) // 60 + 1), 60)[: len(idx)] / 365
        r = drift + rng.normal(0, 0.70 / np.sqrt(365), len(idx))
        px = 300 * np.exp(np.cumsum(r))
        s = pd.Series(px, idx)
        if k == 1:
            s[s.index < pd.Timestamp("2017-11-09")] = np.nan
        out[sym] = s
    return pd.DataFrame(out)


def test_align_uses_previous_utc_day():
    native = pd.DataFrame({"BTC-USD": np.arange(1.0, 21.0)}, index=pd.date_range("2024-01-01", periods=20, freq="D"))
    cal = pd.bdate_range("2024-01-02", "2024-01-19")
    a = align_crypto(native, cal)["BTC-USD"]
    assert a.loc["2024-01-08"] == 7.0  # Monday sees Sunday's close (Jan 7), not Monday's
    assert a.loc["2024-01-09"] == 8.0
    assert a.loc["2024-01-02"] == 1.0


def test_week_end_flags_handle_holidays():
    cal = pd.bdate_range("2021-03-29", "2021-04-16").drop(pd.Timestamp("2021-04-02"))  # Good Friday closed
    f = pd.Series(week_end_flags(cal), index=cal)
    assert list(f[f].index.strftime("%Y-%m-%d")) == ["2021-04-01", "2021-04-09", "2021-04-16"]


def test_crypto_sleeve_no_lookahead():
    native = make_crypto(end="2021-12-31")
    cal = pd.bdate_range("2015-01-02", "2021-12-31")
    full = crypto_sleeve(native, cal, PRIMARY4)
    cut = pd.Timestamp("2019-06-12")
    shocked = native.copy()
    later = shocked.index >= cut  # rewrite everything from the cut's own UTC day on
    shocked.loc[later] = shocked.loc[later].to_numpy() * np.exp(np.random.default_rng(1).normal(0, 0.2, (later.sum(), 2)))
    other = crypto_sleeve(shocked, cal, PRIMARY4)
    pd.testing.assert_frame_equal(full.loc[:cut], other.loc[:cut])  # stock day D only knows UTC days up to D-1
    assert not full.loc[cut:].iloc[10:].equals(other.loc[cut:].iloc[10:])


def test_crypto_long_flat_and_split():
    idx = pd.date_range("2018-01-01", periods=500, freq="D")
    rng = np.random.default_rng(2)
    up = 100 * np.exp(np.cumsum(0.004 + rng.normal(0, 0.02, 500)))
    down = 100 * np.exp(np.cumsum(-0.004 + rng.normal(0, 0.02, 500)))
    w = crypto_raw_weights(pd.DataFrame({"BTC-USD": up, "ETH-USD": down}, index=idx), PRIMARY4).iloc[-1]
    assert w["BTC-USD"] > 0 and w["ETH-USD"] == 0.0
    u = pd.Series(up)
    sig = max(np.mean([np.sign(u.iloc[-1] / u.iloc[-1 - n] - 1) for n in (7, 28, 91)]), 0.0)
    vol = max(u.pct_change().iloc[-30:].std() * np.sqrt(365), 0.20)
    assert sig > 0
    assert w["BTC-USD"] == pytest.approx(sig / vol / 2, rel=1e-9)  # both coins eligible: split by 2


def test_crypto_fill_timing_and_costs():
    native = pd.DataFrame({"BTC-USD": [100.0, 100.0, 110.0, 121.0, 121.0, 121.0, 121.0]},
                          index=pd.date_range("2024-01-01", periods=7, freq="D"))  # Mon Jan 1 .. Sun Jan 7
    cal = pd.bdate_range("2024-01-02", "2024-01-05")  # Tue..Fri
    base = PriceData(pd.DataFrame({"SPY": 100.0}, index=cal), pd.DataFrame({"SPY": 100.0}, index=cal),
                     pd.DataFrame({"SPY": 100.0}, index=cal), pd.DataFrame({"SPY": 100.0}, index=cal),
                     pd.Series(0.0, index=cal))
    d = add_crypto(base, native)
    cfg = replace(PRIMARY4, eval_start="2024-01-03")
    t = constant_targets({"BTC-USD": 0.10}, cal)  # decided at Tuesday's close
    res = simulate(t, d, cfg)
    # Each row carries the previous UTC day's close: Tue=Jan 1 (100), Wed=Jan 2 (100), Thu=Jan 3 (110).
    # Decided at Tuesday's stock close, filled at the next midnight-UTC close (100), then rides 100 -> 110.
    nav = res.nav
    assert nav.loc["2024-01-03"] == pytest.approx(1 - 0.10 * 0.0025)  # bought at 100, paid 25 bp
    assert nav.loc["2024-01-04"] == pytest.approx((1 - 0.10 * 0.0025) * (1 + 0.10 * 0.10), rel=1e-12)


def test_crypto_cap():
    cal = pd.bdate_range("2020-01-01", periods=200)
    rng = np.random.default_rng(3)
    close = pd.DataFrame({"SPY": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 200))),
                          "BTC-USD": 100 * np.exp(np.cumsum(rng.normal(0, 0.002, 200)))}, index=cal)
    book = pd.DataFrame({"SPY": 0.0, "BTC-USD": 1.0}, index=cal)  # low-vol coin: target would be huge
    w, _ = vol_target(book, close, PRIMARY4)
    assert w["BTC-USD"].max() == pytest.approx(0.15)


def test_round4_end_to_end(tmp_path):
    native = make_crypto()
    d = add_crypto(make_market(end="2026-11-30"), native)
    s = run_exam4(d, native, tmp_path, root=tmp_path)
    assert [r["id"] for r in s["verdict_F1"]] == ["P1", "P2", "P3", "P4", "P5", "Stretch"]
    json.loads((tmp_path / "summary.json").read_text(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    for name in ("REPORT.md", "report.html", "nav.csv", "F1_targets.csv"):
        assert (tmp_path / name).stat().st_size > 500
    tg = pd.read_csv(tmp_path / "F1_targets.csv", index_col=0, parse_dates=True)
    assert tg[list(CRYPTO)].max().max() <= 0.15 + 1e-9
    assert tg.loc[:"2015-06-30", list(CRYPTO)].abs().sum().sum() == 0.0  # no coin before a year of history
    later = make_crypto(end="2026-12-01")  # live case: crypto has a newer UTC day than the last stock close
    book, info = todays_book4(d, later, PRIMARY4, 100_000.0)
    assert info["gross"] <= PRIMARY4.gross_cap + 1e-9
    for sym in CRYPTO:
        if sym in book.index:
            assert book.loc[sym, "last_price"] == pytest.approx(later[sym].iloc[-1], rel=1e-4)

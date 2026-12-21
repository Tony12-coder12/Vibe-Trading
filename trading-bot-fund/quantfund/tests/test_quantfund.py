"""Tests for the Round 3 fund layer. Run: python -m pytest quantfund/tests -q"""
from __future__ import annotations

import json
import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from quantfund import config, metrics
from quantfund.backtest import constant_targets, simulate
from quantfund.data import PriceData, load_csv_dir, read_bar_csv
from quantfund.exam import benchmark, run_exam
from quantfund.live import todays_book
from quantfund.portfolio import build_targets
from quantfund.sleeves import build_sleeves, dip, month_end_flags, momentum, rotation, rsi, trend
from quantfund.synthetic import make_market, make_stock_panel

CFG = config.PRIMARY


def truncate(d: PriceData, end) -> PriceData:
    end = pd.Timestamp(end)
    cut = lambda f: None if f is None else f.loc[:end]  # noqa: E731
    return PriceData(cut(d.close), cut(d.open), cut(d.high), cut(d.low), d.tbill.loc[:end], cut(d.volume),
                     list(d.notes), cut(d.dollar_volume))


def frame_market(close: pd.DataFrame, opn: pd.DataFrame | None = None, tbill: float = 0.0) -> PriceData:
    opn = close.copy() if opn is None else opn
    return PriceData(close, opn, close.copy(), close.copy(), pd.Series(tbill, index=close.index))


@pytest.fixture(scope="module")
def market() -> PriceData:
    return make_market(start="2003-01-02", end="2014-12-31")


# ---------------------------------------------------------------- calendar and look-ahead


def test_month_end_flags():
    idx = pd.bdate_range("2021-01-04", "2021-03-31")
    f = pd.Series(month_end_flags(idx), index=idx)
    assert list(f[f].index.strftime("%Y-%m-%d")) == ["2021-01-29", "2021-02-26", "2021-03-31"]
    mid = pd.bdate_range("2021-01-04", "2021-03-15")
    assert not month_end_flags(mid)[-1]


@pytest.mark.parametrize("cut", ["2009-06-17", "2011-02-28"])
def test_no_lookahead_truncation(market, cut):
    """Targets up to a date must not change when later data is removed."""
    full, _, _ = build_targets(build_sleeves(market, CFG), market.close, CFG)
    short_d = truncate(market, cut)
    short, _, _ = build_targets(build_sleeves(short_d, CFG), short_d.close, CFG)
    upto = short.index[-2]  # the final row's month-end flag is a calendar guess; earlier rows must match exactly
    pd.testing.assert_frame_equal(full.loc[:upto, short.columns], short.loc[:upto], atol=1e-12, rtol=0)


def test_no_lookahead_future_shock(market):
    """Rewriting every price after a date leaves earlier targets untouched."""
    cut = pd.Timestamp("2010-03-15")
    rng = np.random.default_rng(0)
    shocked = PriceData(market.close.copy(), market.open.copy(), market.high.copy(), market.low.copy(), market.tbill)
    after = shocked.close.index > cut
    noise = np.exp(np.cumsum(rng.normal(0, 0.03, (after.sum(), shocked.close.shape[1])), axis=0))
    for f in (shocked.close, shocked.open, shocked.high, shocked.low):
        f.loc[after] = f.loc[after].to_numpy() * noise
    a, _, _ = build_targets(build_sleeves(market, CFG), market.close, CFG)
    b, _, _ = build_targets(build_sleeves(shocked, CFG), shocked.close, CFG)
    pd.testing.assert_frame_equal(a.loc[:cut], b.loc[:cut], atol=1e-12, rtol=0)
    assert not np.allclose(a.loc[cut:].iloc[30:].to_numpy(), b.loc[cut:].iloc[30:].to_numpy())


# ---------------------------------------------------------------- simulator


def _flat(n=40, tbill=0.0, tickers=("SPY",)):
    idx = pd.bdate_range("2020-01-01", periods=n)
    return frame_market(pd.DataFrame(100.0, index=idx, columns=list(tickers)), tbill=tbill)


@pytest.mark.parametrize("fill", ["open", "close"])
def test_costs_exact(fill):
    d = _flat()
    cfg = replace(CFG, eval_start=str(d.index[1].date()), fill=fill)
    t = pd.DataFrame({"SPY": [(i + 1) % 2 for i in range(len(d.index))]}, index=d.index, dtype=float)
    res = simulate(t, d, cfg)
    days = len(res.nav) - 1
    assert res.turnover.iloc[1:].eq(1.0).all()
    assert res.nav.iloc[-1] == pytest.approx((1 - 0.0005) ** days, rel=1e-12)


def test_margin_interest_exact():
    d = _flat(tbill=0.04)
    cfg = replace(CFG, eval_start=str(d.index[1].date()))
    res = simulate(constant_targets({"SPY": 2.0}, d.index), d, cfg)
    days = len(res.nav) - 1
    expected = (1 - 2.0 * 0.0005) * (1 - (0.04 + 0.025) / 252) ** (days - 1)
    assert res.nav.iloc[-1] == pytest.approx(expected, rel=1e-12)


def test_cash_interest_and_floor():
    d = _flat(tbill=0.04)
    cfg = replace(CFG, eval_start=str(d.index[1].date()))
    res = simulate(constant_targets({"SPY": 0.0}, d.index), d, cfg)
    days = len(res.nav) - 1
    assert res.nav.iloc[-1] == pytest.approx((1 + 0.039 / 252) ** (days - 1), rel=1e-12)
    d0 = _flat(tbill=0.0005)  # T-bill below the 0.10% spread: cash earns 0, not a negative rate
    res0 = simulate(constant_targets({"SPY": 0.0}, d0.index), d0, replace(cfg, eval_start=str(d0.index[1].date())))
    assert res0.nav.iloc[-1] == pytest.approx(1.0)


def test_short_fee():
    d = _flat(tbill=0.0)
    cfg = replace(CFG, eval_start=str(d.index[1].date()))
    res = simulate(constant_targets({"SPY": -0.5}, d.index), d, cfg)
    days = len(res.nav) - 1
    assert res.nav.iloc[-1] == pytest.approx((1 - 0.5 * 0.0005) * (1 - 0.5 * 0.005 / 252) ** (days - 1), rel=1e-12)


def test_next_open_fill_timing():
    idx = pd.bdate_range("2020-01-01", periods=3)
    close = pd.DataFrame({"SPY": [100.0, 121.0, 121.0]}, index=idx)
    opn = pd.DataFrame({"SPY": [100.0, 110.0, 121.0]}, index=idx)
    d = frame_market(close, opn)
    t = constant_targets({"SPY": 1.0}, idx)  # decided after day 0's close
    cfg = replace(CFG, eval_start=str(idx[1].date()), cost_bps=0.0)
    on_open = simulate(t, d, cfg)
    on_close = simulate(t, d, replace(cfg, fill="close"))
    assert on_open.nav.iloc[1] == pytest.approx(1.10)  # missed the overnight gap, caught 110 -> 121
    assert on_close.nav.iloc[1] == pytest.approx(1.00)  # bought at day 1's close
    assert on_open.nav.iloc[-1] == pytest.approx(1.10)


def test_band_skips_small_trades():
    d = _flat()
    cfg = replace(CFG, eval_start=str(d.index[1].date()))
    t = pd.DataFrame({"SPY": np.where(np.arange(len(d.index)) < 10, 0.50, 0.515)}, index=d.index)
    res = simulate(t, d, cfg)
    assert res.turnover.sum() == pytest.approx(0.50)  # the 1.5-point change is inside the band


def test_benchmark_is_buy_and_hold(market):
    b = benchmark(market)
    start = b.nav.index[1]
    expected = market.close["SPY"].iloc[-1] / market.open["SPY"].loc[start]
    assert b.nav.iloc[-1] == pytest.approx(expected, rel=1e-9)


# ---------------------------------------------------------------- portfolio layer


def test_vol_target_and_limits(market):
    for vid, target in (("V1", 0.15), ("V2", 0.10)):
        _, cfg, _ = config.VERSIONS[vid]
        tg, _, _ = build_targets(build_sleeves(market, cfg), market.close, cfg)
        assert tg.abs().sum(axis=1).max() <= cfg.gross_cap + 1e-9
        assert tg.abs().max().max() <= cfg.asset_cap + 1e-9
        res = simulate(tg, market, cfg)
        vol = metrics.stats(res.nav, market.tbill)["vol"]
        assert 0.75 * target < vol < 1.2 * target, (vid, vol)


# ---------------------------------------------------------------- sleeve rules


def _trend_prices(slopes: dict[str, float], n=400, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n)
    data = {k: 100 * np.exp(np.cumsum(s / 252 + rng.normal(0, 0.002, n))) for k, s in slopes.items()}
    return pd.DataFrame(data, index=idx)


def test_rotation_matches_reference():
    slopes = {"SPY": 0.30, "QQQ": 0.25, "IWM": 0.20, "EFA": 0.15, "EEM": 0.10, "TLT": 0.05, "IEF": 0.0, "GLD": -0.10}
    c = _trend_prices(slopes)
    c.iloc[-22:, 0] = c.iloc[-23, 0] * np.linspace(0.97, 0.62, 22)  # SPY breaks below its 200-day average
    d = frame_market(c)
    flags = month_end_flags(c.index)
    w = rotation(d, CFG, flags)
    for t in np.flatnonzero(flags)[-6:]:
        if t < 252:
            continue
        hist = c.iloc[: t + 1]
        score = {k: np.mean([hist[k].iloc[-1] / hist[k].iloc[-1 - n] - 1 for n in (63, 126, 252)]) for k in c}
        top = sorted(score, key=score.get, reverse=True)[:3]
        for k in c:
            above = hist[k].iloc[-1] > hist[k].iloc[-200:].mean()
            assert w[k].iloc[t] == pytest.approx(1 / 3 if (k in top and above) else 0.0), (c.index[t], k)


def test_trend_long_flat_and_long_short():
    c = _trend_prices({"SPY": 0.30, "TLT": -0.30})
    d = frame_market(c)
    flags = month_end_flags(c.index)
    lf = trend(d, CFG, flags).iloc[-1]
    ls = trend(d, replace(CFG, trend_long_short=True), flags).iloc[-1]
    assert lf["SPY"] > 0 and lf["TLT"] == 0
    assert ls["SPY"] > 0 and ls["TLT"] < 0


def test_rsi_extremes():
    up = pd.DataFrame({"A": np.arange(1.0, 30.0)})
    assert rsi(up, 2)["A"].iloc[-1] == pytest.approx(100.0)
    down = pd.DataFrame({"A": np.arange(30.0, 1.0, -1)})
    assert rsi(down, 2)["A"].iloc[-1] == pytest.approx(0.0)


def _dip_path(n=300, seed=3):
    """Noisy uptrend (realistic ATR), well above its 200-day average."""
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(0.0015 + rng.normal(0, 0.01, n)))


def test_dip_entry_and_exit_on_5_day_average():
    n = 300
    idx = pd.bdate_range("2015-01-01", periods=n)
    px = _dip_path(n)
    px[270:273] = px[269] * np.array([0.99, 0.98, 0.97])  # three down days: RSI(2) collapses
    px[273:] = px[269] * 1.02 * np.exp(np.linspace(0, 0.02, n - 273))  # bounce above the 5-day average
    d = frame_market(pd.DataFrame({"SPY": px}, index=idx))
    cfg = replace(CFG, dip_atr_mult=1e9)  # stop disabled: only the 5-day-average exit can fire here
    w = dip(d, cfg)["SPY"]
    r = rsi(pd.DataFrame({"SPY": px}, index=idx), 2)["SPY"]
    sma200 = pd.Series(px).rolling(200).mean().to_numpy()
    ok = (r.to_numpy() < 10) & (px > sma200) & (np.arange(n) >= 252)
    first = int(np.flatnonzero(ok & (np.arange(n) >= 270))[0])
    assert w.iloc[first] == pytest.approx(1 / CFG.dip_slots)
    assert w.iloc[first:273].eq(1 / CFG.dip_slots).all()
    assert w.iloc[273] == 0.0  # first close above the 5-day average


def test_dip_atr_stop():
    n = 300
    idx = pd.bdate_range("2015-01-01", periods=n)
    px = _dip_path(n)
    px[270:273] = px[269] * np.array([0.99, 0.98, 0.97])
    px[273:] = px[272] * 0.80  # collapse far beyond 3 x ATR, then flat (never above the 5-day average)
    d = frame_market(pd.DataFrame({"SPY": px}, index=idx))
    w = dip(d, CFG)["SPY"]
    held = np.flatnonzero(w.to_numpy()[:273] > 0)
    assert len(held) > 0 and w.iloc[273] == 0.0  # stopped out on the collapse day


def test_dip_time_stop():
    n = 300
    idx = pd.bdate_range("2015-01-01", periods=n)
    px = 100 * np.exp(np.linspace(0, 0.5, n))
    px[260:] = px[259] * np.exp(np.linspace(-0.0005, -0.006, n - 260))  # slow grind down, never above the 5-day average
    d = frame_market(pd.DataFrame({"SPY": px}, index=idx))
    w = dip(d, replace(CFG, dip_atr_mult=1e9))["SPY"]  # stop disabled: only the time stop can end the trade
    held = np.flatnonzero(w.to_numpy() > 0)
    assert len(held) > 0
    runs = np.split(held, np.flatnonzero(np.diff(held) != 1) + 1)
    assert max(len(r) for r in runs) <= CFG.dip_max_days


def test_momentum_picks_top_20():
    from quantfund.data import add_stock_panel

    d = make_market(start="2012-01-02", end="2018-12-31")
    d = add_stock_panel(d, make_stock_panel(d, n_stocks=40))
    flags = month_end_flags(d.index)
    w = momentum(d, CFG, flags)
    t = np.flatnonzero(flags)[-1]
    row = w.iloc[t]
    assert row.sum() == pytest.approx(1.0)
    assert (row > 0).sum() == 20
    c = d.close[w.columns]
    score = (c.shift(21) / c.shift(252) - 1).iloc[t].dropna()
    assert set(row[row > 0].index) == set(score.nlargest(20).index)


# ---------------------------------------------------------------- metrics


def test_metrics_basics():
    idx = pd.to_datetime(["2020-01-01", "2021-01-01", "2022-01-01"])
    nav = pd.Series([1.0, 1.5, 2.0], index=idx)
    assert metrics.cagr(nav) == pytest.approx(2.0 ** (365.25 / 731) - 1)
    dd = metrics.drawdown(pd.Series([1.0, 2.0, 1.0, 3.0], index=pd.bdate_range("2020-01-01", periods=4)))
    assert dd["max_dd"] == pytest.approx(-0.5)
    assert metrics.norm_ppf(0.975) == pytest.approx(1.959963985, abs=1e-8)
    assert metrics.norm_cdf(metrics.norm_ppf(0.3)) == pytest.approx(0.3, abs=1e-9)
    assert metrics.expected_max_sharpe(1000, 1e-4) > metrics.expected_max_sharpe(10, 1e-4) > 0
    assert metrics.psr(0.05, 2500, 0.0, 3.0, 0.0) > 0.99
    assert metrics.psr(0.0, 2500, 0.0, 3.0, 0.0) == pytest.approx(0.5)


def test_slice_nav_rebases_on_prior_close():
    nav = pd.Series([1.0, 2.0, 4.0], index=pd.to_datetime(["2019-12-31", "2020-01-02", "2020-01-03"]))
    s = metrics.slice_nav(nav, "2020-01-01")
    assert list(s) == [1.0, 2.0, 4.0]
    s2 = metrics.slice_nav(nav, "2020-01-03")
    assert list(s2) == [1.0, 2.0]


# ---------------------------------------------------------------- data loading


def test_csv_loaders(tmp_path):
    idx = pd.bdate_range("2020-01-01", periods=300)
    yahoo = pd.DataFrame({"Date": idx.strftime("%Y-%m-%d"), "Open": 10.0, "High": 11.0, "Low": 9.0,
                          "Close": 10.0, "Adj Close": 5.0, "Volume": 1000})
    yahoo.to_csv(tmp_path / "SPY.csv", index=False)
    alpaca = pd.DataFrame({"timestamp": (idx + pd.Timedelta(hours=4)).tz_localize("UTC").astype(str),
                           "open": 20.0, "high": 21.0, "low": 19.0, "close": 20.0, "volume": 5})
    alpaca.to_csv(tmp_path / "ief.csv", index=False)
    pd.DataFrame({"Date": idx.strftime("%Y-%m-%d"), "Close": 4.5}).to_csv(tmp_path / "IRX.csv", index=False)
    b = read_bar_csv(tmp_path / "SPY.csv")
    assert b["adjclose"].iloc[0] == 5.0
    d = load_csv_dir(tmp_path, tickers=("SPY", "IEF"), start="2019-01-01")
    assert d.open["SPY"].iloc[0] == pytest.approx(5.0)  # open scaled by adj/close = 0.5
    assert d.close["IEF"].iloc[-1] == pytest.approx(20.0)
    assert d.tbill.iloc[-1] == pytest.approx(0.045)


# ---------------------------------------------------------------- end to end


def test_exam_and_today_end_to_end(tmp_path):
    from quantfund.data import add_stock_panel

    d = make_market(end="2026-09-30")
    d = add_stock_panel(d, make_stock_panel(d, n_stocks=40))
    s = run_exam(d, tmp_path, has_panel=True, root=tmp_path)
    assert len(s["verdict_V1"]) == 5
    assert s["trials"]["total"] == config.PRIOR_TRIALS + len(config.VERSIONS)
    text = (tmp_path / "summary.json").read_text()
    json.loads(text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))  # no NaN in the JSON
    for name in ("REPORT.md", "report.html", "nav.csv"):
        assert (tmp_path / name).stat().st_size > 1000
    book, info = todays_book(d, config.PRIMARY, 100_000.0)
    assert info["gross"] <= config.PRIMARY.gross_cap + 1e-9
    assert math.isclose(book["target_value"].abs().sum(), info["gross"] * 100_000.0, rel_tol=1e-3)


def test_yahoo_chart_parsing_and_cache(tmp_path, monkeypatch):
    """The download path can't reach Yahoo from CI; check parsing and caching on a canned response."""
    import io

    from quantfund import data as qd

    ts = [int(pd.Timestamp(d).timestamp()) + 14 * 3600 + 30 * 60 for d in ("2024-01-02", "2024-01-03", "2024-01-04")]
    payload = {"chart": {"result": [{
        "meta": {"gmtoffset": -18000},
        "timestamp": ts,
        "indicators": {
            "quote": [{"open": [10.0, 11.0, 12.0], "high": [10.5, 11.5, 12.5], "low": [9.5, 10.5, 11.5],
                       "close": [10.0, 11.0, None], "volume": [100, 200, 300]}],
            "adjclose": [{"adjclose": [5.0, 5.5, None]}],
        },
    }]}}
    monkeypatch.setattr(qd.urllib.request, "urlopen", lambda req, timeout=30: io.BytesIO(json.dumps(payload).encode()))
    df = qd.fetch_yahoo("SPY", "2024-01-01", "2024-01-04", tmp_path)
    assert list(df.index.strftime("%Y-%m-%d")) == ["2024-01-02", "2024-01-03"]  # null close dropped, dates in NY time
    assert df["adjclose"].tolist() == [5.0, 5.5]
    monkeypatch.setattr(qd.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    again = qd.fetch_yahoo("SPY", "2024-01-01", "2024-01-04", tmp_path, offline=True)
    pd.testing.assert_frame_equal(again, df, check_freq=False)


def test_last_finished_session():
    from quantfund.data import last_finished_session as lfs

    ny = lambda s: pd.Timestamp(s, tz="America/New_York")  # noqa: E731
    assert lfs(ny("2026-12-01 16:40")) == pd.Timestamp("2026-12-01")  # Tue after the close
    assert lfs(ny("2026-12-02 05:07")) == pd.Timestamp("2026-12-01")  # Wed before the open
    assert lfs(ny("2026-12-02 12:00")) == pd.Timestamp("2026-12-01")  # Wed mid-session
    assert lfs(ny("2026-12-05 05:07")) == pd.Timestamp("2026-12-04")  # Sat -> Fri
    assert lfs(ny("2026-12-07 05:07")) == pd.Timestamp("2026-12-04")  # Mon before the open -> Fri


def test_live_cache_refreshes_when_missing_last_session(tmp_path, monkeypatch):
    """A live run (no end date) must re-download a cache that lacks the last finished session."""
    from quantfund import data as qd

    idx = pd.DatetimeIndex(["2026-11-27", "2026-11-30"], name="date")
    old = pd.DataFrame({c: [1.0, 2.0] for c in ("open", "high", "low", "close", "adjclose", "volume")}, index=idx)
    old.to_csv(tmp_path / "SPY.csv")
    new = pd.concat([old, pd.DataFrame({c: [3.0] for c in old.columns}, index=pd.DatetimeIndex(["2026-12-01"]))])
    calls = []
    monkeypatch.setattr(qd, "_fetch_chart_api", lambda *a: calls.append(a) or new.copy())
    monkeypatch.setattr(qd, "last_finished_session", lambda now=None: pd.Timestamp("2026-12-01"))
    assert qd.fetch_yahoo("SPY", "2020-01-01", None, tmp_path).index.max() == pd.Timestamp("2026-12-01")
    assert len(calls) == 1
    qd.fetch_yahoo("SPY", "2020-01-01", None, tmp_path)  # now fresh: served from cache
    assert len(calls) == 1


def _lagging_payload(instrument="ETF", rmt_offset=0, end_day="2026-12-15"):
    """Canned chart response whose newest bar (Dec 15) has no close yet; the meta quote is final."""
    bar = lambda d: int(pd.Timestamp(d + " 14:30").timestamp())  # noqa: E731 - 9:30 ET as UTC
    end = int(pd.Timestamp(end_day + " 21:00").timestamp())  # 16:00 ET as UTC
    return {"chart": {"result": [{
        "meta": {"instrumentType": instrument, "gmtoffset": -18000, "regularMarketPrice": 688.57,
                 "regularMarketTime": end + rmt_offset, "regularMarketDayHigh": 699.0, "regularMarketDayLow": 686.0,
                 "currentTradingPeriod": {"regular": {"start": end - 23400, "end": end}}},
        "timestamp": [bar("2026-12-11"), bar("2026-12-14"), bar("2026-12-15")],
        "indicators": {
            "quote": [{"open": [700.0, 707.5, 696.0], "high": [711.0, 711.6, None], "low": [699.0, 695.0, None],
                       "close": [705.29, 697.43, None], "volume": [1, 2, None]}],
            "adjclose": [{"adjclose": [705.29, 697.43, None]}],
        },
    }]}}


def test_lagging_close_filled_from_final_quote(monkeypatch):
    import io

    from quantfund import data as qd

    def run(payload):
        monkeypatch.setattr(qd.urllib.request, "urlopen", lambda req, timeout=30: io.BytesIO(json.dumps(payload).encode()))
        return qd._fetch_chart_api("SPY", "2026-12-01", "2026-12-15")

    df = run(_lagging_payload())
    assert df.index[-1] == pd.Timestamp("2026-12-15")
    last = df.iloc[-1]
    assert (last["close"], last["adjclose"], last["high"], last["low"], last["open"]) == (688.57, 688.57, 699.0, 686.0, 696.0)
    assert df.loc["2026-12-14", "close"] == 697.43  # earlier bars untouched

    # Not filled: crypto, a quote stamped before the session close, or a quote from another day.
    for payload in (_lagging_payload(instrument="CRYPTOCURRENCY"), _lagging_payload(rmt_offset=-60),
                    _lagging_payload(end_day="2026-12-16")):
        assert run(payload).index[-1] == pd.Timestamp("2026-12-14")


def test_stock_panel_file_roundtrip(tmp_path):
    from quantfund.data import add_stock_panel, load_stock_panel

    d = make_market(start="2012-01-02", end="2018-12-31")
    syn = make_stock_panel(d, n_stocks=30)
    f = syn.assign(volume=syn["dollar_volume"] / syn["close"])[["date", "symbol", "open", "close", "volume"]]
    f = f.rename(columns={"date": "timestamp", "symbol": "Symbol"})
    f.to_csv(tmp_path / "panel.csv", index=False)
    panel = load_stock_panel(tmp_path / "panel.csv")
    assert panel["symbol"].nunique() == 30
    merged = add_stock_panel(d, panel)
    assert merged.close.loc["2018-12-31", "S000"] == pytest.approx(syn.query("symbol == 'S000'")["close"].iloc[-1])
    w = momentum(merged, CFG, month_end_flags(merged.index))
    assert w.iloc[-1].sum() == pytest.approx(1.0)


def test_nyse_calendar_and_period_ends():
    from quantfund.calendar import is_trading_day, last_finished_session, next_trading_day
    from quantfund.round4 import week_end_flags

    assert not is_trading_day("2026-12-25") and not is_trading_day("2027-03-26") and is_trading_day("2027-12-31")
    assert next_trading_day("2026-12-24") == pd.Timestamp("2026-12-28")
    ny = lambda s: pd.Timestamp(s, tz="America/New_York")  # noqa: E731
    assert last_finished_session(ny("2026-12-25 05:07")) == pd.Timestamp("2026-12-24")  # Christmas: Thursday
    assert last_finished_session(ny("2027-01-01 05:07")) == pd.Timestamp("2026-12-31")
    # newest row Thursday Dec 24 (Friday is Christmas): it ends the week but not the month
    idx = pd.bdate_range("2026-12-14", "2026-12-24")
    assert week_end_flags(idx)[-1] and not month_end_flags(idx)[-1]
    idx = pd.bdate_range("2026-12-21", "2026-12-31")
    assert month_end_flags(idx)[-1] and week_end_flags(idx)[-1]


def test_crypto_unfinished_utc_day_is_dropped():
    from quantfund.data import drop_unfinished_bar

    df = pd.DataFrame({"close": [1.0, 2.0, 3.0]}, index=pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"]))
    evening_ny = pd.Timestamp("2026-12-02 21:37", tz="America/New_York")  # 02:37 UTC on Dec 3
    assert list(drop_unfinished_bar(df, crypto=True, now=evening_ny).index.day) == [1, 2]
    # the old New York-date rule would have kept Dec 3's partial UTC day here
    assert list(drop_unfinished_bar(df, crypto=False, now=evening_ny).index.day) == [1, 2, 3]


def test_live_crypto_always_redownloads(tmp_path, monkeypatch):
    from quantfund import data as qd

    idx = pd.DatetimeIndex(["2026-12-01", "2026-12-02"], name="date")
    old = pd.DataFrame({c: [1.0, 2.0] for c in ("open", "high", "low", "close", "adjclose", "volume")}, index=idx)
    old.to_csv(tmp_path / "BTC-USD.csv")
    calls = []
    monkeypatch.setattr(qd, "_fetch_chart_api", lambda *a: calls.append(a) or old.copy())
    qd.fetch_yahoo("BTC-USD", "2020-01-01", None, tmp_path)
    assert len(calls) == 1  # fetched even though the cache looked current
    monkeypatch.setattr(qd, "_fetch_chart_api", lambda *a: (_ for _ in ()).throw(OSError("down")))
    monkeypatch.setattr(qd, "_fetch_yfinance", lambda *a: (_ for _ in ()).throw(OSError("down")))
    assert qd.fetch_yahoo("BTC-USD", "2020-01-01", None, tmp_path).index.max() == pd.Timestamp("2026-12-02")


def test_lagging_ticker_is_reported():
    from quantfund.data import lagging_notes

    cal = pd.bdate_range("2026-12-01", "2026-12-04")
    raw = {"SPY": pd.DataFrame({"close": 1.0}, index=cal), "TLT": pd.DataFrame({"close": 1.0}, index=cal[:-1]),
           "UUP": pd.DataFrame({"close": 1.0}, index=cal[:1] - pd.Timedelta(days=400))}  # long gone: not "lagging"
    assert lagging_notes(raw, cal) == ["lagging TLT: last bar 2026-12-03, carried forward to 2026-12-04"]

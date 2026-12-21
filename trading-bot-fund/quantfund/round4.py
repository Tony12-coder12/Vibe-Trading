"""Round 4: match SPY's growth with much smaller drops; adds a crypto trend sleeve.

Rules: research/r4/ROUND4_PREREGISTRATION.md. Run: python -m quantfund.round4 exam
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, metrics
from .backtest import simulate
from .calendar import next_trading_day
from .config import FundConfig
from .data import PriceData, fetch_yahoo, load_yahoo
from .exam import _clean, _json_default, _window_stats, benchmark, evaluate, file_hashes, sixty_forty
from .portfolio import build_targets, sleeve_returns
from .sleeves import build_sleeves

CRYPTO = ("BTC-USD", "ETH-USD")
ALPACA_SYMBOL = {"BTC-USD": "BTC/USD", "ETH-USD": "ETH/USD"}
PRIOR_TRIALS = 238  # Rounds 1-3
SCORE_END = "2026-11-30"
CRYPTO_ERA = ("2016-01-01", None)


@dataclass(frozen=True)
class Round4Config(FundConfig):
    sleeves: tuple[str, ...] = ("core", "trend", "rotation", "crypto")
    vol_target: float = 0.12
    margin_spread: float = 0.013  # leverage through 2x funds, not margin
    crypto_lookbacks: tuple[int, ...] = (7, 28, 91)  # calendar days
    crypto_vol_days: int = 30
    crypto_vol_floor: float = 0.20
    crypto_min_days: int = 365
    cost_bps_by_asset: tuple[tuple[str, float], ...] = (("BTC-USD", 25.0), ("ETH-USD", 25.0))
    asset_caps: tuple[tuple[str, float], ...] = (("BTC-USD", 0.15), ("ETH-USD", 0.15))


PRIMARY4 = Round4Config()

# id -> (description, config, needs stock panel)
VERSIONS4: dict[str, tuple[str, Round4Config, bool]] = {
    "F1": ("Primary: core, trend, rotation, crypto trend; 12% vol; 2x-fund financing", PRIMARY4, False),
    "F2": ("Risk dial: F1 at 10% vol", replace(PRIMARY4, vol_target=0.10), False),
    "F3": ("Risk dial: F1 at 15% vol", replace(PRIMARY4, vol_target=0.15), False),
    "F4": ("F1 without crypto", replace(PRIMARY4, sleeves=("core", "trend", "rotation")), False),
    "F5": ("F1 without trend", replace(PRIMARY4, sleeves=("core", "rotation", "crypto")), False),
    "F6": ("F1 financed by margin (T-bill + 2.5%)", replace(PRIMARY4, margin_spread=0.025), False),
    "F7": ("F1 without leverage (gross cap 1.0)", replace(PRIMARY4, gross_cap=1.0), False),
    "F8": ("Crypto trend alone", replace(PRIMARY4, sleeves=("crypto",)), False),
    "F9": ("F1 plus stock momentum", replace(PRIMARY4, sleeves=PRIMARY4.sleeves + ("momentum",)), True),
}


# ---------------------------------------------------------------- crypto data and timing


def align_crypto(native: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Row D gets the latest crypto value dated D-1 or earlier.

    A crypto day closes at midnight UTC (7-8 pm New York), after the stock close, so at the
    stock close of day D only closes up to calendar day D-1 are known.
    """
    shifted = native.copy()
    shifted.index = shifted.index + pd.Timedelta(days=1)
    return shifted.reindex(calendar, method="ffill")


def load_crypto_native(cache_dir: str | Path, end: str | None = None, offline: bool = False,
                       start: str = "2014-01-01") -> pd.DataFrame:
    cols = {}
    for sym in CRYPTO:
        df = fetch_yahoo(sym, start, end, Path(cache_dir), offline)
        cols[sym] = df["adjclose"]
    native = pd.DataFrame(cols).sort_index()
    if end:
        native = native.loc[: pd.Timestamp(end)]
    return native


def add_crypto(data: PriceData, native: pd.DataFrame) -> PriceData:
    """Crypto fills at the midnight-UTC close after the decision: its open on row D equals its close on row D."""
    aligned = align_crypto(native, data.index)
    nan = pd.DataFrame(np.nan, index=data.index, columns=aligned.columns)
    return PriceData(
        close=pd.concat([data.close, aligned], axis=1),
        open=pd.concat([data.open, aligned.copy()], axis=1),
        high=pd.concat([data.high, nan], axis=1),
        low=pd.concat([data.low, nan.copy()], axis=1),
        tbill=data.tbill,
        volume=data.volume,
        notes=data.notes + ["crypto: Yahoo BTC-USD/ETH-USD, each stock day uses the previous UTC day's close"],
        dollar_volume=data.dollar_volume,
    )


def week_end_flags(index: pd.DatetimeIndex) -> np.ndarray:
    """True on the last trading day of each ISO week (the final row counts if the next NYSE session starts a new week)."""
    iso = index.isocalendar()
    key = (iso["year"].astype("int64") * 100 + iso["week"].astype("int64")).to_numpy()
    flags = np.r_[key[1:] != key[:-1], True]
    last = index[-1]
    nxt = next_trading_day(last)  # NYSE holidays known: Thursday before a Friday holiday ends its week
    flags[-1] = nxt.isocalendar()[:2] != last.isocalendar()[:2]
    return flags


def crypto_raw_weights(native: pd.DataFrame, cfg: Round4Config) -> pd.DataFrame:
    """Signals on crypto's own daily calendar, using closes up to and including each day."""
    c = native[[s for s in CRYPTO if s in native.columns]]
    sig = sum(np.sign(c / c.shift(n) - 1.0) for n in cfg.crypto_lookbacks) / len(cfg.crypto_lookbacks)
    sig = sig.clip(lower=0.0)  # long-flat: Alpaca can't short crypto
    vol = ((c / c.shift(1) - 1.0).rolling(cfg.crypto_vol_days).std() * np.sqrt(365.0)).clip(lower=cfg.crypto_vol_floor)
    have = c.notna()
    ok = have.cumsum().ge(cfg.crypto_min_days) & have & sig.notna() & vol.notna()
    n = ok.sum(axis=1).replace(0, np.nan)
    return (sig / vol).where(ok, 0.0).div(n, axis=0).fillna(0.0)


def crypto_sleeve(native: pd.DataFrame, calendar: pd.DatetimeIndex, cfg: Round4Config) -> pd.DataFrame:
    w = align_crypto(crypto_raw_weights(native, cfg), calendar).fillna(0.0)
    w.loc[~week_end_flags(calendar), :] = np.nan
    return w.ffill().fillna(0.0)


def build_sleeves4(data: PriceData, native: pd.DataFrame, cfg: Round4Config) -> dict[str, pd.DataFrame]:
    standard = build_sleeves(data, replace(cfg, sleeves=tuple(s for s in cfg.sleeves if s != "crypto")))
    if "crypto" in cfg.sleeves:
        standard["crypto"] = crypto_sleeve(native, data.index, cfg)
    return {k: standard[k] for k in cfg.sleeves}


# ---------------------------------------------------------------- exam


def run_version4(cfg: Round4Config, data: PriceData, native: pd.DataFrame):
    sl = build_sleeves4(data, native, cfg)
    targets, scales, exante = build_targets(sl, data.close, cfg)
    res = simulate(targets, data, cfg)
    sr = pd.DataFrame({k: sleeve_returns(w, data.close) for k, w in sl.items()})
    return res, targets, scales, exante, sr


def pass_table4(ev: dict, bench_ev: dict) -> list[dict]:
    f, s = ev["full"], ev["2010-2024"]
    bf, bs = bench_ev["full"], bench_ev["2010-2024"]
    rows = [
        ("P1", "Full window: growth gap vs SPY >= 0.0 pts/yr", f"{f['gap'] * 100:+.1f} pts", f["gap"] >= 0.0),
        ("P2", "Full window: worst drop no deeper than half of SPY's",
         f"{f['max_dd'] * 100:.1f}% vs half of {bf['max_dd'] * 100:.1f}%", f["max_dd"] >= 0.5 * bf["max_dd"]),
        ("P3", "2010-2024: gap >= -1.0 pts/yr and worst drop smaller than SPY's",
         f"{s['gap'] * 100:+.1f} pts; {s['max_dd'] * 100:.1f}% vs {bs['max_dd'] * 100:.1f}%",
         s["gap"] >= -0.01 and s["max_dd"] > bs["max_dd"]),
        ("P4", "Ahead of SPY in >= 50% of rolling 36-month windows",
         f"{ev['rolling36']['share_ahead'] * 100:.0f}% of {ev['rolling36']['windows']}",
         ev["rolling36"]["share_ahead"] >= 0.50),
        ("P5", "Deflated Sharpe ratio >= 0.95",
         f"{ev['dsr']['dsr']:.2f} ({ev['dsr']['trials']} trials)", ev["dsr"]["dsr"] >= 0.95),
        ("Stretch", "Full window: growth gap >= +1.0 pts/yr", f"{f['gap'] * 100:+.1f} pts", f["gap"] >= 0.01),
    ]
    return [{"id": a, "test": b, "result": c, "pass": bool(d)} for a, b, c, d in rows]


def run_exam4(data: PriceData, native: pd.DataFrame, out_dir: str | Path, has_panel: bool = False,
              root: str | Path = ".") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bench = benchmark(data)
    ctx = sixty_forty(data)
    runs = {}
    for vid, (desc, cfg, needs_panel) in VERSIONS4.items():
        if needs_panel and not has_panel:
            continue
        print(f"  running {vid}: {desc}", flush=True)
        runs[vid] = (desc, cfg, *run_version4(cfg, data, native))
    tb = data.tbill
    evals = {}
    for vid, (desc, cfg, res, *_rest) in runs.items():
        ev = evaluate(res, bench, tb)
        ev["crypto_era"] = _window_stats(res.nav, bench.nav, tb, *CRYPTO_ERA)
        evals[vid] = ev
    bench_ev = evaluate(bench, bench, tb)
    bench_ev["crypto_era"] = _window_stats(bench.nav, bench.nav, tb, *CRYPTO_ERA)
    ctx_ev = evaluate(ctx, bench, tb) if ctx is not None else None
    if ctx_ev:
        ctx_ev["crypto_era"] = _window_stats(ctx.nav, bench.nav, tb, *CRYPTO_ERA)
    n_trials = PRIOR_TRIALS + len(runs)
    trial_srs = [e["full"]["sharpe_daily"] for e in evals.values()]
    for e in list(evals.values()) + [bench_ev] + ([ctx_ev] if ctx_ev else []):
        e["dsr"] = metrics.deflated_sharpe(e["full"], n_trials, trial_srs)
    verdict = pass_table4(evals["F1"], bench_ev)
    others = {v: pass_table4(evals[v], bench_ev) for v in evals if v != "F1"}
    f1 = runs["F1"]
    corr = f1[6].loc[config.EVAL_START:].corr()
    crypto_weight = f1[3][[c for c in CRYPTO if c in f1[3].columns]].sum(axis=1).loc[CRYPTO_ERA[0]:]
    summary = _clean({
        "title": "Round 4 exam: match SPY with much smaller drops",
        "data": {"first": data.index[0].date().isoformat(), "last": data.index[-1].date().isoformat(),
                 "eval_start": config.EVAL_START, "fill": f1[2].fill, "notes": data.notes + f1[2].notes},
        "trials": {"prior": PRIOR_TRIALS, "round4": len(runs), "total": n_trials},
        "verdict_F1": verdict,
        "main_goal_met": all(r["pass"] for r in verdict if r["id"] != "Stretch"),
        "others": others,
        "versions": {vid: {"description": runs[vid][0], **evals[vid]} for vid in runs},
        "benchmark_SPY": bench_ev,
        "context_60_40": ctx_ev,
        "sleeve_correlation_F1": corr.round(3).to_dict(),
        "crypto_weight_F1": {"average": float(crypto_weight.mean()), "max": float(crypto_weight.max())},
        "configs": {vid: asdict(runs[vid][1]) for vid in runs},
        "hashes": {**file_hashes(Path(root)), **_r4_hashes(Path(root))},
    })
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=_json_default))
    navs = pd.DataFrame({vid: r[2].nav for vid, r in runs.items()})
    navs["SPY"] = bench.nav
    if ctx is not None:
        navs["60/40"] = ctx.nav
    navs.to_csv(out_dir / "nav.csv", float_format="%.6f")
    f1[3].loc[config.EVAL_START:].round(4).to_csv(out_dir / "F1_targets.csv")
    from .report4 import write_reports4

    write_reports4(summary, navs, out_dir)
    return summary


def _r4_hashes(root: Path) -> dict[str, str]:
    import hashlib

    files = [root / "quantfund" / "round4.py", root / "quantfund" / "report4.py",
             root / "research" / "r4" / "ROUND4_PREREGISTRATION.md"]
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files if p.exists()}


# ---------------------------------------------------------------- today's book


def todays_book4(data: PriceData, native: pd.DataFrame, cfg: Round4Config, equity: float) -> tuple[pd.DataFrame, dict]:
    sl = build_sleeves4(data, native, cfg)
    targets, scales, exante = build_targets(sl, data.close, cfg)
    w = targets.iloc[-1]
    w = w[w != 0]
    px = data.close.iloc[-1].copy()
    for sym in CRYPTO:  # crypto: size with the latest UTC close, which can be newer than the stock close
        if sym in native.columns and native[sym].notna().any():
            px[sym] = native[sym].dropna().iloc[-1]
    book = pd.DataFrame({"target_weight": w})
    book.index.name = "symbol"
    book["alpaca_symbol"] = [ALPACA_SYMBOL.get(s, s) for s in book.index]
    book["last_price"] = px.reindex(book.index)
    book["target_value"] = book["target_weight"] * equity
    is_crypto = book.index.isin(CRYPTO)
    qty = book["target_value"] / book["last_price"]
    book["target_qty"] = np.where(is_crypto, qty.round(6), np.trunc(qty))  # crypto trades in fractions
    info = {
        "as_of_stock_close": targets.index[-1].date().isoformat(),
        "crypto_as_of_utc_day": native.dropna(how="all").index[-1].date().isoformat(),
        "gross": float(book["target_weight"].abs().sum()),
        "sleeve_scales": {k: round(float(v), 3) for k, v in scales.iloc[-1].items()},
    }
    return book.round(4), info


# ---------------------------------------------------------------- command line


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantfund.round4")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("exam", "today"):
        sp = sub.add_parser(name)
        sp.add_argument("--cache", default="data/quantfund_cache")
        sp.add_argument("--offline", action="store_true")
        sp.add_argument("--end", default=SCORE_END if name == "exam" else None)
        sp.add_argument("--stock-panel")
        sp.add_argument("--out", default="research/r4/out")
        if name == "today":
            sp.add_argument("--version", default="F1", choices=list(VERSIONS4))
            sp.add_argument("--equity", type=float, default=100_000.0)
    args = p.parse_args(argv)
    from . import data as qdata

    d = load_yahoo(cache_dir=args.cache, end=args.end, offline=args.offline)
    native = load_crypto_native(args.cache, end=args.end, offline=args.offline)
    if args.stock_panel:
        d = qdata.add_stock_panel(d, qdata.load_stock_panel(args.stock_panel))
    d = add_crypto(d, native)
    for n in d.notes:
        print("  note:", n)
    root = Path(__file__).resolve().parent.parent
    if args.cmd == "exam":
        s = run_exam4(d, native, args.out, has_panel=bool(args.stock_panel), root=root)
        print()
        for r in s["verdict_F1"]:
            print(f"  {r['id']:<7} {'PASS' if r['pass'] else 'fail'}  {r['test']}: {r['result']}")
        print(f"\nReport: {Path(args.out) / 'report.html'}")
        return 0
    desc, cfg, needs_panel = VERSIONS4[args.version]
    if needs_panel and not args.stock_panel:
        sys.exit(f"{args.version} needs --stock-panel")
    book, info = todays_book4(d, native, cfg, args.equity)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"targets_{args.version}_{info['as_of_stock_close']}.csv"
    book.to_csv(path)
    print(f"{args.version}: {desc}")
    print(json.dumps(info, indent=2))
    print(book.to_string())
    print(f"\nSaved {path}. No orders were sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

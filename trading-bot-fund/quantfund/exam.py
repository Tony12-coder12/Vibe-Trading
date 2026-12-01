"""Round 3 exam: run every pre-registered version, score V1 against the pass criteria, write the report."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, metrics
from .backtest import RunResult, constant_targets, simulate
from .config import FundConfig
from .data import PriceData
from .portfolio import build_targets, sleeve_returns
from .sleeves import build_sleeves


@dataclass
class VersionRun:
    vid: str
    description: str
    cfg: FundConfig
    result: RunResult
    targets: pd.DataFrame
    scales: pd.DataFrame
    sleeve_returns: pd.DataFrame


def run_version(vid: str, description: str, cfg: FundConfig, data: PriceData) -> VersionRun:
    sl = build_sleeves(data, cfg)
    targets, scales, _ = build_targets(sl, data.close, cfg)
    res = simulate(targets, data, cfg)
    sr = pd.DataFrame({k: sleeve_returns(w, data.close) for k, w in sl.items()})
    return VersionRun(vid, description, cfg, res, targets, scales, sr)


def benchmark(data: PriceData, cfg: FundConfig = config.PRIMARY) -> RunResult:
    t = constant_targets({config.BENCHMARK: 1.0}, data.index)
    return simulate(t, data, cfg, cost_bps=0.0, band=0.0)


def sixty_forty(data: PriceData, cfg: FundConfig = config.PRIMARY) -> RunResult | None:
    if "IEF" not in data.close.columns:
        return None
    ief_ok = data.close["IEF"].notna()
    t = pd.DataFrame({"SPY": np.where(ief_ok, 0.6, 1.0), "IEF": np.where(ief_ok, 0.4, 0.0)}, index=data.index)
    return simulate(t, data, cfg)


def _window_stats(nav: pd.Series, bench: pd.Series, tbill: pd.Series, start=None, end=None) -> dict:
    n = metrics.slice_nav(nav, start, end)
    b = metrics.slice_nav(bench, start, end)
    return metrics.stats(n, tbill, b)


WINDOWS = {
    "full": (None, None),
    "2006-2009": ("2006-01-01", "2009-12-31"),
    "2010-2024": (config.STRETCH_START, config.STRETCH_END),
    "2025-": ("2025-01-01", None),
}


def evaluate(res: RunResult, bench: RunResult, tbill: pd.Series) -> dict:
    out = {w: _window_stats(res.nav, bench.nav, tbill, *se) for w, se in WINDOWS.items()}
    gaps = metrics.rolling_gaps(res.nav, bench.nav, 36)
    years = len(res.returns) / 252.0
    out["rolling36"] = {
        "windows": int(len(gaps)),
        "share_ahead": float((gaps > 0).mean()) if len(gaps) else float("nan"),
        "share_ahead_5": float((gaps >= 0.05).mean()) if len(gaps) else float("nan"),
        "worst_gap": float(gaps.min()) if len(gaps) else float("nan"),
    }
    out["trading"] = {
        "avg_gross": float(res.gross.iloc[1:].mean()),
        "max_gross": float(res.gross.max()),
        "turnover_per_year": float(res.turnover.sum() / years),
        "cost_per_year": float(res.costs.sum() / years),
        "financing_per_year": float(res.financing.sum() / years),
        "share_days_levered": float((res.net.iloc[1:] > 1.0 + 1e-9).mean()),
    }
    out["yearly"] = {int(k): float(v) for k, v in metrics.yearly(res.nav).items()}
    return out


def pass_table(ev: dict, bench_ev: dict) -> list[dict]:
    f, s = ev["full"], ev["2010-2024"]
    bf, bs = bench_ev["full"], bench_ev["2010-2024"]
    rows = [
        ("P1", "Full window: growth gap vs SPY >= +5.0 pts/yr", f"{f['gap'] * 100:+.1f} pts", f["gap"] >= 0.05),
        ("P2", "Full window: worst drop smaller than SPY's",
         f"{f['max_dd'] * 100:.1f}% vs {bf['max_dd'] * 100:.1f}%", f["max_dd"] > bf["max_dd"]),
        ("P3", "2010-2024: gap >= +5.0 pts/yr and worst drop smaller than SPY's",
         f"{s['gap'] * 100:+.1f} pts; {s['max_dd'] * 100:.1f}% vs {bs['max_dd'] * 100:.1f}%",
         s["gap"] >= 0.05 and s["max_dd"] > bs["max_dd"]),
        ("P4", "Ahead of SPY in >= 60% of rolling 36-month windows",
         f"{ev['rolling36']['share_ahead'] * 100:.0f}% of {ev['rolling36']['windows']}",
         ev["rolling36"]["share_ahead"] >= 0.60),
        ("P5", "Deflated Sharpe ratio >= 0.95",
         f"{ev['dsr']['dsr']:.2f} ({ev['dsr']['trials']} trials)", ev["dsr"]["dsr"] >= 0.95),
    ]
    return [{"id": a, "test": b, "result": c, "pass": bool(d)} for a, b, c, d in rows]


def file_hashes(root: Path) -> dict[str, str]:
    files = sorted((root / "quantfund").glob("*.py")) + [root / "research" / "r3" / "ROUND3_PREREGISTRATION.md"]
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files if p.exists()}


def run_exam(data: PriceData, out_dir: str | Path, has_panel: bool = False, root: str | Path = ".") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bench = benchmark(data)
    runs: dict[str, VersionRun] = {}
    for vid, (desc, cfg, needs_panel) in config.VERSIONS.items():
        if needs_panel and not has_panel:
            continue
        print(f"  running {vid}: {desc}", flush=True)
        runs[vid] = run_version(vid, desc, cfg, data)
    ctx = sixty_forty(data)

    tb = data.tbill
    evals = {vid: evaluate(r.result, bench, tb) for vid, r in runs.items()}
    bench_ev = evaluate(bench, bench, tb)
    ctx_ev = evaluate(ctx, bench, tb) if ctx is not None else None
    n_trials = config.PRIOR_TRIALS + len(runs)
    trial_srs = [e["full"]["sharpe_daily"] for e in evals.values()]
    for e in list(evals.values()) + [bench_ev] + ([ctx_ev] if ctx_ev else []):
        e["dsr"] = metrics.deflated_sharpe(e["full"], n_trials, trial_srs)

    verdict = pass_table(evals["V1"], bench_ev)
    dial = {v: pass_table(evals[v], bench_ev) for v in ("V2", "V3", "V4", "V5", "V6") if v in evals}
    corr = runs["V1"].sleeve_returns.loc[config.EVAL_START:].corr()

    summary = {
        "data": {
            "first": data.index[0].date().isoformat(),
            "last": data.index[-1].date().isoformat(),
            "eval_start": config.EVAL_START,
            "fill": runs["V1"].result.fill,
            "notes": data.notes + runs["V1"].result.notes,
        },
        "trials": {"prior": config.PRIOR_TRIALS, "round3": len(runs), "total": n_trials},
        "verdict_V1": verdict,
        "passes_all": all(r["pass"] for r in verdict),
        "dial": dial,
        "versions": {vid: {"description": r.description, **evals[vid]} for vid, r in runs.items()},
        "benchmark_SPY": bench_ev,
        "context_60_40": ctx_ev,
        "sleeve_correlation_V1": corr.round(3).to_dict(),
        "configs": {vid: asdict(r.cfg) for vid, r in runs.items()},
        "hashes": file_hashes(Path(root)),
    }
    summary = _clean(summary)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=_json_default))

    navs = pd.DataFrame({vid: r.result.nav for vid, r in runs.items()})
    navs["SPY"] = bench.nav
    if ctx is not None:
        navs["60/40"] = ctx.nav
    navs.to_csv(out_dir / "nav.csv", float_format="%.6f")
    runs["V1"].targets.loc[config.EVAL_START:].round(4).to_csv(out_dir / "V1_targets.csv")
    runs["V1"].scales.loc[config.EVAL_START:].round(4).to_csv(out_dir / "V1_sleeve_scales.csv")
    if runs["V1"].result.holdings is not None:
        runs["V1"].result.holdings.round(4).to_csv(out_dir / "V1_holdings.csv")

    from .report import write_reports

    write_reports(summary, navs, out_dir)
    return summary


def _clean(o):
    """Replace NaN/inf with None so summary.json is valid JSON."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return float(o) if math.isfinite(float(o)) else None
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    return o


def _json_default(o):
    if isinstance(o, (np.floating,)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, tuple):
        return list(o)
    return str(o)

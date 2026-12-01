"""Monthly forward review (rules: research/r4/FORWARD_PLAN.md).

Compares the F3 paper account with F3 simulated over the same days (tracking check), and scores the
F3-NT shadow (F3 without the trend sleeve) and SPY on forward data only.

  python -m quantfund.review [--start 2026-11-30] [--paper research/r4/paper]
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import pandas as pd

from .backtest import constant_targets, simulate
from .data import PriceData, load_yahoo
from .paper import KILL_DD
from .round4 import VERSIONS4, add_crypto, load_crypto_native, run_version4

PAPER_START = "2026-11-30"  # paper account started from cash at this close
F3 = VERSIONS4["F3"][1]
TRACKED = {"F3 simulated": F3, "F3-NT (shadow)": replace(F3, sleeves=("core", "rotation", "crypto"))}


def _since(nav: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    s = nav.dropna().loc[start:end]
    return s / s.iloc[0]


def _line(nav: pd.Series) -> dict:
    return {"return": float(nav.iloc[-1] - 1.0), "worst_drop": float((nav / nav.cummax() - 1.0).min()),
            "last": nav.index[-1].date().isoformat()}


def read_paper(paper_dir: Path) -> pd.Series:
    df = pd.read_csv(paper_dir / "equity.csv", parse_dates=["date"]).drop_duplicates("date", keep="last")
    return df.set_index("date")["equity"].sort_index()


def forward_review(data: PriceData, native: pd.DataFrame, paper: pd.Series, start: str = PAPER_START) -> dict:
    start_ts = pd.Timestamp(start)
    after = data.index[data.index > start_ts]
    if len(after) == 0 or len(paper) == 0:
        return {"status": "no forward data yet", "start": start}
    first = str(after[0].date())
    sims = {name: run_version4(replace(cfg, eval_start=first), data, native)[0] for name, cfg in TRACKED.items()}
    spy = simulate(constant_targets({"SPY": 1.0}, data.index), data, replace(F3, eval_start=first),
                   cost_bps=0.0, band=0.0)
    end = min(paper.index[-1], data.index[-1])
    lines = {"F3 paper": _line(_since(paper, start_ts, end))}
    for name, res in sims.items():
        lines[name] = _line(_since(res.nav, start_ts, end))
    lines["SPY"] = _line(_since(spy.nav, start_ts, end))
    gap = lines["F3 paper"]["return"] - lines["F3 simulated"]["return"]
    days = (end - start_ts).days
    tolerance = max(0.005, 0.01 * days / 91.25)
    sim_fin = float(sims["F3 simulated"].financing.loc[:end].sum())
    paper_dd_now = float(paper.iloc[-1] / paper.cummax().iloc[-1] - 1.0)
    flags = []
    if abs(gap) > tolerance:
        flags.append("TRACKING GAP")
    if paper_dd_now <= KILL_DD["F3"]:
        flags.append("KILL SWITCH")
    return {"status": "ok", "start": start, "as_of": end.date().isoformat(), "days": days, "lines": lines,
            "tracking_gap": gap, "tolerance": tolerance, "sim_financing": sim_fin,
            "paper_drawdown_now": paper_dd_now, "flags": flags,
            "paper_equity_start": float(paper.loc[:start_ts].iloc[-1]) if (paper.index <= start_ts).any() else None,
            "paper_equity_now": float(paper.loc[:end].iloc[-1])}


def report_markdown(r: dict) -> str:
    if r["status"] != "ok":
        return f"# Forward review\n\nNo forward data yet (paper start {r['start']}).\n"
    pct = lambda x: f"{x * 100:+.2f}%"  # noqa: E731
    rows = "\n".join(f"| {k} | {pct(v['return'])} | {v['worst_drop'] * 100:.2f}% |" for k, v in r["lines"].items())
    flags = ", ".join(r["flags"]) if r["flags"] else "none"
    return f"""# Forward review as of {r['as_of']}

Paper start: the {r['start']} close ({r['days']} days ago). Rules: research/r4/FORWARD_PLAN.md.

**Flags: {flags}**

| Line | Return since start | Worst drop since start |
|---|---|---|
{rows}

- Tracking (paper minus simulated F3): {r['tracking_gap'] * 100:+.2f} pts, tolerance +/-{r['tolerance'] * 100:.2f} pts.
- The simulation's interest over the period: {r['sim_financing'] * 100:+.2f}% of capital (negative = borrowing cost the paper account may not charge).
- Paper equity: ${r['paper_equity_now']:,.2f}, {r['paper_drawdown_now'] * 100:.1f}% from its high (kill switch at {KILL_DD['F3'] * 100:.1f}%).
- Next decisions: setup check at 3 months (early March 2027); goal check and F3 vs F3-NT at 12 months (early December 2027).
"""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantfund.review")
    p.add_argument("--start", default=PAPER_START)
    p.add_argument("--paper", default="research/r4/paper")
    p.add_argument("--cache", default="data/quantfund_cache")
    a = p.parse_args(argv)
    data = load_yahoo(cache_dir=a.cache)
    native = load_crypto_native(a.cache)
    data = add_crypto(data, native)
    r = forward_review(data, native, read_paper(Path(a.paper)), a.start)
    text = report_markdown(r)
    if r["status"] == "ok":
        (Path(a.paper) / f"review_{r['as_of']}.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Write REPORT.md and report.html from the exam summary."""
from __future__ import annotations

import html
import math
from pathlib import Path

import numpy as np
import pandas as pd


def _pct(x, digits=1, sign=False):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "n/a"
    return f"{x * 100:+.{digits}f}%" if sign else f"{x * 100:.{digits}f}%"


def _pts(x):
    return "n/a" if x is None else f"{x * 100:+.1f}"


def _num(x, digits=2):
    return "n/a" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{x:.{digits}f}"


def _version_rows(summary: dict) -> list[list[str]]:
    rows = []
    entries = [(vid, v["description"], v) for vid, v in summary["versions"].items()]
    entries.append(("SPY", "Benchmark: buy and hold", summary["benchmark_SPY"]))
    if summary.get("context_60_40"):
        entries.append(("60/40", "Context: 60% SPY / 40% IEF", summary["context_60_40"]))
    for vid, desc, e in entries:
        f, s = e["full"], e["2010-2024"]
        rows.append([
            vid, desc, _pct(f["cagr"]), _pts(f.get("gap")), _pct(f["vol"]), _num(f["sharpe"]),
            _pct(f["max_dd"]), _pts(s.get("gap")), _pct(s["max_dd"]),
            _pct(e["rolling36"]["share_ahead"], 0), _num(e["dsr"]["dsr"]),
        ])
    return rows


VERSION_HEAD = ["ID", "Version", "Growth/yr", "Gap vs SPY (pts)", "Vol", "Sharpe", "Worst drop",
                "2010-24 gap (pts)", "2010-24 worst drop", "36-mo windows ahead", "Deflated Sharpe"]


def _md_table(head: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def _trading_rows(summary: dict) -> list[list[str]]:
    rows = []
    for vid, v in summary["versions"].items():
        t = v["trading"]
        rows.append([vid, _num(t["avg_gross"]), _num(t["max_gross"]), _num(t["turnover_per_year"], 1),
                     _pct(t["cost_per_year"], 2), _pct(t["financing_per_year"], 2, sign=True),
                     _pct(t["share_days_levered"], 0)])
    return rows


TRADING_HEAD = ["ID", "Avg gross", "Max gross", "Turnover/yr (x capital)", "Costs/yr", "Interest/yr", "Days levered"]


def _yearly_rows(summary: dict, cols: list[str]) -> tuple[list[str], list[list[str]]]:
    series = {}
    for c in cols:
        if c == "SPY":
            series[c] = summary["benchmark_SPY"]["yearly"]
        elif c == "60/40":
            if summary.get("context_60_40"):
                series[c] = summary["context_60_40"]["yearly"]
        elif c in summary["versions"]:
            series[c] = summary["versions"][c]["yearly"]
    years = sorted({int(y) for s in series.values() for y in s})
    rows = []
    for y in years:
        rows.append([str(y)] + [_pct(series[c].get(str(y), series[c].get(y)), 1) for c in series])
    return ["Year"] + list(series), rows


def _sleeve_rows(summary: dict) -> list[list[str]]:
    v = summary["versions"]
    rows = []
    base = v["V1"]["full"]["sharpe"]
    pairs = [("core", "D1", "D5"), ("trend", "D2", "D6"), ("rotation", "D3", "D7"), ("dip", "D4", "D8")]
    for name, alone, without in pairs:
        if alone not in v or without not in v:
            continue
        a, w = v[alone]["full"], v[without]["full"]
        rows.append([name, _pct(a["cagr"]), _num(a["sharpe"]), _pct(a["max_dd"]), _num(w["sharpe"]),
                     _num(base - w["sharpe"], 2)])
    return rows


SLEEVE_HEAD = ["Sleeve", "Alone: growth/yr", "Alone: Sharpe", "Alone: worst drop",
               "V1 without it: Sharpe", "Sharpe it adds to V1"]


def _corr_rows(summary: dict) -> tuple[list[str], list[list[str]]]:
    corr = summary["sleeve_correlation_V1"]
    names = list(corr)
    return ["", *names], [[a] + [_num(corr[b][a]) for b in names] for a in names]


def write_markdown(summary: dict, out_dir: Path) -> str:
    d = summary["data"]
    verdict = summary["verdict_V1"]
    lines = [
        "# Round 3 exam: the bot as a quant fund",
        "",
        f"Data {d['first']} to {d['last']}, scored from {d['eval_start']}. Fills: next {d['fill']}. "
        f"Trials counted: {summary['trials']['total']} ({summary['trials']['prior']} before Round 3 + "
        f"{summary['trials']['round3']} in it).",
        "",
        "Data notes: " + "; ".join(d["notes"]) if d["notes"] else "",
        "",
        "## Verdict for V1 (the pre-registered primary)",
        "",
        _md_table(["#", "Test", "Result", "Pass"], [[r["id"], r["test"], r["result"], "yes" if r["pass"] else "no"]
                                                  for r in verdict]),
        "",
        f"**{'All five tests pass.' if summary['passes_all'] else 'V1 does not meet the +5 goal.'}**",
        "",
    ]
    for vid, table in summary["dial"].items():
        passed = [r["id"] for r in table if r["pass"]]
        lines.append(f"- {vid}: passes {', '.join(passed) if passed else 'none'} of P1-P5")
    lines += [
        "",
        "## All versions",
        "",
        _md_table(VERSION_HEAD, _version_rows(summary)),
        "",
        "Gap = yearly growth minus SPY's over the same dates, after costs and interest.",
        "",
        "## What each sleeve adds",
        "",
        _md_table(SLEEVE_HEAD, _sleeve_rows(summary)),
        "",
        "Correlation of the sleeves' daily returns (V1's raw sleeves, from the start of scoring):",
        "",
        _md_table(*_corr_rows(summary)),
        "",
        "## Trading",
        "",
        _md_table(TRADING_HEAD, _trading_rows(summary)),
        "",
        "## Year by year",
        "",
        _md_table(*_yearly_rows(summary, ["V1", "V2", "V3", "SPY", "60/40"])),
        "",
        "## Reproducibility",
        "",
        "SHA-256 of the code and pre-registration used for this run:",
        "",
    ]
    lines += [f"- `{k}` {v}" for k, v in summary["hashes"].items()]
    text = "\n".join(lines) + "\n"
    (out_dir / "REPORT.md").write_text(text, encoding="utf-8")
    return text


# ---------------------------------------------------------------- HTML


def _svg_chart(navs: pd.DataFrame, cols: list[str]) -> str:
    df = navs[[c for c in cols if c in navs.columns]].dropna(how="all")
    df = df.resample("W-FRI").last().dropna(how="all")
    df = df / df.iloc[0]
    W, H, L, R, T, B = 760, 340, 56, 120, 16, 30
    x0, x1 = df.index[0].value, df.index[-1].value
    lo, hi = np.log(df.min().min()), np.log(df.max().max())
    pad = (hi - lo) * 0.05 or 0.1
    lo, hi = lo - pad, hi + pad

    def X(ts):
        return L + (ts.value - x0) / (x1 - x0) * (W - L - R)

    def Y(v):
        return T + (hi - np.log(v)) / (hi - lo) * (H - T - B)

    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Growth of $1, log scale">']
    for m in (0.5, 1, 2, 3, 5, 10, 20):
        if lo <= np.log(m) <= hi:
            y = Y(m)
            parts.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}"/>'
                         f'<text x="{L - 6}" y="{y + 4:.1f}" text-anchor="end">${m:g}</text>')
    for yr in range(df.index[0].year + 1, df.index[-1].year + 1, 2):
        x = X(pd.Timestamp(f"{yr}-01-01"))
        parts.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{T}" y2="{H - B}"/>'
                     f'<text x="{x:.1f}" y="{H - 10}" text-anchor="middle">{yr}</text>')
    labels = []
    for k, c in enumerate(df.columns):
        s = df[c].dropna()
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in s.items())
        parts.append(f'<polyline class="s{k}" points="{pts}"/>')
        labels.append([Y(s.iloc[-1]) + 4, k, f"{html.escape(c)} ${s.iloc[-1]:.2f}", X(s.index[-1]) + 6])
    labels.sort()
    for i in range(1, len(labels)):  # keep end labels at least 13px apart
        labels[i][0] = max(labels[i][0], labels[i - 1][0] + 13)
    for y, k, text, x in labels:
        parts.append(f'<text class="lab s{k}" x="{x:.1f}" y="{y:.1f}">{text}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _html_table(head, rows) -> str:
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


CSS = """
:root{--bg:#f6f6f3;--fg:#17191a;--mut:#5d6468;--rule:#d8dbd7;--card:#fff;
--c0:#1f5f99;--c1:#8a5a12;--c2:#4a8a6d;--c3:#6b7276;--c4:#9b3d6e;--ok:#1d7a4b;--no:#b3443a}
@media (prefers-color-scheme:dark){:root{--bg:#111416;--fg:#e9ecea;--mut:#9ba4a8;--rule:#2b3236;--card:#171b1e;
--c0:#74a9dd;--c1:#e0aa55;--c2:#77c19c;--c3:#a3a9ad;--c4:#d98bb5;--ok:#5cc28d;--no:#e8877b}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 16px 60px;display:grid;gap:14px}
h1{font-size:1.9rem;margin:0}h2{font-size:1.3rem;margin:22px 0 0}p{margin:0;max-width:72ch}
.mut{color:var(--mut)}.tw{overflow-x:auto;border:1px solid var(--rule);background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:.88rem}th,td{padding:7px 10px;border-bottom:1px solid var(--rule);
text-align:left;white-space:nowrap}th{color:var(--mut);font-weight:600}
.verdict{padding:12px 14px;border:1px solid var(--rule);border-left:4px solid var(--no);background:var(--card)}
.verdict.pass{border-left-color:var(--ok)}
figure{margin:0;background:var(--card);border:1px solid var(--rule);padding:10px}svg{width:100%;height:auto}
svg text{font:11px ui-monospace,monospace;fill:var(--mut)}svg .grid{stroke:var(--rule)}
polyline{fill:none;stroke-width:1.8}.s0{stroke:var(--c0)}.s1{stroke:var(--c1)}.s2{stroke:var(--c2)}.s3{stroke:var(--c3)}
.s4{stroke:var(--c4)}text.lab{stroke:none}text.s0{fill:var(--c0)}text.s1{fill:var(--c1)}text.s2{fill:var(--c2)}
text.s3{fill:var(--c3)}text.s4{fill:var(--c4)}
"""


def write_html(summary: dict, navs: pd.DataFrame, out_dir: Path) -> None:
    d = summary["data"]
    ok = summary["passes_all"]
    verdict_rows = [[r["id"], r["test"], r["result"], "pass" if r["pass"] else "fail"] for r in summary["verdict_V1"]]
    chart_cols = [c for c in ("V1", "V3", "SPY", "60/40") if c in navs.columns]
    yh, yr = _yearly_rows(summary, ["V1", "V2", "V3", "SPY", "60/40"])
    ch, cr = _corr_rows(summary)
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Round 3 Fund Exam</title>
<style>{CSS}</style></head><body><main>
<h1>Round 3 exam: the bot as a quant fund</h1>
<p class="mut">Data {d['first']} to {d['last']}, scored from {d['eval_start']}. Fills at the next {d['fill']}.
{summary['trials']['total']} versions counted in all. {html.escape('; '.join(d['notes']))}</p>
<div class="verdict{' pass' if ok else ''}"><strong>{'V1 passes all five pre-registered tests.' if ok else 'V1 does not meet the +5 goal on all five tests.'}</strong></div>
{_html_table(['#', 'Test', 'Result', 'Verdict'], verdict_rows)}
<h2>Growth of $1</h2>
<figure>{_svg_chart(navs, chart_cols)}<figcaption class="mut">Log scale, weekly points. V3 is V1's rules at a 20% vol target.</figcaption></figure>
<h2>All versions</h2>
{_html_table(VERSION_HEAD, _version_rows(summary))}
<p class="mut">Gap = yearly growth minus SPY's over the same dates, after costs and interest.</p>
<h2>What each sleeve adds</h2>
{_html_table(SLEEVE_HEAD, _sleeve_rows(summary))}
<p class="mut">Correlation of the sleeves' daily returns:</p>
{_html_table(ch, cr)}
<h2>Trading</h2>
{_html_table(TRADING_HEAD, _trading_rows(summary))}
<h2>Year by year</h2>
{_html_table(yh, yr)}
</main></body></html>"""
    (out_dir / "report.html").write_text(doc, encoding="utf-8")


def write_reports(summary: dict, navs: pd.DataFrame, out_dir: Path) -> None:
    write_markdown(summary, out_dir)
    write_html(summary, navs, out_dir)

"""REPORT.md and report.html for Round 4."""
from __future__ import annotations

import html
from pathlib import Path

import pandas as pd

from .report import (CSS, TRADING_HEAD, VERSION_HEAD, _html_table, _md_table, _num, _pct, _pts, _svg_chart,
                     _trading_rows, _version_rows, _yearly_rows)

ERA_HEAD = ["ID", "Growth/yr", "Gap vs SPY (pts)", "Vol", "Sharpe", "Worst drop"]
ADD_HEAD = ["Question", "Compare", "Growth/yr", "Sharpe", "Worst drop", "2016-now growth/yr"]


def _era_rows(summary: dict) -> list[list[str]]:
    rows = []
    entries = [(vid, v) for vid, v in summary["versions"].items()] + [("SPY", summary["benchmark_SPY"])]
    if summary.get("context_60_40"):
        entries.append(("60/40", summary["context_60_40"]))
    for vid, e in entries:
        c = e["crypto_era"]
        rows.append([vid, _pct(c["cagr"]), _pts(c.get("gap")), _pct(c["vol"]), _num(c["sharpe"]), _pct(c["max_dd"])])
    return rows


def _adds_rows(summary: dict) -> list[list[str]]:
    v = summary["versions"]
    pairs = [
        ("Does crypto help?", "F1 with crypto", "F1"), ("", "F4 without crypto", "F4"),
        ("Does trend help?", "F5 without trend", "F5"),
        ("Does cheaper leverage help?", "F6 with margin instead", "F6"),
        ("Does leverage help at all?", "F7 without leverage", "F7"),
        ("Crypto trend on its own", "F8", "F8"),
    ]
    rows = []
    for q, label, vid in pairs:
        if vid in v:
            f, c = v[vid]["full"], v[vid]["crypto_era"]
            rows.append([q, label, _pct(f["cagr"]), _num(f["sharpe"]), _pct(f["max_dd"]), _pct(c["cagr"])])
    return rows


def _corr(summary: dict) -> tuple[list[str], list[list[str]]]:
    corr = summary["sleeve_correlation_F1"]
    names = list(corr)
    return ["", *names], [[a] + [_num(corr[b][a]) for b in names] for a in names]


def write_markdown4(summary: dict, out_dir: Path) -> str:
    d = summary["data"]
    lines = [
        f"# {summary['title']}",
        "",
        f"Data {d['first']} to {d['last']}, scored from {d['eval_start']}. Fills: next {d['fill']}. "
        f"Trials counted: {summary['trials']['total']} ({summary['trials']['prior']} before Round 4 + "
        f"{summary['trials']['round4']} in it).",
        "",
        "Data notes: " + "; ".join(d["notes"]),
        "",
        "## Verdict for F1 (the pre-registered primary)",
        "",
        _md_table(["#", "Test", "Result", "Pass"],
                  [[r["id"], r["test"], r["result"], "yes" if r["pass"] else "no"] for r in summary["verdict_F1"]]),
        "",
        f"**{'Main goal met on history (P1-P5).' if summary['main_goal_met'] else 'F1 does not meet the main goal on history.'}**"
        " History is only a screen here; forward paper trading is the exam.",
        "",
    ]
    for vid, table in summary["others"].items():
        passed = [r["id"] for r in table if r["pass"]]
        lines.append(f"- {vid}: passes {', '.join(passed) if passed else 'none'}")
    cw = summary["crypto_weight_F1"]
    lines += [
        "",
        "## All versions (Jan 2006 onward)",
        "",
        _md_table(VERSION_HEAD, _version_rows(summary)),
        "",
        "## Crypto era (Jan 2016 onward)",
        "",
        _md_table(ERA_HEAD, _era_rows(summary)),
        "",
        "## What each change adds",
        "",
        _md_table(ADD_HEAD, _adds_rows(summary)),
        "",
        f"F1's crypto holding since 2016: average {_pct(cw['average'])} of capital, peak {_pct(cw['max'])}.",
        "",
        "Correlation of F1's sleeves (daily returns):",
        "",
        _md_table(*_corr(summary)),
        "",
        "## Trading",
        "",
        _md_table(TRADING_HEAD, _trading_rows(summary)),
        "",
        "## Year by year",
        "",
        _md_table(*_yearly_rows(summary, ["F1", "F4", "F8", "SPY", "60/40"])),
        "",
        "## Reproducibility",
        "",
    ]
    lines += [f"- `{k}` {v}" for k, v in summary["hashes"].items()]
    text = "\n".join(lines) + "\n"
    (out_dir / "REPORT.md").write_text(text, encoding="utf-8")
    return text


def write_html4(summary: dict, navs: pd.DataFrame, out_dir: Path) -> None:
    d = summary["data"]
    ok = summary["main_goal_met"]
    vrows = [[r["id"], r["test"], r["result"], "pass" if r["pass"] else "fail"] for r in summary["verdict_F1"]]
    yh, yr = _yearly_rows(summary, ["F1", "F4", "F8", "SPY", "60/40"])
    ch, cr = _corr(summary)
    chart = _svg_chart(navs, [c for c in ("F1", "F4", "SPY", "60/40") if c in navs.columns])
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Round 4 Fund Exam</title>
<style>{CSS}</style></head><body><main>
<h1>{html.escape(summary['title'])}</h1>
<p class="mut">Data {d['first']} to {d['last']}, scored from {d['eval_start']}. Fills at the next {d['fill']}.
{summary['trials']['total']} versions counted in all. {html.escape('; '.join(d['notes']))}</p>
<div class="verdict{' pass' if ok else ''}"><strong>{'F1 meets the main goal on history.' if ok else 'F1 does not meet the main goal on history.'}</strong>
History is only a screen; forward paper trading is the exam.</div>
{_html_table(['#', 'Test', 'Result', 'Verdict'], vrows)}
<h2>Growth of $1</h2>
<figure>{chart}<figcaption class="mut">Log scale, weekly points. F4 is F1 without crypto.</figcaption></figure>
<h2>All versions (Jan 2006 onward)</h2>
{_html_table(VERSION_HEAD, _version_rows(summary))}
<h2>Crypto era (Jan 2016 onward)</h2>
{_html_table(ERA_HEAD, _era_rows(summary))}
<h2>What each change adds</h2>
{_html_table(ADD_HEAD, _adds_rows(summary))}
<p class="mut">Correlation of F1's sleeves:</p>
{_html_table(ch, cr)}
<h2>Trading</h2>
{_html_table(TRADING_HEAD, _trading_rows(summary))}
<h2>Year by year</h2>
{_html_table(yh, yr)}
</main></body></html>"""
    (out_dir / "report.html").write_text(doc, encoding="utf-8")


def write_reports4(summary: dict, navs: pd.DataFrame, out_dir: Path) -> None:
    write_markdown4(summary, out_dir)
    write_html4(summary, navs, out_dir)

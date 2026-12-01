"""Tests for the monthly forward review."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from quantfund.review import F3, forward_review, read_paper, report_markdown
from quantfund.round4 import add_crypto, run_version4
from quantfund.synthetic import make_market
from quantfund.tests.test_round4 import make_crypto

START = "2026-06-30"


@pytest.fixture(scope="module")
def market():
    native = make_crypto(end="2026-11-30")
    return add_crypto(make_market(end="2026-11-30"), native), native


def _paper_from_sim(d, native, bump=0.0):
    first = str(d.index[d.index > pd.Timestamp(START)][0].date())
    nav = run_version4(replace(F3, eval_start=first), d, native)[0].nav.loc[START:]
    eq = nav * 10_000.0
    eq.iloc[-1] *= 1.0 + bump
    return eq


def test_tracking_matches_simulation(market):
    d, native = market
    r = forward_review(d, native, _paper_from_sim(d, native), START)
    assert r["status"] == "ok" and r["tracking_gap"] == pytest.approx(0.0, abs=1e-9)
    assert "TRACKING GAP" not in r["flags"]
    assert set(r["lines"]) == {"F3 paper", "F3 simulated", "F3-NT (shadow)", "SPY"}
    assert "Forward review as of" in report_markdown(r)


def test_tracking_gap_flag(market):
    d, native = market
    r = forward_review(d, native, _paper_from_sim(d, native, bump=0.05), START)
    assert "TRACKING GAP" in r["flags"] and r["tracking_gap"] > r["tolerance"]


def test_kill_switch_flag(market):
    d, native = market
    paper = _paper_from_sim(d, native)
    paper.iloc[-1] = paper.max() * 0.70
    assert "KILL SWITCH" in forward_review(d, native, paper, START)["flags"]


def test_no_forward_data_yet(market, tmp_path):
    d, native = market
    (tmp_path / "equity.csv").write_text("date,equity,drawdown,orders_sent,order_errors,kill_switch\n2026-11-30,10000,0,3,0,0\n")
    r = forward_review(d, native, read_paper(tmp_path), "2026-11-30")
    assert r["status"] == "no forward data yet"

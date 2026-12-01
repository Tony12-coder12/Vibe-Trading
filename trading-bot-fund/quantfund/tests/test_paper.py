"""Tests for the paper trader, run against a fake Alpaca account (no network)."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from quantfund.paper import Alpaca, drawdown_from_history, parse_key_file, plan_orders, run
from quantfund.round4 import add_crypto
from quantfund.synthetic import make_market
from quantfund.tests.test_round4 import make_crypto


class FakeAlpaca:
    def __init__(self, equity=100_000.0, positions=None, history=None):
        self.equity = equity
        self._positions = positions or []
        self._history = history or {"equity": [equity]}
        self.sent = []
        self.cancelled = 0

    def account(self):
        return {"equity": str(self.equity), "cash": str(self.equity), "trading_blocked": False}

    def positions(self):
        return self._positions

    def history(self):
        return self._history

    def cancel_all(self):
        self.cancelled += 1

    def submit(self, symbol, qty, side, crypto):
        self.sent.append((symbol, qty, side, crypto))
        return {"id": f"o{len(self.sent)}", "status": "accepted"}


def _book(rows):
    b = pd.DataFrame(rows, columns=["symbol", "target_weight", "last_price"]).set_index("symbol")
    return b


def test_parse_key_file_formats():
    assert parse_key_file("APCA_API_KEY_ID=abc\nAPCA_API_SECRET_KEY=xyz\n") == ("abc", "xyz")
    assert parse_key_file("# paper\nkey: abc\nsecret: xyz\n") == ("abc", "xyz")
    assert parse_key_file("abc\nxyz\n") == ("abc", "xyz")
    assert parse_key_file("ALPACA_API_KEY='abc'\nALPACA_API_SECRET=\"xyz\"\nBASE_URL=https://paper-api.alpaca.markets") == ("abc", "xyz")
    assert parse_key_file("only-one-line") is None


def test_only_paper_endpoint():
    with pytest.raises(ValueError):
        Alpaca("k", "s", base="https://api.alpaca.markets")


def test_plan_orders_band_sells_first_and_crypto_fractions():
    book = _book([("SPY", 0.70, 700.0), ("UUP", 0.66, 29.83), ("BTC-USD", 0.05, 60_000.0)])
    positions = [
        {"symbol": "SPY", "qty": "97", "market_value": "67900", "current_price": "700"},  # 67.9% vs 70%: inside band
        {"symbol": "QQQ", "qty": "10", "market_value": "5000", "current_price": "500"},  # not a target: exit
    ]
    orders = plan_orders(book, positions, 100_000.0, band=0.02, band_rel=0.10)
    assert [(o["symbol"], o["side"]) for o in orders] == [("QQQ", "sell"), ("BTC/USD", "buy"), ("UUP", "buy")]
    assert orders[0]["qty"] == 10
    assert orders[1]["qty"] == pytest.approx(0.083333, abs=1e-6)  # fractional crypto, rounded down
    assert orders[2]["qty"] == 2212  # whole ETF shares


def test_drawdown_from_history():
    assert drawdown_from_history({"equity": [100_000, 120_000, None, 90_000]}, 90_000) == pytest.approx(-0.25)
    assert drawdown_from_history(None, 50_000) == 0.0


@pytest.fixture(scope="module")
def market():
    native = make_crypto(end="2026-11-30")
    return add_crypto(make_market(end="2026-11-30"), native), native


def test_run_sends_orders_and_logs(tmp_path, market):
    d, native = market
    api = FakeAlpaca()
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native)
    assert api.cancelled == 1 and len(api.sent) == len(log["orders_planned"]) > 0
    assert not log["kill_switch"] and not log["order_errors"]
    saved = json.loads((tmp_path / f"{log['as_of_stock_close']}.json").read_text())
    assert saved["equity"] == 100_000.0
    run(api, "F3", tmp_path, cache="unused", data=d, native=native)  # same day again: one equity row, not two
    rows = (tmp_path / "equity.csv").read_text().strip().splitlines()
    assert len(rows) == 2


def test_dry_run_sends_nothing(tmp_path, market):
    d, native = market
    api = FakeAlpaca()
    log = run(api, "F3", tmp_path, cache="unused", dry_run=True, data=d, native=native)
    assert api.sent == [] and api.cancelled == 0 and log["orders_planned"]
    assert not (tmp_path / "equity.csv").exists()


def test_kill_switch_blocks_orders(tmp_path, market):
    d, native = market
    api = FakeAlpaca(equity=70_000.0, history={"equity": [100_000.0, 85_000.0, 70_000.0]})
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native)
    assert log["kill_switch"] and api.sent == [] and log["orders_planned"] == []


def test_proxy_mode_reads_key_id_only(monkeypatch):
    from quantfund.paper import load_keys

    monkeypatch.setenv("APCA_API_KEY_ID", " PKTEST123 ")
    assert load_keys("proxy") == ("PKTEST123", "set-by-proxy")  # the secret never comes from the environment
    monkeypatch.delenv("APCA_API_KEY_ID")
    assert load_keys("proxy") == ("set-by-proxy", "set-by-proxy")

"""Tests for the paper trader, run against a fake Alpaca account (no network)."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from quantfund.paper import Alpaca, drawdown_from_history, parse_key_file, plan_orders, run
from quantfund.round4 import add_crypto
from quantfund.synthetic import make_market
from quantfund.tests.test_round4 import make_crypto


NOW = pd.Timestamp("2026-12-01 05:07", tz="America/New_York")  # before the open: session = Nov 30


class FakeAlpaca:
    def __init__(self, equity=100_000.0, positions=None, history=None, last_equity=None, bp=None, nmbp=None):
        self.equity = equity
        self.last_equity = equity if last_equity is None else last_equity
        self._positions = positions or []
        self._history = history or {"equity": [self.last_equity]}
        self.bp = 2 * equity if bp is None else bp
        self.nmbp = equity if nmbp is None else nmbp
        self.sent = []
        self.closed = []
        self.cancelled = 0

    def account(self):
        return {"equity": str(self.equity), "last_equity": str(self.last_equity), "cash": str(self.equity),
                "buying_power": str(self.bp), "non_marginable_buying_power": str(self.nmbp),
                "trading_blocked": False}

    def close_position(self, symbol):
        self.closed.append(symbol)
        return {"id": f"c{len(self.closed)}", "status": "accepted"}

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
    # a high that has left Alpaca's one-year window still counts through our own log
    assert drawdown_from_history({"equity": [90_000]}, 90_000, logged=[150_000.0]) == pytest.approx(-0.4)


@pytest.fixture(scope="module")
def market():
    native = make_crypto(end="2026-11-30")
    return add_crypto(make_market(end="2026-11-30"), native), native


def test_run_sends_orders_and_logs(tmp_path, market):
    d, native = market
    api = FakeAlpaca()
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    assert api.cancelled == 1 and len(api.sent) == len(log["orders_planned"]) > 0
    assert not log["kill_switch"] and not log["order_errors"]
    saved = json.loads((tmp_path / f"{log['session']}.json").read_text())
    assert saved["equity"] == 100_000.0
    run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)  # same session again: one row
    rows = (tmp_path / "equity.csv").read_text().strip().splitlines()
    assert len(rows) == 2


def test_dry_run_sends_nothing(tmp_path, market):
    d, native = market
    api = FakeAlpaca()
    log = run(api, "F3", tmp_path, cache="unused", dry_run=True, data=d, native=native, now=NOW)
    assert api.sent == [] and api.cancelled == 0 and log["orders_planned"]
    assert not (tmp_path / "equity.csv").exists()


def test_kill_switch_blocks_orders_and_latches(tmp_path, market):
    d, native = market
    api = FakeAlpaca(equity=70_000.0, history={"equity": [100_000.0, 85_000.0, 70_000.0]})
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    assert log["kill_switch"] and api.sent == [] and log["orders_planned"] == []
    assert api.cancelled == 1 and (tmp_path / "KILL_SWITCH_ON").exists()  # queued orders cancelled, latch set
    calm = FakeAlpaca(equity=95_000.0, history={"equity": [100_000.0, 95_000.0]})  # recovered above the limit
    again = run(calm, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    assert again["kill_switch"] and calm.sent == []  # still off until a person deletes the file
    (tmp_path / "KILL_SWITCH_ON").unlink()
    resumed = run(calm, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    assert not resumed["kill_switch"] and calm.sent


def test_stale_data_trades_nothing_and_logs_the_session(tmp_path, market):
    d, native = market  # synthetic data ends Nov 30
    api = FakeAlpaca()
    later = pd.Timestamp("2026-12-03 05:07", tz="America/New_York")  # expects the Dec 2 close
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=later)
    assert log["session"] == "2026-12-02" and log["stale_data"] and api.sent == [] and api.cancelled == 0
    assert (tmp_path / "2026-12-02.json").exists() and not (tmp_path / "2026-11-30.json").exists()
    row = pd.read_csv(tmp_path / "equity.csv").iloc[-1]
    assert row["date"] == "2026-12-02" and row["stale_data"] == 1
    from quantfund.paper import summarize
    assert summarize(log).startswith("STALE DATA")


def test_rerun_keeps_first_log(tmp_path, market):
    d, native = market
    api = FakeAlpaca()
    run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    names = {p.name for p in tmp_path.glob("2026-11-30*.json")}
    assert "2026-11-30.json" in names and any(n.startswith("2026-11-30-rerun-") for n in names) and len(names) == 2


def test_close_equity_uses_last_equity_before_the_open():
    from quantfund.paper import close_equity

    acct = {"equity": "9960.42", "last_equity": "10054.08"}
    session = pd.Timestamp("2026-12-18")
    assert close_equity(acct, session, pd.Timestamp("2026-12-19 05:07", tz="America/New_York")) == 10054.08
    assert close_equity(acct, session, pd.Timestamp("2026-12-18 16:40", tz="America/New_York")) == 9960.42


def test_fit_buying_power_caps_crypto_and_scales_etfs():
    from quantfund.paper import fit_buying_power

    orders = [{"symbol": "QQQ", "side": "sell", "crypto": False, "qty": 5, "price": 500.0},
              {"symbol": "BTC/USD", "side": "buy", "crypto": True, "qty": 0.05, "price": 60_000.0},
              {"symbol": "SPY", "side": "buy", "crypto": False, "qty": 10, "price": 700.0}]
    acct = {"buying_power": "5000", "non_marginable_buying_power": "1000"}
    out, notes = fit_buying_power(orders, acct)
    btc = next(o for o in out if o["symbol"] == "BTC/USD")
    assert btc["qty"] * btc["price"] <= 950.0 + 1e-6  # capped at 95% of the crypto cash
    spy = next(o for o in out if o["symbol"] == "SPY")
    assert spy["qty"] * 700.0 <= 0.95 * 5000 - 2 * btc["qty"] * btc["price"] + 1e-6
    assert out[0]["symbol"] == "QQQ" and out[0]["qty"] == 5 and len(notes) == 2
    untouched, none = fit_buying_power(orders, {"buying_power": "1e9", "non_marginable_buying_power": "1e9"})
    assert untouched == orders and none == []


def test_crypto_exit_closes_position_and_partial_sell_rounds_down():
    book = _book([("SPY", 0.50, 700.0), ("ETH-USD", 0.01, 3000.0)])
    positions = [{"symbol": "BTCUSD", "qty": "0.083333339", "market_value": "5000", "current_price": "60000"},
                 {"symbol": "ETHUSD", "qty": "1.234567891", "market_value": "3703.70", "current_price": "3000"},
                 {"symbol": "SPY", "qty": "71", "market_value": "49700", "current_price": "700"}]
    orders = {o["ours"]: o for o in plan_orders(book, positions, 100_000.0, band=0.02, band_rel=0.10)}
    assert orders["BTC-USD"]["close_all"] and orders["BTC-USD"]["position_symbol"] == "BTCUSD"
    eth = orders["ETH-USD"]
    assert eth["side"] == "sell" and eth["qty"] <= 1.234567891 - 0.333333 + 1e-9
    assert round(eth["qty"], 6) == eth["qty"]  # six decimals, rounded down, never above the holding


def test_run_closes_crypto_with_close_position(tmp_path, market):
    d, native = market
    api = FakeAlpaca(positions=[{"symbol": "BTCUSD", "qty": "0.5", "market_value": "30000", "current_price": "60000"}])
    log = run(api, "F3", tmp_path, cache="unused", data=d, native=native, now=NOW)
    if "BTC-USD" not in {t["symbol"] for t in log["targets"]}:  # F3 holds no BTC that day: must exit cleanly
        assert api.closed == ["BTCUSD"] and not any(s[0] == "BTC/USD" for s in api.sent)


def test_proxy_mode_reads_key_id_only(monkeypatch):
    from quantfund.paper import load_keys

    monkeypatch.setenv("APCA_API_KEY_ID", " PKTEST123 ")
    assert load_keys("proxy") == ("PKTEST123", "set-by-proxy")  # the secret never comes from the environment
    monkeypatch.delenv("APCA_API_KEY_ID")
    assert load_keys("proxy") == ("set-by-proxy", "set-by-proxy")

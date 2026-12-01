"""Paper trading for Round 4 on an Alpaca **paper** account (never live).

  python -m quantfund.paper run    [--version F3] [--dry-run] [--keys auto|proxy|FILE]
  python -m quantfund.paper status [--keys ...]

Each run, after the stock close:
  1. builds the version's target book from the latest closes (same code as the backtest);
  2. checks the kill switch: no orders if the account is further below its high than the version's
     worst historical drop;
  3. trades only what's outside the no-trade band (2% of capital and 10% of the target): sells first,
     then crypto buys, then ETF buys. ETF market orders queue for the next open; crypto fills now;
  4. writes a log to research/r4/paper/<date>.json and appends research/r4/paper/equity.csv.

Keys are never printed or logged. "--keys proxy" (cloud): the key ID comes from the APCA_API_KEY_ID
environment variable and the network proxy adds the stored secret key; "auto" reads environment
variables or alpaca_keys.txt.
The account must be used only by this fund: the runner treats every position in it as its own.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .data import load_yahoo
from .round4 import ALPACA_SYMBOL, CRYPTO, VERSIONS4, add_crypto, load_crypto_native, todays_book4

PAPER_URL = "https://paper-api.alpaca.markets"
# kill switch = the version's worst historical drop in the Round 4 exam (research/r4/out/summary.json)
KILL_DD = {"F1": -0.236, "F2": -0.205, "F3": -0.259, "F4": -0.236, "F5": -0.275, "F6": -0.239, "F7": -0.149}
OURS = {v.replace("/", ""): k for k, v in ALPACA_SYMBOL.items()} | {v: k for k, v in ALPACA_SYMBOL.items()}


class AlpacaError(RuntimeError):
    pass


class Alpaca:
    """Minimal Alpaca Trading API client (paper endpoint only)."""

    def __init__(self, key_id: str, secret: str, base: str = PAPER_URL):
        if "paper-api" not in base:
            raise ValueError("this runner only trades paper accounts")
        self._headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret,
                         "Content-Type": "application/json", "Accept": "application/json"}
        self.base = base.rstrip("/")

    def _req(self, method: str, path: str, body: dict | None = None, params: dict | None = None):
        url = self.base + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self._headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            msg = exc.read().decode(errors="replace")[:300]
            raise AlpacaError(f"{method} {path} -> HTTP {exc.code}: {msg}") from None
        return json.loads(raw) if raw else None

    def account(self) -> dict:
        return self._req("GET", "/v2/account")

    def positions(self) -> list[dict]:
        return self._req("GET", "/v2/positions")

    def history(self) -> dict:
        return self._req("GET", "/v2/account/portfolio/history", params={"period": "1A", "timeframe": "1D"})

    def cancel_all(self):
        return self._req("DELETE", "/v2/orders")

    def submit(self, symbol: str, qty: float, side: str, crypto: bool) -> dict:
        body = {"symbol": symbol, "qty": f"{qty:.6f}".rstrip("0").rstrip(".") if crypto else str(int(qty)),
                "side": side, "type": "market", "time_in_force": "gtc" if crypto else "day"}
        return self._req("POST", "/v2/orders", body=body)


# ---------------------------------------------------------------- keys


def load_keys(mode: str = "auto", root: Path = Path(".")) -> tuple[str, str]:
    """Return (key_id, secret). Never print the result."""
    if mode == "proxy":
        # The cloud proxy adds the secret header; the key ID (not secret) comes from an environment variable.
        return os.environ.get("APCA_API_KEY_ID", "set-by-proxy").strip(), "set-by-proxy"
    env_id = os.environ.get("APCA_API_KEY_ID") or os.environ.get("ALPACA_KEY_ID") or os.environ.get("ALPACA_API_KEY")
    env_sec = os.environ.get("APCA_API_SECRET_KEY") or os.environ.get("ALPACA_SECRET_KEY") or os.environ.get("ALPACA_API_SECRET")
    if mode == "auto" and env_id and env_sec:
        return env_id, env_sec
    files = [Path(mode)] if mode not in ("auto", "proxy") else [root / n for n in ("alpaca_keys.txt", ".env", ".env.txt", "env.txt")]
    for f in files:
        if f.exists():
            keys = parse_key_file(f.read_text(encoding="utf-8", errors="replace"))
            if keys:
                return keys
    raise SystemExit("No Alpaca paper keys found (environment variables, alpaca_keys.txt, .env, or --keys proxy).")


def parse_key_file(text: str) -> tuple[str, str] | None:
    """Understands NAME=VALUE / NAME: VALUE lines (names containing KEY+ID and SECRET) or two bare lines."""
    kv = {}
    bare = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", ":"):
            if sep in line:
                k, v = line.split(sep, 1)
                kv[k.strip().upper()] = v.strip().strip('"').strip("'")
                break
        else:
            bare.append(line)
    kid = next((v for k, v in kv.items() if "SECRET" not in k and "KEY" in k), None)
    sec = next((v for k, v in kv.items() if "SECRET" in k), None)
    if kid and sec:
        return kid, sec
    if len(bare) >= 2:
        return bare[0], bare[1]
    return None


# ---------------------------------------------------------------- planning


def ours(symbol: str) -> str:
    return OURS.get(symbol, symbol)


def plan_orders(book: pd.DataFrame, positions: list[dict], equity: float, band: float, band_rel: float) -> list[dict]:
    """Orders that move the account to the target book, skipping moves inside the no-trade band."""
    cur_qty = {ours(p["symbol"]): float(p["qty"]) for p in positions}
    cur_val = {ours(p["symbol"]): float(p["market_value"]) for p in positions}
    price = {s: float(book.loc[s, "last_price"]) for s in book.index}
    for p in positions:
        price.setdefault(ours(p["symbol"]), float(p["current_price"]))
    orders = []
    for sym in sorted(set(book.index) | set(cur_qty)):
        tw = float(book.loc[sym, "target_weight"]) if sym in book.index else 0.0
        cw = cur_val.get(sym, 0.0) / equity
        tol = max(band, band_rel * abs(tw))
        exit_all = tw == 0.0 and cur_qty.get(sym, 0.0) != 0.0
        if abs(tw - cw) <= tol and not exit_all:
            continue
        crypto = sym in CRYPTO
        raw = tw * equity / price[sym]
        target = math.floor(raw * 1e6) / 1e6 if crypto else math.trunc(raw)
        delta = target - cur_qty.get(sym, 0.0)
        if exit_all:
            delta = -cur_qty[sym]
        if (crypto and abs(delta) * price[sym] < 1.0) or (not crypto and abs(delta) < 1):
            continue
        orders.append({"symbol": ALPACA_SYMBOL.get(sym, sym), "ours": sym, "crypto": crypto,
                       "side": "buy" if delta > 0 else "sell", "qty": abs(delta),
                       "target_weight": round(tw, 4), "current_weight": round(cw, 4)})
    rank = {("sell", True): 0, ("sell", False): 0, ("buy", True): 1, ("buy", False): 2}
    return sorted(orders, key=lambda o: rank[(o["side"], o["crypto"])])


def drawdown_from_history(hist: dict | None, equity: float) -> float:
    vals = [v for v in (hist or {}).get("equity") or [] if v]
    hwm = max(vals + [equity])
    return equity / hwm - 1.0 if hwm > 0 else 0.0


# ---------------------------------------------------------------- run


def run(api, version: str, out_dir: Path, cache: str, dry_run: bool = False, data=None, native=None) -> dict:
    desc, cfg, needs_panel = VERSIONS4[version]
    if needs_panel:
        raise SystemExit(f"{version} needs the stock panel; paper trading supports ETF/crypto versions only")
    if data is None:
        data = load_yahoo(cache_dir=cache)
        native = load_crypto_native(cache)
        data = add_crypto(data, native)
    acct = api.account()
    if acct.get("trading_blocked") or acct.get("account_blocked"):
        raise AlpacaError("Alpaca says this account is blocked from trading")
    equity = float(acct["equity"])
    book, info = todays_book4(data, native, cfg, equity)
    dd = drawdown_from_history(api.history(), equity)
    kill = dd <= KILL_DD.get(version, -0.259)
    positions = api.positions()
    orders = [] if kill else plan_orders(book, positions, equity, cfg.band, cfg.band_rel)
    sent, errors = [], []
    if not dry_run and not kill:
        api.cancel_all()
        for o in orders:
            try:
                r = api.submit(o["symbol"], o["qty"], o["side"], o["crypto"])
                sent.append({**o, "id": r.get("id"), "status": r.get("status")})
            except AlpacaError as exc:
                errors.append({**o, "error": str(exc)})
    today = info["as_of_stock_close"]
    log = {
        "version": version, "description": desc, "as_of_stock_close": today,
        "crypto_as_of_utc_day": info["crypto_as_of_utc_day"], "run_at_utc": pd.Timestamp.now("UTC").isoformat(),
        "dry_run": dry_run, "equity": equity, "cash": float(acct.get("cash", "nan")),
        "drawdown_from_high": round(dd, 4), "kill_switch": kill, "kill_level": KILL_DD.get(version, -0.259),
        "targets": book.reset_index().to_dict(orient="records"),
        "positions_before": [{"symbol": ours(p["symbol"]), "qty": float(p["qty"]),
                              "market_value": float(p["market_value"])} for p in positions],
        "orders_planned": orders, "orders_sent": sent, "order_errors": errors,
        "sleeve_scales": info["sleeve_scales"],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{today}{'-dry' if dry_run else ''}.json").write_text(json.dumps(log, indent=2, default=str))
    if not dry_run:
        eq = out_dir / "equity.csv"
        line = f"{today},{equity:.2f},{dd:.4f},{len(sent)},{len(errors)},{int(kill)}\n"
        if not eq.exists():
            eq.write_text("date,equity,drawdown,orders_sent,order_errors,kill_switch\n")
        lines = [ln for ln in eq.read_text().splitlines(keepends=True) if not ln.startswith(today + ",")]
        eq.write_text("".join(lines) + line)
    return log


def summarize(log: dict) -> str:
    out = [f"{log['version']} paper run for the {log['as_of_stock_close']} close"
           f"{' (DRY RUN: nothing sent)' if log['dry_run'] else ''}",
           f"  equity ${log['equity']:,.2f}, {log['drawdown_from_high'] * 100:.1f}% from its high "
           f"(kill switch at {log['kill_level'] * 100:.1f}%)"]
    if log["kill_switch"]:
        out.append("  KILL SWITCH: drop past the backtest's worst. No orders sent; review before resuming.")
    out.append("  targets: " + ", ".join(f"{t['symbol']} {t['target_weight'] * 100:.1f}%" for t in log["targets"]))
    for o in log["orders_planned"]:
        out.append(f"  {o['side']:<4} {o['qty']:g} {o['symbol']}  ({o['current_weight'] * 100:.1f}% -> {o['target_weight'] * 100:.1f}%)")
    if not log["orders_planned"]:
        out.append("  no trades needed (everything inside the no-trade band)")
    for e in log["order_errors"]:
        out.append(f"  ERROR {e['symbol']}: {e['error']}")
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantfund.paper")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "status"):
        sp = sub.add_parser(name)
        sp.add_argument("--keys", default="auto", help="auto | proxy | path to a key file")
        sp.add_argument("--base-url", default=PAPER_URL)
        if name == "run":
            sp.add_argument("--version", default="F3", choices=[v for v in VERSIONS4 if v not in ("F8", "F9")])
            sp.add_argument("--dry-run", action="store_true")
            sp.add_argument("--cache", default="data/quantfund_cache")
            sp.add_argument("--out", default="research/r4/paper")
    args = p.parse_args(argv)
    api = Alpaca(*load_keys(args.keys), base=args.base_url)
    if args.cmd == "status":
        acct = api.account()
        dd = drawdown_from_history(api.history(), float(acct["equity"]))
        print(f"equity ${float(acct['equity']):,.2f}  cash ${float(acct['cash']):,.2f}  {dd * 100:.1f}% from high")
        for pos in api.positions():
            print(f"  {ours(pos['symbol']):<8} qty {float(pos['qty']):g}  value ${float(pos['market_value']):,.2f}")
        return 0
    log = run(api, args.version, Path(args.out), args.cache, dry_run=args.dry_run)
    print(summarize(log))
    return 1 if log["order_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

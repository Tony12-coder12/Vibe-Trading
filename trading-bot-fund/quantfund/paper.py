"""Paper trading for Round 4 on an Alpaca **paper** account (never live).

  python -m quantfund.paper run    [--version F3] [--dry-run] [--keys auto|proxy|FILE]
  python -m quantfund.paper status [--keys ...]

Each run (scheduled before the open, for the previous session's close):
  1. works out which NYSE session it should have data for, and refuses to trade on stale data
     (Yahoo missing that close, or crypto missing the UTC day before it);
  2. builds the version's target book from that close (same code as the backtest);
  3. kill switch: measures the account's close-to-close drop from its high (Alpaca's last_equity, not
     the pre-market equity). Past the version's worst historical drop it cancels open orders, writes
     KILL_SWITCH_ON and trades nothing until a person deletes that file;
  4. trades only what's outside the no-trade band (2% of capital and 10% of the target): sells first,
     then crypto buys (capped at the cash Alpaca allows for crypto), then ETF buys (scaled to fit the
     buying power left before the sells fill). ETF market orders queue for the open; crypto fills now.
     Crypto exits close the whole position, so rounding can't leave dust or oversell;
  5. logs to research/r4/paper/<session>.json (a rerun gets its own file) and keeps one row per
     session in research/r4/paper/equity.csv.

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

from .calendar import last_finished_session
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

    def close_position(self, symbol: str) -> dict:
        return self._req("DELETE", f"/v2/positions/{urllib.parse.quote(symbol, safe='')}")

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


def _floor(x: float, places: int = 6) -> float:
    return math.floor(x * 10 ** places + 1e-9) / 10 ** places


def plan_orders(book: pd.DataFrame, positions: list[dict], equity: float, band: float, band_rel: float) -> list[dict]:
    """Orders that move the account to the target book, skipping moves inside the no-trade band."""
    cur_qty = {ours(p["symbol"]): float(p["qty"]) for p in positions}
    cur_val = {ours(p["symbol"]): float(p["market_value"]) for p in positions}
    raw_sym = {ours(p["symbol"]): p["symbol"] for p in positions}
    price = {s: float(book.loc[s, "last_price"]) for s in book.index}
    for p in positions:
        price.setdefault(ours(p["symbol"]), float(p["current_price"]))
    orders = []
    for sym in sorted(set(book.index) | set(cur_qty)):
        tw = float(book.loc[sym, "target_weight"]) if sym in book.index else 0.0
        cw = cur_val.get(sym, 0.0) / equity
        tol = max(band, band_rel * abs(tw))
        held = cur_qty.get(sym, 0.0)
        exit_all = tw == 0.0 and held != 0.0
        if abs(tw - cw) <= tol and not exit_all:
            continue
        crypto = sym in CRYPTO
        raw = tw * equity / price[sym]
        target = _floor(raw) if crypto else math.trunc(raw)
        delta = -held if exit_all else target - held
        if crypto and delta < 0 and not exit_all:
            delta = -_floor(-delta)  # never sell more than is held because of rounding
        if not exit_all and ((crypto and abs(delta) * price[sym] < 1.0) or (not crypto and abs(delta) < 1)):
            continue
        orders.append({"symbol": ALPACA_SYMBOL.get(sym, sym), "ours": sym, "crypto": crypto,
                       "side": "buy" if delta > 0 else "sell", "qty": abs(delta), "price": price[sym],
                       "close_all": bool(exit_all and crypto), "position_symbol": raw_sym.get(sym),
                       "target_weight": round(tw, 4), "current_weight": round(cw, 4)})
    rank = {("sell", True): 0, ("sell", False): 0, ("buy", True): 1, ("buy", False): 2}
    return sorted(orders, key=lambda o: rank[(o["side"], o["crypto"])])


def fit_buying_power(orders: list[dict], acct: dict, margin: float = 0.95) -> tuple[list[dict], list[str]]:
    """Shrink buys so Alpaca accepts them before the morning's sells have filled.

    Crypto can't be bought on margin: its buys are capped at the account's non-marginable buying power.
    Each crypto dollar also uses two dollars of Reg-T buying power, and ETF buys share what's left.
    A shortfall is caught up by the next run's band check, once the sells have freed buying power.
    """
    notes = []
    nmbp = acct.get("non_marginable_buying_power")
    bp = acct.get("buying_power")
    if nmbp is None or bp is None:
        return orders, notes
    crypto_room, etf_room = margin * float(nmbp), margin * float(bp)
    out = []
    for o in orders:
        if o["side"] == "buy" and o["crypto"]:
            want = o["qty"] * o["price"]
            if want > crypto_room:
                qty = _floor(max(crypto_room, 0.0) / o["price"])
                notes.append(f"{o['symbol']} buy cut from {o['qty']:g} to {qty:g}: crypto needs cash, "
                             f"${float(nmbp):,.0f} available")
                o = {**o, "qty": qty}
            spent = o["qty"] * o["price"]
            crypto_room -= spent
            etf_room -= 2 * spent
        if o["qty"] > 0:
            out.append(o)
    etf_buys = [o for o in out if o["side"] == "buy" and not o["crypto"]]
    need = sum(o["qty"] * o["price"] for o in etf_buys)
    if etf_buys and need > etf_room:
        scale = max(etf_room, 0.0) / need
        notes.append(f"ETF buys scaled to {scale:.0%}: ${need:,.0f} wanted, ${max(etf_room, 0):,.0f} buying power "
                     "until the sells fill; the next run buys the rest")
        out = [{**o, "qty": math.floor(o["qty"] * scale)} if (o["side"] == "buy" and not o["crypto"]) else o
               for o in out]
        out = [o for o in out if o["qty"] > 0]
    return out, notes


def drawdown_from_history(hist: dict | None, equity: float, logged: list[float] | None = None) -> float:
    """Drop from the high: Alpaca's daily closes (a one-year window) plus our own logged closes."""
    vals = [v for v in (hist or {}).get("equity") or [] if v] + [v for v in (logged or []) if v == v and v]
    hwm = max(vals + [equity])
    return equity / hwm - 1.0 if hwm > 0 else 0.0


def logged_closes(out_dir: Path) -> list[float]:
    path = out_dir / "equity.csv"
    return pd.read_csv(path)["equity"].astype(float).tolist() if path.exists() else []


def close_equity(acct: dict, session: pd.Timestamp, now_ny: pd.Timestamp) -> float:
    """The account's value at the session's close.

    Before the next session opens (the scheduled 5 am run), Alpaca's `equity` already moves with
    pre-market trades; `last_equity` is the previous close. After the session's own close, `equity`
    is that close (plus any after-hours drift).
    """
    if now_ny.tz_localize(None).normalize() > session and acct.get("last_equity") not in (None, ""):
        return float(acct["last_equity"])
    return float(acct["equity"])


EQUITY_COLUMNS = ["date", "equity", "equity_at_run", "drawdown", "orders_sent", "order_errors", "kill_switch",
                  "stale_data"]


def write_equity_row(path: Path, row: dict) -> None:
    """One row per session; a rerun for the same session replaces it. Old files get the new columns."""
    df = pd.read_csv(path, dtype={"date": str}) if path.exists() else pd.DataFrame(columns=EQUITY_COLUMNS)
    for c in EQUITY_COLUMNS:
        if c not in df.columns:
            df[c] = df["equity"] if c == "equity_at_run" else 0
    df = df[df["date"] != row["date"]]
    df = pd.concat([df[EQUITY_COLUMNS], pd.DataFrame([row])[EQUITY_COLUMNS]], ignore_index=True)
    df.sort_values("date").to_csv(path, index=False, float_format="%.4f")


# ---------------------------------------------------------------- run


def run(api, version: str, out_dir: Path, cache: str, dry_run: bool = False, data=None, native=None,
        now: pd.Timestamp | None = None) -> dict:
    desc, cfg, needs_panel = VERSIONS4[version]
    if needs_panel:
        raise SystemExit(f"{version} needs the stock panel; paper trading supports ETF/crypto versions only")
    now_ny = (now if now is not None else pd.Timestamp.now(tz="UTC")).tz_convert("America/New_York")
    session = last_finished_session(now_ny)
    if data is None:
        data = load_yahoo(cache_dir=cache)
        native = load_crypto_native(cache)
        data = add_crypto(data, native)
    acct = api.account()
    if acct.get("trading_blocked") or acct.get("account_blocked"):
        raise AlpacaError("Alpaca says this account is blocked from trading")
    equity_now = float(acct["equity"])
    eq_close = close_equity(acct, session, now_ny)
    book, info = todays_book4(data, native, cfg, equity_now)

    stock_asof = pd.Timestamp(info["as_of_stock_close"])
    crypto_asof = pd.Timestamp(info["crypto_as_of_utc_day"])
    stale = []
    if stock_asof < session:
        stale.append(f"stock data ends {stock_asof.date()}, expected the {session.date()} close")
    if crypto_asof < session - pd.Timedelta(days=1):
        stale.append(f"crypto data ends {crypto_asof.date()}, expected {(session - pd.Timedelta(days=1)).date()}")

    dd = drawdown_from_history(api.history(), eq_close, logged_closes(out_dir))
    level = KILL_DD.get(version, -0.259)
    kill_file = out_dir / "KILL_SWITCH_ON"
    newly_killed = dd <= level and not kill_file.exists()
    killed = kill_file.exists() or dd <= level
    positions = api.positions()
    orders, notes = [], []
    if not killed and not stale:
        orders = plan_orders(book, positions, equity_now, cfg.band, cfg.band_rel)
        orders, notes = fit_buying_power(orders, acct)
    sent, errors = [], []
    out_dir.mkdir(parents=True, exist_ok=True)
    if not dry_run:
        if newly_killed:
            kill_file.write_text(f"Kill switch tripped for the {session.date()} close: {dd:.1%} from the high "
                                 f"(limit {level:.1%}). Delete this file to let the paper trader resume.\n")
        if killed or orders:
            api.cancel_all()  # stale queued orders must not fill after a kill or a new plan
        for o in orders:
            try:
                if o["close_all"]:
                    r = api.close_position(o["position_symbol"] or o["symbol"].replace("/", ""))
                else:
                    r = api.submit(o["symbol"], o["qty"], o["side"], o["crypto"])
                sent.append({**o, "id": (r or {}).get("id"), "status": (r or {}).get("status")})
            except AlpacaError as exc:
                errors.append({**o, "error": str(exc)})
    run_at = pd.Timestamp.now("UTC")
    log = {
        "version": version, "description": desc, "session": session.date().isoformat(),
        "as_of_stock_close": info["as_of_stock_close"], "crypto_as_of_utc_day": info["crypto_as_of_utc_day"],
        "run_at_utc": run_at.isoformat(), "dry_run": dry_run,
        "equity": eq_close, "equity_at_run": equity_now, "cash": float(acct.get("cash", "nan")),
        "drawdown_from_high": round(dd, 4), "kill_switch": killed, "kill_level": level,
        "stale_data": stale, "adjustments": notes,
        "data_warnings": [n for n in data.notes if n.startswith(("lagging", "missing"))],
        "targets": book.reset_index().to_dict(orient="records"),
        "positions_before": [{"symbol": ours(p["symbol"]), "qty": float(p["qty"]),
                              "market_value": float(p["market_value"])} for p in positions],
        "orders_planned": orders, "orders_sent": sent, "order_errors": errors,
        "sleeve_scales": info["sleeve_scales"],
    }
    name = session.date().isoformat()
    path = out_dir / f"{name}-dry.json" if dry_run else out_dir / f"{name}.json"
    if not dry_run and path.exists():  # keep the first log for the session; reruns get their own file
        path = out_dir / f"{name}-rerun-{run_at.strftime('%Y-%m-%dT%H%MZ')}.json"
    path.write_text(json.dumps(log, indent=2, default=str))
    if not dry_run:
        write_equity_row(out_dir / "equity.csv", {
            "date": name, "equity": round(eq_close, 2), "equity_at_run": round(equity_now, 2),
            "drawdown": round(dd, 4), "orders_sent": len(sent), "order_errors": len(errors),
            "kill_switch": int(killed), "stale_data": int(bool(stale))})
    return log


def summarize(log: dict) -> str:
    flags = []
    if log["kill_switch"]:
        flags.append("KILL SWITCH ON: no trading until research/r4/paper/KILL_SWITCH_ON is deleted")
    if log["stale_data"]:
        flags.append("STALE DATA: no trades (" + "; ".join(log["stale_data"]) + ")")
    if log["order_errors"]:
        flags.append(f"ORDER ERRORS: {len(log['order_errors'])}")
    out = [" | ".join(flags) if flags else "No flags",
           f"{log['version']} paper run for the {log['session']} close"
           f"{' (DRY RUN: nothing sent)' if log['dry_run'] else ''}",
           f"  close equity ${log['equity']:,.2f} (at run time ${log['equity_at_run']:,.2f}), "
           f"{log['drawdown_from_high'] * 100:.1f}% from its high (kill switch at {log['kill_level'] * 100:.1f}%)"]
    out.append("  targets: " + ", ".join(f"{t['symbol']} {t['target_weight'] * 100:.1f}%" for t in log["targets"]))
    for o in log["orders_planned"]:
        what = "close all" if o.get("close_all") else f"{o['qty']:g}"
        out.append(f"  {o['side']:<4} {what} {o['symbol']}  ({o['current_weight'] * 100:.1f}% -> {o['target_weight'] * 100:.1f}%)")
    if not log["orders_planned"] and not log["kill_switch"] and not log["stale_data"]:
        out.append("  no trades needed (everything inside the no-trade band)")
    for n in log["adjustments"] + log.get("data_warnings", []):
        out.append(f"  note: {n}")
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
        last = float(acct.get("last_equity") or acct["equity"])
        dd = drawdown_from_history(api.history(), last)
        print(f"equity now ${float(acct['equity']):,.2f}  last close ${last:,.2f}  cash ${float(acct['cash']):,.2f}  "
              f"{dd * 100:.1f}% from high")
        if (Path("research/r4/paper") / "KILL_SWITCH_ON").exists():
            print("  KILL SWITCH ON (delete research/r4/paper/KILL_SWITCH_ON to resume)")
        for pos in api.positions():
            print(f"  {ours(pos['symbol']):<8} qty {float(pos['qty']):g}  value ${float(pos['market_value']):,.2f}")
        return 0
    log = run(api, args.version, Path(args.out), args.cache, dry_run=args.dry_run)
    print(summarize(log))
    return 1 if log["order_errors"] else 0  # a stale-data or kill-switch day is a clean, intended no-trade run


if __name__ == "__main__":
    raise SystemExit(main())

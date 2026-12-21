"""Price data for the fund: Yahoo daily bars (cached), a folder of CSVs, and the bot's stock panel.

All prices are adjusted for splits and dividends. Opens, highs and lows are scaled by the same
factor as the close (adjusted close / raw close), so open-to-close and close-to-close returns agree.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .calendar import last_finished_session as _nyse_last_finished_session

YAHOO_CHART = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    "?period1={p1}&period2={p2}&interval=1d&events=div%2Csplit&includeAdjustedClose=true"
)


@dataclass
class PriceData:
    close: pd.DataFrame
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    tbill: pd.Series  # annual rate as a decimal (0.045 = 4.5%)
    volume: pd.DataFrame | None = None
    notes: list[str] = field(default_factory=list)
    dollar_volume: pd.DataFrame | None = None  # stocks only (sleeve S5)

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.close.index

    def has_opens(self, tickers) -> bool:
        cols = [t for t in tickers if t in self.open.columns]
        if not cols:
            return False
        o, c = self.open[cols], self.close[cols]
        return bool((o.notna() | c.isna()).all().all())


# ---------------------------------------------------------------- Yahoo


def _fetch_chart_api(sym: str, start: str, end: str | None) -> pd.DataFrame:
    p1 = int(pd.Timestamp(start).timestamp())
    p2 = int((pd.Timestamp(end) + pd.Timedelta(days=1)).timestamp()) if end else int(time.time())
    url = YAHOO_CHART.format(sym=urllib.request.quote(sym), p1=p1, p2=p2)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    offset = res.get("meta", {}).get("gmtoffset", 0) or 0
    idx = pd.to_datetime(np.asarray(res["timestamp"], dtype="int64") + offset, unit="s").normalize()
    df = pd.DataFrame(
        {"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"],
         "adjclose": adj, "volume": q.get("volume")},
        index=idx, dtype="float64",
    )
    df = fill_lagging_close(df, res.get("meta", {}), res["timestamp"][-1])
    df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"])
    crypto = res.get("meta", {}).get("instrumentType") == "CRYPTOCURRENCY" or is_crypto(sym)
    return drop_unfinished_bar(df, crypto=crypto)


def fill_lagging_close(df: pd.DataFrame, meta: dict, last_ts: int) -> pd.DataFrame:
    """Yahoo sometimes leaves the newest daily bar's close empty for many hours after the session ends,
    while its quote metadata already carries the final regular-session price. Fill that one bar from the
    metadata, but only when the quote is stamped at or after that same day's regular-session close.
    Crypto (no session close) is never filled."""
    if df.empty or not np.isnan(df["close"].iloc[-1]) or meta.get("instrumentType") == "CRYPTOCURRENCY":
        return df
    price, rmt = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    end = ((meta.get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
    if not price or not rmt or not end:
        return df
    off = meta.get("gmtoffset", 0) or 0
    day = lambda t: pd.Timestamp(int(t) + off, unit="s").normalize()  # noqa: E731 - exchange-local date
    if not (day(last_ts) == day(rmt) == day(end) and rmt >= end):
        return df
    df = df.copy()
    i = df.index[-1]
    df.loc[i, "close"] = float(price)
    if np.isnan(df.loc[i, "adjclose"]):
        df.loc[i, "adjclose"] = float(price)  # newest bar: adjusted close equals the raw close
    for col, key in (("high", "regularMarketDayHigh"), ("low", "regularMarketDayLow")):
        if np.isnan(df.loc[i, col]) and meta.get(key):
            df.loc[i, col] = float(meta[key])
    return df


def is_crypto(sym: str) -> bool:
    """Yahoo crypto pairs (BTC-USD, ETH-USD) trade around the clock in UTC days."""
    return sym.upper().endswith("-USD") and not sym.startswith("^")


def drop_unfinished_bar(df: pd.DataFrame, crypto: bool = False, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Only finished bars may feed signals or the cache.

    Stocks: Yahoo includes today's live bar during the New York session.
    Crypto: a bar is a UTC day, unfinished until midnight UTC (7-8 pm New York), so any bar dated today
    or later in UTC is dropped. Checking the New York date instead kept the next UTC day's bar on
    evenings, and a cache could later serve that partial close as final.
    """
    if df.empty:
        return df
    if crypto:
        now_utc = (now if now is not None else pd.Timestamp.now(tz="UTC")).tz_convert("UTC").tz_localize(None)
        return df[df.index < now_utc.normalize()]
    now = (now if now is not None else pd.Timestamp.now(tz="America/New_York")).tz_convert("America/New_York")
    if df.index[-1] == now.tz_localize(None).normalize() and now.hour * 60 + now.minute < 16 * 60 + 15:
        return df.iloc[:-1]
    return df


def _fetch_yfinance(sym: str, start: str, end: str | None) -> pd.DataFrame:
    import yfinance as yf  # optional dependency

    h = yf.Ticker(sym).history(start=start, end=end, auto_adjust=False, actions=False)
    if h.empty:
        raise ValueError(f"yfinance returned no rows for {sym}")
    h.index = pd.DatetimeIndex(h.index).tz_localize(None).normalize()
    adj = h["Adj Close"] if "Adj Close" in h.columns else h["Close"]
    df = pd.DataFrame(
        {"open": h["Open"], "high": h["High"], "low": h["Low"], "close": h["Close"],
         "adjclose": adj, "volume": h.get("Volume")},
    ).astype("float64")
    return drop_unfinished_bar(df, crypto=is_crypto(sym))


def _ns(df: pd.DataFrame) -> pd.DataFrame:
    """One date resolution everywhere (pandas 3 mixes s/us/ns depending on the source)."""
    df.index = pd.DatetimeIndex(df.index).as_unit("ns")
    df.index.name = "date"
    return df


def last_finished_session(now: pd.Timestamp | None = None) -> pd.Timestamp:
    """The latest NYSE session whose close (16:15 ET) has passed; holidays are skipped (quantfund.calendar)."""
    return _nyse_last_finished_session(now)


def fetch_yahoo(sym: str, start: str, end: str | None, cache_dir: Path, offline: bool = False) -> pd.DataFrame:
    """One ticker's daily bars, from the cache when it is fresh enough, otherwise from Yahoo.

    With an explicit end (backtests) a cache within 3 business days of it is reused. Without one
    (live/paper runs) the cache must already hold the last finished session, or it is re-downloaded,
    so a daily run never trades on a stale close.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{sym.replace('^', '_')}.csv"
    if path.exists():
        cached = _ns(pd.read_csv(path, index_col=0, parse_dates=True))
        if end:
            fresh = cached.index.max() >= pd.Timestamp(end) - pd.tseries.offsets.BDay(3)
        elif is_crypto(sym):
            fresh = False  # live crypto: always re-download, so a cached partial UTC day can't pass as final
        else:
            fresh = cached.index.max() >= last_finished_session()
        if offline or fresh:
            return cached
    if offline:
        raise FileNotFoundError(f"{path} is not cached and --offline was given")
    errors = []
    for fetch in (_fetch_chart_api, _fetch_yfinance):
        try:
            df = _ns(fetch(sym, start, end))
            df.to_csv(path)
            return df
        except Exception as exc:  # noqa: BLE001 - try the next source
            errors.append(f"{fetch.__name__}: {exc}")
    if path.exists() and not end:
        # live run and Yahoo is down: fall back to the cache; the paper runner flags the stale date
        return _ns(pd.read_csv(path, index_col=0, parse_dates=True))
    raise RuntimeError(f"could not download {sym}: " + " | ".join(errors))


def _adjusted_frames(raw: dict[str, pd.DataFrame], calendar: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    out = {k: {} for k in ("open", "high", "low", "close", "volume")}
    for sym, df in raw.items():
        df = df.reindex(calendar)
        factor = (df["adjclose"] / df["close"]).where(df["close"] > 0)
        out["close"][sym] = df["adjclose"]
        out["open"][sym] = df["open"] * factor
        out["high"][sym] = df["high"] * factor
        out["low"][sym] = df["low"] * factor
        out["volume"][sym] = df["volume"] if "volume" in df else np.nan
    frames = {k: pd.DataFrame(v, index=calendar) for k, v in out.items()}
    # fill isolated one-to-five-day gaps after a ticker has started trading (data glitches)
    for k in ("open", "high", "low", "close"):
        f = frames[k]
        started = f.notna().cummax()
        frames[k] = f.ffill(limit=5).where(started)
    return frames


def _tbill_series(raw: dict[str, pd.DataFrame], calendar: pd.DatetimeIndex, notes: list[str]) -> pd.Series:
    if "^IRX" in raw and raw["^IRX"]["close"].notna().sum() > 200:
        tb = (raw["^IRX"]["close"] / 100.0).reindex(calendar).ffill().bfill()
        notes.append("T-bill rate: Yahoo ^IRX")
        return tb.clip(lower=0.0)
    if "BIL" in raw and raw["BIL"]["adjclose"].notna().sum() > 200:
        r = raw["BIL"]["adjclose"].pct_change() * 252
        tb = r.rolling(21, min_periods=5).mean().reindex(calendar).ffill().fillna(0.0)
        notes.append("T-bill rate: BIL total return (^IRX unavailable)")
        return tb.clip(lower=0.0)
    notes.append("T-bill rate: 0% (no ^IRX or BIL data)")
    return pd.Series(0.0, index=calendar)


def load_yahoo(
    tickers=config.ETF_TICKERS,
    start: str = config.DATA_START,
    end: str | None = None,
    cache_dir: str | Path = "data/quantfund_cache",
    offline: bool = False,
) -> PriceData:
    cache_dir = Path(cache_dir)
    raw: dict[str, pd.DataFrame] = {}
    notes: list[str] = []
    for sym in list(tickers) + [t for t in config.TBILL_TICKERS if t not in tickers]:
        try:
            raw[sym] = fetch_yahoo(sym, start, end, cache_dir, offline)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"missing {sym}: {exc}")
    if config.BENCHMARK not in raw:
        raise RuntimeError("SPY could not be loaded; nothing to compare against")
    calendar = raw[config.BENCHMARK].index
    calendar = calendar[(calendar >= pd.Timestamp(start)) & (calendar <= pd.Timestamp(end or calendar.max()))]
    tb = _tbill_series(raw, calendar, notes)
    prices = {k: v for k, v in raw.items() if k not in config.TBILL_TICKERS or k in tickers}
    notes += lagging_notes(prices, calendar)
    f = _adjusted_frames(prices, calendar)
    return PriceData(f["close"], f["open"], f["high"], f["low"], tb, f["volume"], notes)


def lagging_notes(raw: dict[str, pd.DataFrame], calendar: pd.DatetimeIndex) -> list[str]:
    """Tickers whose newest bar is older than SPY's: their last close gets carried forward, so say so."""
    if len(calendar) == 0:
        return []
    last = calendar[-1]
    return [f"lagging {sym}: last bar {df.index.max().date()}, carried forward to {last.date()}"
            for sym, df in raw.items() if len(df) and df.index.max() < last and df.index.max() > last - pd.Timedelta(days=30)]


# ---------------------------------------------------------------- CSV folder

_DATE_COLS = ("date", "datetime", "timestamp", "time")


def _pick(cols: dict[str, str], *names: str) -> str | None:
    for n in names:
        if n in cols:
            return cols[n]
    return None


def read_bar_csv(path: Path) -> pd.DataFrame:
    """Read one ticker's CSV with flexible column names (Yahoo, Alpaca or the bot's own format)."""
    df = pd.read_csv(path)
    cols = {c.lower().replace(" ", "").replace("_", ""): c for c in df.columns}
    dcol = _pick(cols, *_DATE_COLS) or df.columns[0]
    idx = pd.to_datetime(df[dcol], utc=True, errors="coerce").dt.tz_localize(None).dt.normalize()
    close = _pick(cols, "close", "c")
    adj = _pick(cols, "adjclose", "adjustedclose") or close
    if close is None:
        raise ValueError(f"{path}: no close column")
    out = pd.DataFrame(
        {
            "open": df[_pick(cols, "open", "o")] if _pick(cols, "open", "o") else np.nan,
            "high": df[_pick(cols, "high", "h")] if _pick(cols, "high", "h") else np.nan,
            "low": df[_pick(cols, "low", "l")] if _pick(cols, "low", "l") else np.nan,
            "close": df[close],
            "adjclose": df[adj],
            "volume": df[_pick(cols, "volume", "v")] if _pick(cols, "volume", "v") else np.nan,
        }
    ).astype("float64")
    out.index = pd.DatetimeIndex(idx, name="date")
    out = _ns(out[out.index.notna()].sort_index())
    return out[~out.index.duplicated(keep="last")].dropna(subset=["close"])


def load_csv_dir(path: str | Path, tickers=config.ETF_TICKERS, start: str = config.DATA_START, end: str | None = None) -> PriceData:
    """Load {TICKER}.csv files (case-insensitive; ^IRX may be saved as IRX.csv or _IRX.csv)."""
    path = Path(path)
    files = {p.stem.upper().lstrip("_^"): p for p in path.glob("*.csv")}
    raw: dict[str, pd.DataFrame] = {}
    notes: list[str] = [f"prices from CSV folder {path}"]
    for sym in list(tickers) + list(config.TBILL_TICKERS):
        key = sym.upper().lstrip("^")
        if key in files:
            raw[sym] = read_bar_csv(files[key])
        elif sym in tickers:
            notes.append(f"missing {sym}: no {key}.csv in {path}")
    if config.BENCHMARK not in raw:
        raise RuntimeError(f"SPY.csv not found in {path}")
    calendar = raw[config.BENCHMARK].index
    calendar = calendar[(calendar >= pd.Timestamp(start)) & (calendar <= pd.Timestamp(end or calendar.max()))]
    tb = _tbill_series(raw, calendar, notes)
    prices = {k: v for k, v in raw.items() if k not in config.TBILL_TICKERS or k in tickers}
    f = _adjusted_frames(prices, calendar)
    return PriceData(f["close"], f["open"], f["high"], f["low"], tb, f["volume"], notes)


# ---------------------------------------------------------------- stock panel (sleeve S5)


def load_stock_panel(path: str | Path, cfg: config.FundConfig = config.PRIMARY) -> pd.DataFrame:
    """Read the bot's daily stock bars and keep only stocks that ever make the momentum universe.

    Accepts one long-format CSV or Parquet file (date, symbol/ticker, close, volume, optional open)
    or a folder of per-symbol CSVs. Returns a long frame: date, symbol, open, close, dollar_volume.
    """
    path = Path(path)
    if path.is_dir():
        parts = []
        for p in sorted(path.glob("*.csv")):
            b = read_bar_csv(p)
            b["symbol"] = p.stem.upper()
            parts.append(b.reset_index())
        df = pd.concat(parts, ignore_index=True)
        df["close"] = df["adjclose"]
    else:
        df = pd.read_parquet(path) if path.suffix.lower() in (".parquet", ".pq") else pd.read_csv(path)
        cols = {c.lower().replace(" ", "").replace("_", ""): c for c in df.columns}
        ren = {
            _pick(cols, *_DATE_COLS): "date",
            _pick(cols, "symbol", "ticker"): "symbol",
            _pick(cols, "adjclose", "close", "c"): "close",
            _pick(cols, "volume", "v"): "volume",
        }
        if _pick(cols, "open", "o"):
            ren[_pick(cols, "open", "o")] = "open"
        if None in ren:
            raise ValueError(f"{path}: need date, symbol, close and volume columns")
        df = df.rename(columns=ren)[list(ren.values())]
        df["date"] = pd.to_datetime(df["date"], utc=True, errors="coerce").dt.tz_localize(None).dt.normalize()
    if "open" not in df:
        df["open"] = np.nan
    df = df.dropna(subset=["date", "close"]).sort_values(["symbol", "date"])
    df["dollar_volume"] = df["close"] * df["volume"]
    # stocks that are in the top-N by average dollar volume at some month end
    dv = df.pivot_table(index="date", columns="symbol", values="dollar_volume")
    px = df.pivot_table(index="date", columns="symbol", values="close")
    avg = dv.rolling(cfg.mom_dollar_vol_days, min_periods=cfg.mom_dollar_vol_days // 2).mean()
    avg = avg.where(px > cfg.mom_min_price)
    month_end = avg.index.to_series().groupby(avg.index.to_period("M")).transform("max") == avg.index
    ranks = avg[month_end.values].rank(axis=1, ascending=False)
    keep = ranks.columns[(ranks <= cfg.mom_universe).any()]
    return df[df["symbol"].isin(keep)][["date", "symbol", "open", "close", "dollar_volume"]].reset_index(drop=True)


def add_stock_panel(data: PriceData, panel: pd.DataFrame) -> PriceData:
    """Merge stock closes/opens into the price frames (stocks get no high/low; S4 doesn't use them)."""
    cal = data.index
    close = panel.pivot_table(index="date", columns="symbol", values="close").reindex(cal)
    opn = panel.pivot_table(index="date", columns="symbol", values="open").reindex(cal)
    dvol = panel.pivot_table(index="date", columns="symbol", values="dollar_volume").reindex(cal)
    new = [c for c in close.columns if c not in data.close.columns]
    started = close[new].notna().cummax()
    close_new = close[new].ffill(limit=5).where(started)
    open_new = opn[new].where(started)
    return PriceData(
        close=pd.concat([data.close, close_new], axis=1),
        open=pd.concat([data.open, open_new], axis=1),
        high=data.high,
        low=data.low,
        tbill=data.tbill,
        volume=data.volume,
        notes=data.notes + [f"stock panel: {len(new)} symbols that ever made the top {config.PRIMARY.mom_universe}"],
        dollar_volume=dvol[new],
    )

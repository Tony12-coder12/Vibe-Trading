"""Round 3 settings. Every value here mirrors research/r3/ROUND3_PREREGISTRATION.md.

Changing a value after the first exam run makes a new, counted version.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

BENCHMARK = "SPY"

CORE_TICKERS = ("SPY",)
TREND_TICKERS = ("SPY", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "TIP", "LQD", "GLD", "DBC", "UUP")
ROTATION_TICKERS = ("SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "IEF", "GLD")
DIP_TICKERS = ("SPY", "QQQ", "IWM", "DIA", "MDY", "EFA", "EEM", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY")
CONTEXT_TICKERS = ("IEF",)  # 60/40 context benchmark
TBILL_TICKERS = ("^IRX", "BIL")

ETF_TICKERS = tuple(sorted(set(CORE_TICKERS + TREND_TICKERS + ROTATION_TICKERS + DIP_TICKERS + CONTEXT_TICKERS)))

DATA_START = "2003-01-01"
EVAL_START = "2006-01-03"
STRETCH_START, STRETCH_END = "2010-01-01", "2024-12-31"

PRIOR_TRIALS = 225  # Rounds 1-2 count, from the status file

ETF_SLEEVES = ("core", "trend", "rotation", "dip")


@dataclass(frozen=True)
class FundConfig:
    sleeves: tuple[str, ...] = ETF_SLEEVES
    trend_long_short: bool = False
    vol_target: float = 0.15
    gross_cap: float = 2.0
    asset_cap: float = 1.0
    band: float = 0.02  # trade an asset only if it is off target by more than 2% of capital
    band_rel: float = 0.10  # ...and by more than 10% of its own target (amendment A1)
    cost_bps: float = 5.0
    cash_spread: float = 0.0010
    margin_spread: float = 0.025
    short_fee: float = 0.005
    cov_window: int = 63
    sleeve_vol_window: int = 252
    sleeve_min_active: int = 63
    sleeve_vol_floor: float = 0.02
    min_history: int = 253
    fill: str = "open"  # "open" = next day's open; "close" = next day's close
    eval_start: str = EVAL_START

    # sleeve parameters (from the cited papers / the bot's rules)
    core_vol_days: int = 21
    core_vol_floor: float = 0.08
    trend_lookbacks: tuple[int, ...] = (21, 63, 252)
    trend_vol_days: int = 63
    trend_vol_floor: float = 0.02
    rotation_lookbacks: tuple[int, ...] = (63, 126, 252)
    rotation_top: int = 3
    rotation_sma: int = 200
    dip_rsi_days: int = 2
    dip_rsi_entry: float = 10.0
    dip_trend_sma: int = 200
    dip_exit_sma: int = 5
    dip_max_days: int = 10
    dip_atr_days: int = 14
    dip_atr_mult: float = 3.0
    dip_slots: int = 5
    mom_universe: int = 500
    mom_hold: int = 20
    mom_min_price: float = 5.0
    mom_dollar_vol_days: int = 63
    mom_skip: int = 21
    mom_lookback: int = 252


PRIMARY = FundConfig()


def _without(sleeve: str) -> FundConfig:
    return replace(PRIMARY, sleeves=tuple(s for s in ETF_SLEEVES if s != sleeve))


# id -> (description, config, needs stock panel)
VERSIONS: dict[str, tuple[str, FundConfig, bool]] = {
    "V1": ("Primary: 4 ETF sleeves, trend long-flat, 15% vol, gross cap 2.0", PRIMARY, False),
    "V2": ("Risk dial: V1 at 10% vol", replace(PRIMARY, vol_target=0.10), False),
    "V3": ("Risk dial: V1 at 20% vol", replace(PRIMARY, vol_target=0.20), False),
    "V4": ("V1 with trend long-short", replace(PRIMARY, trend_long_short=True), False),
    "V5": ("V1 without leverage (gross cap 1.0)", replace(PRIMARY, gross_cap=1.0), False),
    "V6": ("V1 plus stock momentum sleeve", replace(PRIMARY, sleeves=ETF_SLEEVES + ("momentum",)), True),
    "D1": ("Core equity sleeve alone", replace(PRIMARY, sleeves=("core",)), False),
    "D2": ("Trend sleeve alone", replace(PRIMARY, sleeves=("trend",)), False),
    "D3": ("Rotation sleeve alone", replace(PRIMARY, sleeves=("rotation",)), False),
    "D4": ("Dip-buying sleeve alone", replace(PRIMARY, sleeves=("dip",)), False),
    "D5": ("V1 without core equity", _without("core"), False),
    "D6": ("V1 without trend", _without("trend"), False),
    "D7": ("V1 without rotation", _without("rotation"), False),
    "D8": ("V1 without dip buying", _without("dip"), False),
}

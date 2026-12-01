"""Performance statistics, including the probabilistic and deflated Sharpe ratios (no scipy needed)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

EULER_GAMMA = 0.5772156649015329


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (Acklam's rational approximation, relative error < 1.2e-9)."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must be in (0, 1)")
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00)
    lo, hi = 0.02425, 1 - 0.02425
    if p < lo:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > hi:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
                ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def slice_nav(nav: pd.Series, start=None, end=None) -> pd.Series:
    """NAV over [start, end], rebased to 1 at the last close before start."""
    s = nav.dropna()
    if end is not None:
        s = s.loc[: pd.Timestamp(end)]
    if start is not None:
        start = pd.Timestamp(start)
        before = s.loc[s.index < start]
        s = pd.concat([before.iloc[-1:], s.loc[start:]]) if len(before) else s.loc[start:]
    return s / s.iloc[0]


def cagr(nav: pd.Series) -> float:
    days = (nav.index[-1] - nav.index[0]).days
    return float((nav.iloc[-1] / nav.iloc[0]) ** (365.25 / days) - 1.0) if days > 0 else float("nan")


def drawdown(nav: pd.Series) -> dict:
    dd = nav / nav.cummax() - 1.0
    trough = dd.idxmin()
    peak = nav.loc[:trough].idxmax()
    after = nav.loc[trough:]
    rec = after[after >= nav.loc[peak]]
    return {
        "max_dd": float(dd.min()),
        "peak": peak.date().isoformat(),
        "trough": trough.date().isoformat(),
        "recovered": rec.index[0].date().isoformat() if len(rec) else None,
    }


def daily_rf(tbill: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    return tbill.shift(1).reindex(index).ffill().fillna(0.0) / 252.0


def stats(nav: pd.Series, tbill: pd.Series, bench: pd.Series | None = None) -> dict:
    nav = nav.dropna()
    r = nav.pct_change().dropna()
    ex = r - daily_rf(tbill, r.index)
    sd = ex.std()
    down = math.sqrt(float((ex.clip(upper=0.0) ** 2).mean())) * math.sqrt(252)
    g = cagr(nav)
    dd = drawdown(nav)
    out = {
        "start": nav.index[0].date().isoformat(),
        "end": nav.index[-1].date().isoformat(),
        "cagr": g,
        "vol": float(r.std() * math.sqrt(252)),
        "sharpe": float(ex.mean() / sd * math.sqrt(252)) if sd > 0 else float("nan"),
        "sortino": float(ex.mean() * 252 / down) if down > 0 else float("nan"),
        "calmar": g / abs(dd["max_dd"]) if dd["max_dd"] < 0 else float("nan"),
        **dd,
        "skew": float(ex.skew()),
        "kurtosis": float(ex.kurt() + 3.0),
        "days": int(len(r)),
        "sharpe_daily": float(ex.mean() / sd) if sd > 0 else float("nan"),
    }
    if bench is not None:
        b = bench.dropna().reindex(nav.index).pct_change().dropna()
        both = pd.concat([r, b], axis=1, join="inner").dropna()
        if len(both) > 2:
            cov = np.cov(both.iloc[:, 0], both.iloc[:, 1])
            out["beta"] = float(cov[0, 1] / cov[1, 1])
            out["corr"] = float(both.corr().iloc[0, 1])
        out["gap"] = g - cagr(bench.dropna().loc[nav.index[0] : nav.index[-1]])
    return out


def yearly(nav: pd.Series) -> pd.Series:
    ye = nav.resample("YE").last()
    first = nav.iloc[0]
    out = ye / ye.shift(1).fillna(first) - 1.0
    out.index = out.index.year
    return out


def rolling_gaps(nav: pd.Series, bench: pd.Series, months: int = 36) -> pd.Series:
    """Growth-rate gap vs the benchmark over every rolling window of `months` (month-end steps)."""
    m = pd.concat([nav, bench], axis=1, join="inner").dropna()
    m = m.resample("ME").last()
    years = months / 12.0
    g = (m / m.shift(months)) ** (1.0 / years) - 1.0
    return (g.iloc[:, 0] - g.iloc[:, 1]).dropna()


def psr(sr: float, n: int, skew: float, kurt: float, sr_star: float = 0.0) -> float:
    """Probabilistic Sharpe ratio (Bailey and Lopez de Prado 2012), per-period Sharpe inputs."""
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if n < 3 or denom <= 0:
        return float("nan")
    return norm_cdf((sr - sr_star) * math.sqrt(n - 1) / math.sqrt(denom))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """Expected best per-period Sharpe among n_trials skill-less trials (Bailey and Lopez de Prado 2014)."""
    if n_trials < 2 or sr_variance <= 0:
        return 0.0
    return math.sqrt(sr_variance) * (
        (1 - EULER_GAMMA) * norm_ppf(1 - 1.0 / n_trials)
        + EULER_GAMMA * norm_ppf(1 - 1.0 / (n_trials * math.e))
    )


def deflated_sharpe(s: dict, n_trials: int, trial_sharpes_daily: list[float]) -> dict:
    var = float(np.var([x for x in trial_sharpes_daily if np.isfinite(x)], ddof=1)) if len(trial_sharpes_daily) > 1 else 0.0
    sr_star = expected_max_sharpe(n_trials, var)
    return {
        "psr_vs_zero": psr(s["sharpe_daily"], s["days"], s["skew"], s["kurtosis"], 0.0),
        "dsr": psr(s["sharpe_daily"], s["days"], s["skew"], s["kurtosis"], sr_star),
        "sr_star_annual": sr_star * math.sqrt(252),
        "trials": n_trials,
    }

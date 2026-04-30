"""
Pure-numpy technical indicator implementations.
All functions accept numpy arrays and return numpy arrays.
NaN is used where insufficient data exists.
"""

import numpy as np
from typing import Dict, List


# ── Primitives ───────────────────────────────────────────────────────────────

def ema(data: np.ndarray, n: int) -> np.ndarray:
    k = 2.0 / (n + 1)
    out = np.empty(len(data))
    out[0] = data[0]
    for i in range(1, len(data)):
        out[i] = data[i] * k + out[i - 1] * (1 - k)
    return out


def sma(data: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(data), np.nan)
    for i in range(n - 1, len(data)):
        out[i] = float(np.mean(data[i - n + 1 : i + 1]))
    return out


def true_range(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray) -> np.ndarray:
    tr = np.maximum(highs - lows, np.abs(highs - np.roll(closes, 1)))
    tr = np.maximum(tr, np.abs(lows - np.roll(closes, 1)))
    tr[0] = highs[0] - lows[0]
    return tr


def atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, n: int = 14) -> np.ndarray:
    return sma(true_range(highs, lows, closes), n)


# ── Main indicators ──────────────────────────────────────────────────────────

def calc_rsi(closes: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full(len(closes), np.nan)
    for i in range(n, len(closes)):
        deltas = np.diff(closes[i - n : i + 1])
        gains = float(deltas[deltas > 0].sum()) / n
        losses = float(-deltas[deltas < 0].sum()) / n
        rs = gains / (losses if losses > 0 else 1e-10)
        out[i] = 100.0 - 100.0 / (1.0 + rs)
    return out


def calc_macd(closes: np.ndarray, fast: int = 12, slow: int = 26, sig: int = 9) -> Dict:
    fast_e = ema(closes, fast)
    slow_e = ema(closes, slow)
    line   = fast_e - slow_e
    signal = ema(line, sig)
    hist   = line - signal
    return {"line": line, "signal": signal, "hist": hist}


def calc_bollinger(closes: np.ndarray, n: int = 20, dev: float = 2.0) -> Dict:
    mid   = sma(closes, n)
    upper = np.full(len(closes), np.nan)
    lower = np.full(len(closes), np.nan)
    for i in range(n - 1, len(closes)):
        std = float(np.std(closes[i - n + 1 : i + 1], ddof=0))
        upper[i] = mid[i] + dev * std
        lower[i] = mid[i] - dev * std
    return {"mid": mid, "upper": upper, "lower": lower}


def calc_stochastic(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                    k_period: int = 5, d_period: int = 3) -> Dict:
    k = np.full(len(closes), np.nan)
    for i in range(k_period - 1, len(closes)):
        hi = float(np.max(highs[i - k_period + 1 : i + 1]))
        lo = float(np.min(lows[i  - k_period + 1 : i + 1]))
        k[i] = (closes[i] - lo) / (hi - lo + 1e-10) * 100.0
    k_clean = np.where(np.isnan(k), 0.0, k)
    d = sma(k_clean, d_period)
    return {"k": k, "d": d}


def calc_nine_k(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                n: int = 9, mult: float = 1.5) -> Dict:
    """
    9K Indicator — EMA9 envelope + momentum oscillator.
    Upper = EMA9 + mult * ATR9
    Lower = EMA9 - mult * ATR9
    Oscillator = (close - EMA9) / (upper - lower) * 100
    """
    center = ema(closes, n)
    a9     = atr(highs, lows, closes, n)
    upper  = center + mult * np.where(np.isnan(a9), 0, a9)
    lower  = center - mult * np.where(np.isnan(a9), 0, a9)
    band_w = upper - lower
    osc    = np.where(band_w != 0, (closes - center) / band_w * 100.0, 0.0)
    return {"center": center, "upper": upper, "lower": lower, "osc": osc}


# ── Compute all selected indicators ─────────────────────────────────────────

def compute_all(ohlcv: dict, indicator_ids: List[str]) -> Dict:
    closes = np.array(ohlcv["closes"], dtype=float)
    highs  = np.array(ohlcv.get("highs",  closes), dtype=float)
    lows   = np.array(ohlcv.get("lows",   closes), dtype=float)

    out: Dict = {}
    if "ema" in indicator_ids:
        out["ema9"]  = ema(closes, 9)
        out["ema21"] = ema(closes, 21)
        out["ema50"] = ema(closes, 50)

    if "rsi" in indicator_ids:
        out["rsi"] = calc_rsi(closes, 14)

    if "macd" in indicator_ids:
        out["macd"] = calc_macd(closes)

    if "bb" in indicator_ids:
        out["bb"] = calc_bollinger(closes)

    if "9k" in indicator_ids:
        out["nineK"] = calc_nine_k(closes, highs, lows)

    if "atr" in indicator_ids:
        out["atr"] = atr(highs, lows, closes, 14)

    if "stoch" in indicator_ids:
        out["stoch"] = calc_stochastic(closes, highs, lows)

    return out


def compute_signal(inds: Dict, indicator_ids: List[str], closes: list) -> str:
    score = 0

    if "9k" in indicator_ids and "nineK" in inds:
        nk = float(inds["nineK"]["osc"][-1])
        if nk > 60:    score -= 2
        elif nk < -60: score += 2
        elif nk > 20:  score -= 1
        elif nk < -20: score += 1

    if "rsi" in indicator_ids and "rsi" in inds:
        rsi_vals = inds["rsi"] if isinstance(inds["rsi"], list) else inds["rsi"].tolist()
        rs = next((v for v in reversed(rsi_vals) if v is not None and not np.isnan(v)), 50.0)
        if rs > 70:   score -= 2
        elif rs < 30: score += 2
        elif rs > 60: score -= 1
        elif rs < 40: score += 1

    if "ema" in indicator_ids and "ema9" in inds and "ema21" in inds:
        e9  = float(inds["ema9"][-1])
        e21 = float(inds["ema21"][-1])
        score += 1 if e9 > e21 else -1

    if "macd" in indicator_ids and "macd" in inds:
        hist_arr = inds["macd"]["hist"]
        hist = float(hist_arr[-1]) if hasattr(hist_arr, "__len__") else float(hist_arr)
        score += 1 if hist > 0 else -1

    if "bb" in indicator_ids and "bb" in inds and len(closes) > 0:
        price = float(closes[-1])
        mid   = float(inds["bb"]["mid"][-1])
        if not np.isnan(mid):
            score += 1 if price > mid else -1

    if score >= 2:  return "BUY"
    if score <= -2: return "SELL"
    return "NEUTRAL"


def _clean_for_json(obj):
    """Recursively replace NaN/inf with None for JSON serialisation."""
    if isinstance(obj, np.ndarray):
        return [None if (v != v or np.isinf(v)) else float(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _clean_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean_for_json(v) for v in obj]
    if isinstance(obj, float) and (obj != obj or np.isinf(obj)):
        return None
    if isinstance(obj, (np.floating, np.integer)):
        return None if np.isnan(float(obj)) else float(obj)
    return obj


def inds_to_json(inds: Dict) -> Dict:
    return _clean_for_json(inds)

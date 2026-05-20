"""Pillar 2: Technical Scoring (25% weight).

Scores based on: 20/50-day DMA crossovers, RSI(14), volume trend,
Bollinger Bands position, and MACD signal.
Pure-function implementation — takes OHLCV arrays, returns 0-100 score.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class TechnicalBreakdown:
    dma_crossover: float | None = None
    rsi: float | None = None
    volume_trend: float | None = None
    bollinger: float | None = None
    macd: float | None = None


def _sma(arr: np.ndarray, window: int) -> np.ndarray:
    if len(arr) < window:
        return np.array([])
    cumsum = np.cumsum(arr)
    cumsum[window:] = cumsum[window:] - cumsum[:-window]
    return cumsum[window - 1 :] / window


def _ema(arr: np.ndarray, span: int) -> np.ndarray:
    alpha = 2.0 / (span + 1)
    out = np.empty_like(arr, dtype=float)
    out[0] = arr[0]
    for i in range(1, len(arr)):
        out[i] = alpha * arr[i] + (1 - alpha) * out[i - 1]
    return out


def _compute_rsi(closes: np.ndarray, period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _score_dma_crossover(closes: np.ndarray) -> float | None:
    if len(closes) < 50:
        return None
    sma20 = _sma(closes, 20)
    sma50 = _sma(closes, 50)
    if len(sma20) == 0 or len(sma50) == 0:
        return None

    offset = len(sma20) - len(sma50)
    sma20_aligned = sma20[offset:]
    if len(sma20_aligned) < 2:
        return None

    current_20 = sma20_aligned[-1]
    current_50 = sma50[-1]
    prev_20 = sma20_aligned[-2]
    prev_50 = sma50[-2]

    price_above_20 = closes[-1] > current_20
    price_above_50 = closes[-1] > current_50
    bullish_cross = prev_20 <= prev_50 and current_20 > current_50
    bearish_cross = prev_20 >= prev_50 and current_20 < current_50
    trending_up = current_20 > current_50

    score = 50.0
    if bullish_cross:
        score = 95.0
    elif bearish_cross:
        score = 10.0
    elif trending_up:
        score = 75.0
    else:
        score = 30.0

    if price_above_20:
        score = min(100.0, score + 5)
    if price_above_50:
        score = min(100.0, score + 5)

    return score


def _score_rsi(closes: np.ndarray) -> float | None:
    rsi = _compute_rsi(closes)
    if rsi is None:
        return None
    if 40 <= rsi <= 60:
        return 70.0
    if 30 <= rsi < 40:
        return 85.0
    if rsi < 30:
        return 95.0
    if 60 < rsi <= 70:
        return 55.0
    if rsi > 70:
        return max(10.0, 50.0 - (rsi - 70))
    return 50.0


def _score_volume_trend(volumes: np.ndarray) -> float | None:
    if len(volumes) < 20:
        return None
    recent_avg = np.mean(volumes[-5:])
    longer_avg = np.mean(volumes[-20:])
    if longer_avg == 0:
        return 50.0
    ratio = recent_avg / longer_avg

    if ratio >= 2.0:
        return 100.0
    if ratio >= 1.5:
        return 80.0 + (ratio - 1.5) * 40.0
    if ratio >= 1.0:
        return 60.0 + (ratio - 1.0) * 40.0
    if ratio >= 0.7:
        return 30.0 + (ratio - 0.7) * 100.0
    return max(0.0, ratio * 42.9)


def _score_bollinger(closes: np.ndarray, period: int = 20, num_std: float = 2.0) -> float | None:
    if len(closes) < period:
        return None
    window = closes[-period:]
    mid = np.mean(window)
    std = np.std(window, ddof=1)
    if std == 0:
        return 50.0

    upper = mid + num_std * std
    lower = mid - num_std * std
    price = closes[-1]
    band_width = upper - lower
    position = (price - lower) / band_width

    if position <= 0.05:
        return 90.0
    if position <= 0.2:
        return 75.0
    if position <= 0.5:
        return 65.0
    if position <= 0.8:
        return 50.0
    if position <= 0.95:
        return 35.0
    return 15.0


def _score_macd(closes: np.ndarray) -> float | None:
    if len(closes) < 35:
        return None
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line = ema12 - ema26
    signal_line = _ema(macd_line, 9)

    macd_curr = macd_line[-1]
    signal_curr = signal_line[-1]
    macd_prev = macd_line[-2]
    signal_prev = signal_line[-2]

    bullish_cross = macd_prev <= signal_prev and macd_curr > signal_curr
    bearish_cross = macd_prev >= signal_prev and macd_curr < signal_curr

    if bullish_cross:
        return 90.0
    if bearish_cross:
        return 15.0
    if macd_curr > signal_curr:
        hist = macd_curr - signal_curr
        return min(85.0, 65.0 + hist * 100)
    hist = signal_curr - macd_curr
    return max(15.0, 40.0 - hist * 100)


def score_technical(
    closes: np.ndarray,
    volumes: np.ndarray,
) -> tuple[float, TechnicalBreakdown]:
    """Score technical indicators 0-100. Returns (score, breakdown)."""
    breakdown = TechnicalBreakdown()
    scores: list[float] = []

    dma = _score_dma_crossover(closes)
    if dma is not None:
        breakdown.dma_crossover = round(dma, 2)
        scores.append(dma)

    rsi_s = _score_rsi(closes)
    if rsi_s is not None:
        breakdown.rsi = round(rsi_s, 2)
        scores.append(rsi_s)

    vol = _score_volume_trend(volumes)
    if vol is not None:
        breakdown.volume_trend = round(vol, 2)
        scores.append(vol)

    boll = _score_bollinger(closes)
    if boll is not None:
        breakdown.bollinger = round(boll, 2)
        scores.append(boll)

    macd = _score_macd(closes)
    if macd is not None:
        breakdown.macd = round(macd, 2)
        scores.append(macd)

    if not scores:
        return 0.0, breakdown

    final = sum(scores) / len(scores)
    return round(min(100.0, max(0.0, final)), 2), breakdown

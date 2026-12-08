"""EMA, ATR and RSI. Values that cannot be computed yet are None, never guessed."""
from __future__ import annotations

from typing import Optional, Sequence

from .model import Candle


def ema(values: Sequence[float], period: int) -> list[Optional[float]]:
    """Exponential moving average seeded with the simple average of the first `period` values."""
    out: list[Optional[float]] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    out[period - 1] = e
    for i in range(period, len(values)):
        e = values[i] * k + e * (1 - k)
        out[i] = e
    return out


def true_ranges(c: Sequence[Candle]) -> list[float]:
    tr = []
    for i, x in enumerate(c):
        if i == 0:
            tr.append(x.high - x.low)
        else:
            p = c[i - 1].close
            tr.append(max(x.high - x.low, abs(x.high - p), abs(x.low - p)))
    return tr


def atr(c: Sequence[Candle], period: int = 14) -> list[Optional[float]]:
    """Wilder's average true range."""
    tr = true_ranges(c)
    out: list[Optional[float]] = [None] * len(c)
    if len(c) < period:
        return out
    a = sum(tr[:period]) / period
    out[period - 1] = a
    for i in range(period, len(c)):
        a = (a * (period - 1) + tr[i]) / period
        out[i] = a
    return out


def rsi(closes: Sequence[float], period: int = 14) -> list[Optional[float]]:
    """Wilder's RSI."""
    out: list[Optional[float]] = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / period, losses / period

    def val(g, l):
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100 - 100 / (1 + g / l)

    out[period] = val(ag, al)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0)) / period
        al = (al * (period - 1) + max(-d, 0)) / period
        out[i] = val(ag, al)
    return out

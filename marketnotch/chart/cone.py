"""Likely range: where price has usually been after N more candles, measured from the candles on screen.

For every horizon h = 1..N, the h-candle moves inside the visible chart (close to close, as % of the starting
close, every starting candle) are collected. Their average drift is removed (no direction is assumed), and the
middle `level` share of them (for example 70%) is put around the last close. That band is the likely range after h
candles. It is a description of how far this chart has usually moved, not a forecast of direction.
tools/backtest_smc.py checks how often the next candles really ended inside it (calibration).
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

MIN_CANDLES = 60


def _q(xs: list[float], p: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * p
    f = math.floor(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def cone(closes: Sequence[float], horizon: int = 10, level: float = 0.7) -> Optional[list[dict]]:
    """[{h, lo, hi}] for h = 1..horizon, or None when there are too few candles (each horizon needs at least
    40 moves to measure)."""
    cs = [c for c in closes if c and c > 0]
    if len(cs) < MIN_CANDLES:
        return None
    last = cs[-1]
    out = []
    for h in range(1, horizon + 1):
        moves = [math.log(cs[i + h] / cs[i]) for i in range(len(cs) - h)]
        if len(moves) < 40:
            break
        mean = sum(moves) / len(moves)
        centred = [m - mean for m in moves]
        lo = _q(centred, (1 - level) / 2)
        hi = _q(centred, 1 - (1 - level) / 2)
        out.append({"h": h, "lo": last * math.exp(lo), "hi": last * math.exp(hi)})
    return out or None

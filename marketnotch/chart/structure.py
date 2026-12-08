"""Market structure: swing points, HH/HL/LH/LL labels, break of structure (BOS) and change of character (CHoCH).

Definitions (also in docs/METHODOLOGY.md):

- Swing high: candle i whose high is strictly above the highs of the `k` candles before it and at least the highs
  of the `k` candles after it (k = 2 by default). Swing low is the mirror image. A swing is only known (confirmed)
  `k` candles later, so the latest `k` candles can never be swings.
- HH / LH: a swing high above / not above the previous swing high. HL / LL: a swing low above / not above the
  previous swing low.
- BOS (break of structure): a candle CLOSES beyond the most recent confirmed, not-yet-broken swing in the direction
  of the current trend (above a swing high in an uptrend, below a swing low in a downtrend). The first break when
  no trend is set yet is also a BOS and sets the trend.
- CHoCH (change of character): the first candle that CLOSES beyond the most recent swing AGAINST the current trend
  (above a swing high in a downtrend, below a swing low in an uptrend). It flips the trend.
Wicks beyond a swing without a close beyond it are not breaks.

Two levels of structure, as in standard Smart Money Concept tools:
- Swing (main) structure uses big swings, k = swing_k(n) = clamp(n // 20, 5, 15) candles on each side, so on a
  200-candle chart only the real tops and bottoms count. The market-structure call comes from this level.
- Internal structure uses small swings (k = 2). Its breaks show pullbacks inside the main trend.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .model import Candle, StructureEvent, Swing


def swing_k(n: int) -> int:
    """Swing size for the main structure: about 1/20 of the candles on screen, between 5 and 15."""
    return max(5, min(15, n // 20))


def swings(c: Sequence[Candle], k: int = 2) -> list[Swing]:
    out: list[Swing] = []
    n = len(c)
    for i in range(k, n - k):
        h = c[i].high
        if all(h > c[j].high for j in range(i - k, i)) and all(h >= c[j].high for j in range(i + 1, i + k + 1)):
            out.append(Swing(i, h, "high"))
        lo = c[i].low
        if all(lo < c[j].low for j in range(i - k, i)) and all(lo <= c[j].low for j in range(i + 1, i + k + 1)):
            out.append(Swing(i, lo, "low"))
    last = {"high": None, "low": None}
    for s in out:
        prev = last[s.kind]
        if prev is not None:
            if s.kind == "high":
                s.label = "HH" if s.price > prev.price else "LH"
            else:
                s.label = "HL" if s.price > prev.price else "LL"
        last[s.kind] = s
    return out


def events(c: Sequence[Candle], sw: Sequence[Swing], k: int = 2,
           scope: str = "internal") -> tuple[list[StructureEvent], Optional[str]]:
    """Walk forward through the candles and record BOS/CHoCH. Returns (events, trend after the last candle)."""
    trend: Optional[str] = None
    ev: list[StructureEvent] = []
    highs = [s for s in sw if s.kind == "high"]
    lows = [s for s in sw if s.kind == "low"]
    broken: set[tuple[str, int]] = set()
    for i in range(len(c)):
        # most recent swing of each kind that is confirmed by candle i (swing index + k <= i)
        hi = next((s for s in reversed(highs) if s.index + k <= i and s.index < i), None)
        lo = next((s for s in reversed(lows) if s.index + k <= i and s.index < i), None)
        close = c[i].close
        if hi and ("high", hi.index) not in broken and close > hi.price:
            kind = "CHoCH" if trend == "bear" else "BOS"
            ev.append(StructureEvent(i, kind, "bull", hi.price, hi.index, scope))
            broken.add(("high", hi.index))
            trend = "bull"
        elif lo and ("low", lo.index) not in broken and close < lo.price:
            kind = "CHoCH" if trend == "bull" else "BOS"
            ev.append(StructureEvent(i, kind, "bear", lo.price, lo.index, scope))
            broken.add(("low", lo.index))
            trend = "bear"
    return ev, trend


def last_pair(sw: Sequence[Swing]) -> tuple[Optional[Swing], Optional[Swing]]:
    """The latest labelled swing high and swing low."""
    h = next((s for s in reversed(sw) if s.kind == "high" and s.label), None)
    lo = next((s for s in reversed(sw) if s.kind == "low" and s.label), None)
    return h, lo

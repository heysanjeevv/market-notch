"""Rule-based bias score. Fixed rules, no AI. See docs/METHODOLOGY.md for the table.

Score is the sum of signed points (-100..+100):

| Group     | Rule                                                      | Points |
|-----------|-----------------------------------------------------------|--------|
| Structure | trend set by the last BOS/CHoCH                           | ±20    |
| Structure | last break is a BOS (continuation) / CHoCH (reversal)     | ±10/±5 |
| Structure | latest swings HH+HL / LH+LL                               | ±15    |
| EMA       | close vs 20 EMA, close vs 50 EMA                          | ±10 each |
| EMA       | 20 EMA vs 50 EMA                                          | ±5     |
| Momentum  | 10-candle change in ATRs, scaled to ±3 ATR                | ±15    |
| Momentum  | RSI(14) distance from 50, scaled to ±20                   | ±15    |

Structure points are halved when the last break is more than 30 candles old.
Bias: score >= +20 bullish, <= -20 bearish, otherwise neutral.
Confidence (rule agreement, NOT a probability of being right):
  bullish/bearish: 50 + (|score| - 20) * 50 / 80, so 50..100
  neutral:         100 - |score| * 2.5, so 50..100
Capped at 60 with fewer than 30 candles, at 50 when the price axis could not be calibrated well, and at 50 when
most recent candles are drawn as solid bars (zoomed far out), because then open and close are not visible.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .indicators import atr, ema, rsi
from .model import Bias, Candle, StructureEvent, Swing
from .structure import last_pair

BULL_AT, BEAR_AT = 20, -20


import threading as _threading

_unit = _threading.local()
_FX = {"USD", "EUR", "GBP", "JPY", "AUD", "NZD", "CAD", "CHF", "INR", "XAU", "XAG", "CNH", "SGD", "HKD"}
INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "NIFTYIT", "MIDCPNIFTY", "NIFTYNEXT50", "INDIAVIX", "NIFTYAUTO",
                 "NIFTYPHARMA", "NIFTYFMCG", "NIFTYMETAL", "NIFTYMIDCAP", "SENSEX"}


def unit_for(meta: Optional[dict]) -> str:
    """How prices of this chart are written: "₹" for NSE stocks (and unknown charts, the usual case here), ""
    for indices (points), forex pairs and other markets."""
    sym = ((meta or {}).get("symbol") or "").upper()
    if not sym:
        return "₹"
    if sym in INDEX_SYMBOLS:
        return ""
    if len(sym) == 6 and sym[:3] in _FX and sym[3:] in _FX:
        return ""
    if (meta or {}).get("nse_listed"):
        return "₹"
    return ""


def set_unit(u: str) -> None:
    """Price unit for rs() on this thread (each reading sets it; the UI sets it from the reading it draws)."""
    _unit.v = u


def rs(v: Optional[float]) -> str:
    if v is None:
        return "-"
    u = getattr(_unit, "v", "₹")
    if abs(v) >= 1000:
        return f"{u}{v:,.0f}"
    if abs(v) < 10 and u != "₹":
        return f"{u}{v:,.4f}"                # forex pairs need more decimals
    return f"{u}{v:,.2f}"


def _clip(x: float) -> float:
    return max(-1.0, min(1.0, x))


def score(c: Sequence[Candle], sw: Sequence[Swing], ev: Sequence[StructureEvent], trend: Optional[str],
          calibration_ok: bool = True) -> Bias:
    parts: list[tuple[str, float, str]] = []      # (key, points, plain reason)
    notes: list[str] = []
    n = len(c)
    if n == 0:
        return Bias("neutral", 0, 0, ["no candles found"], {}, ["no candles"])
    close = c[-1].close

    # ---- structure
    last = ev[-1] if ev else None
    stale = 0.5 if last and (n - 1 - last.index) > 30 else 1.0
    if trend and last:
        sgn = 1 if trend == "bull" else -1
        parts.append(("trend", 20 * sgn * stale, "uptrend by structure" if sgn > 0 else "downtrend by structure"))
        word = "break of structure" if last.kind == "BOS" else "change of character"
        parts.append(("break", (10 if last.kind == "BOS" else 5) * sgn * stale,
                      f"{word} {'up' if sgn > 0 else 'down'} at {rs(last.level)}"))
    else:
        notes.append("no break of structure yet")
    h, lo = last_pair(sw)
    if h and lo:
        if h.label == "HH" and lo.label == "HL":
            parts.append(("swings", 15, "higher high and higher low"))
        elif h.label == "LH" and lo.label == "LL":
            parts.append(("swings", -15, "lower high and lower low"))
        else:
            parts.append(("swings", 0, f"mixed swings ({h.label}, {lo.label})"))

    # ---- EMAs
    closes = [x.close for x in c]
    e20, e50 = ema(closes, 20)[-1], ema(closes, 50)[-1]
    if e20 is not None:
        parts.append(("ema20", 10 if close > e20 else -10,
                      f"close {'above' if close > e20 else 'below'} 20 EMA ({rs(e20)})"))
    else:
        notes.append("20 EMA needs 20 candles")
    if e50 is not None:
        parts.append(("ema50", 10 if close > e50 else -10,
                      f"close {'above' if close > e50 else 'below'} 50 EMA ({rs(e50)})"))
        parts.append(("ema_cross", 5 if e20 > e50 else -5, f"20 EMA {'above' if e20 > e50 else 'below'} 50 EMA"))
    else:
        notes.append("50 EMA needs 50 candles")

    # ---- momentum
    a = atr(c, 14)[-1]
    if a and n > 10:
        m = (close - c[-11].close) / a
        parts.append(("roc", 15 * _clip(m / 3), f"{'up' if m >= 0 else 'down'} {abs(m):.1f} ATR over 10 candles"))
    r = rsi(closes, 14)[-1]
    if r is not None:
        parts.append(("rsi", 15 * _clip((r - 50) / 20), f"RSI {r:.0f}"))

    s = max(-100.0, min(100.0, sum(p for _, p, _ in parts)))
    if s >= BULL_AT:
        b, conf = "bullish", 50 + (abs(s) - 20) * 50 / 80
    elif s <= BEAR_AT:
        b, conf = "bearish", 50 + (abs(s) - 20) * 50 / 80
    else:
        b, conf = "neutral", 100 - abs(s) * 2.5
    if n < 30:
        conf = min(conf, 60)
        notes.append(f"only {n} candles visible: confidence capped at 60")
    if not calibration_ok:
        conf = min(conf, 50)
        notes.append("price axis read poorly: confidence capped at 50")
    recent = c[-30:]
    if recent and sum(not x.body_seen for x in recent) > len(recent) / 2:
        conf = min(conf, 50)
        notes.append("zoomed out too far to see candle bodies: zoom in for exact open/close")

    if b == "neutral":
        pos = sorted((p for p in parts if p[1] > 0), key=lambda p: -p[1])
        neg = sorted((p for p in parts if p[1] < 0), key=lambda p: p[1])
        reasons = [x[2] for x in (pos[:1] + neg[:1])]
        reasons.append(f"rules disagree (score {s:+.0f})")
    else:
        sgn = 1 if b == "bullish" else -1
        reasons = [x[2] for x in sorted((p for p in parts if p[1] * sgn > 0), key=lambda p: -abs(p[1]))[:3]]
    return Bias(b, round(s, 1), int(round(conf)), reasons[:3], {k: round(p, 1) for k, p, _ in parts}, notes)

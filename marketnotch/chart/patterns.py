"""Chart patterns and candlestick patterns, found with fixed rules on the prices read from screen. No AI.

Chart patterns use the main (swing) structure points, reduced to alternating highs and lows. Tolerances are in ATR
of the latest bar. Each pattern is "forming" until price closes beyond its trigger line, then "confirmed".

- Double top: the last two swing highs within 0.6 ATR of each other, with a swing low between them at least 2 ATR
  below. Trigger (neckline): that low. Double bottom is the mirror.
- Head and shoulders: three swing highs where the middle (head) is at least 1 ATR above both shoulders and the
  shoulders are within 1.2 ATR of each other. Neckline: the line through the two lows between them. Inverse head
  and shoulders is the mirror.
- Triangles and wedges: the last 3 swing highs and last 3 swing lows, each fitted with a straight line (least
  squares). Slopes are compared in ATR per 10 bars; "flat" is under 0.15. The lines must converge (the gap at the
  end at most 75% of the gap at the start) and every point must sit within 0.6 ATR of its line.
  Ascending triangle: flat highs, rising lows. Descending: falling highs, flat lows. Symmetrical: falling highs,
  rising lows. Rising wedge: both rising (lows faster). Falling wedge: both falling (highs faster).
  Breakout: a close beyond either line after the last point.
- Candlestick patterns on the last candles (only when candle bodies are visible):
  bullish / bearish engulfing (the body covers the previous opposite body), hammer and shooting star (one wick
  at least 2x the body, the other at most 15% of the range), doji (body at most 10% of the range), morning /
  evening star (a big opposite candle, a small body, then a candle closing past the first one's middle).
"""
from __future__ import annotations

from typing import Optional, Sequence

from .model import Candle, Swing


def _alternate(sw: Sequence[Swing]) -> list[Swing]:
    """Keep highs and lows strictly alternating: of two same-kind swings in a row keep the more extreme one."""
    out: list[Swing] = []
    for s in sorted(sw, key=lambda s: s.index):
        if out and out[-1].kind == s.kind:
            if (s.kind == "high" and s.price >= out[-1].price) or (s.kind == "low" and s.price <= out[-1].price):
                out[-1] = s
            continue
        out.append(s)
    return out


def _fit(pts: Sequence[tuple[int, float]]) -> tuple[float, float]:
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    var = sum((p[0] - mx) ** 2 for p in pts)
    slope = (sum((p[0] - mx) * (p[1] - my) for p in pts) / var) if var else 0.0
    return slope, my - slope * mx


def _closed_beyond(c: Sequence[Candle], start: int, line, below: bool) -> Optional[int]:
    for j in range(start + 1, len(c)):
        lv = line(j)
        if (c[j].close < lv) if below else (c[j].close > lv):
            return j
    return None


def chart_patterns(c: Sequence[Candle], sw: Sequence[Swing], atr: float) -> list[dict]:
    if not c or atr <= 0:
        return []
    a = _alternate(sw)
    out: list[dict] = []
    n = len(c)
    highs = [s for s in a if s.kind == "high"]
    lows = [s for s in a if s.kind == "low"]

    def pt(s):
        return [s.index, s.price]

    # ---- double top / bottom: the last three alternating points H L H (or L H L)
    if len(a) >= 3:
        x, m, y = a[-3], a[-2], a[-1]
        if x.kind == y.kind and abs(x.price - y.price) <= 0.6 * atr:
            top = x.kind == "high"
            depth = (min(x.price, y.price) - m.price) if top else (m.price - max(x.price, y.price))
            if depth >= 2 * atr:
                hit = _closed_beyond(c, y.index, lambda j: m.price, below=top)
                out.append({"name": "Double top" if top else "Double bottom", "direction": "bear" if top else "bull",
                            "status": "confirmed" if hit is not None else "forming",
                            "points": [pt(x), pt(m), pt(y)],
                            "line": [[m.index, m.price], [n - 1, m.price]], "line_name": "neckline",
                            "end": y.index})

    # ---- head and shoulders: H L H L H (or the mirror) among the last five alternating points
    if len(a) >= 5:
        p = a[-5:]
        if p[0].kind == p[2].kind == p[4].kind:
            top = p[0].kind == "high"
            l_sh, head, r_sh = p[0].price, p[2].price, p[4].price
            sgn = 1 if top else -1
            if (sgn * (head - l_sh) >= atr and sgn * (head - r_sh) >= atr and abs(l_sh - r_sh) <= 1.2 * atr):
                n1, n2 = p[1], p[3]
                slope = (n2.price - n1.price) / max(1, n2.index - n1.index)

                def neck(j, n1=n1, slope=slope):
                    return n1.price + slope * (j - n1.index)
                hit = _closed_beyond(c, p[4].index, neck, below=top)
                out.append({"name": "Head and shoulders" if top else "Inverse head and shoulders",
                            "direction": "bear" if top else "bull",
                            "status": "confirmed" if hit is not None else "forming",
                            "points": [pt(s) for s in p],
                            "line": [[n1.index, n1.price], [n - 1, neck(n - 1)]], "line_name": "neckline",
                            "end": p[4].index})

    # ---- triangles and wedges: last 3 highs and last 3 lows
    if len(highs) >= 3 and len(lows) >= 3:
        hs, ls = highs[-3:], lows[-3:]
        i0 = min(hs[0].index, ls[0].index)
        i1 = max(hs[-1].index, ls[-1].index)
        if i1 - i0 >= 10:
            sh, bh = _fit([(s.index, s.price) for s in hs])
            sl, bl = _fit([(s.index, s.price) for s in ls])
            fits = all(abs(s.price - (sh * s.index + bh)) <= 0.6 * atr for s in hs) and \
                all(abs(s.price - (sl * s.index + bl)) <= 0.6 * atr for s in ls)
            gap0 = (sh * i0 + bh) - (sl * i0 + bl)
            gap1 = (sh * i1 + bh) - (sl * i1 + bl)
            if fits and gap0 > 0 and 0 < gap1 <= 0.75 * gap0:
                uh, ul = sh * 10 / atr, sl * 10 / atr          # slope in ATR per 10 bars
                flat = 0.15
                name = d = None
                if abs(uh) < flat and ul > flat:
                    name, d = "Ascending triangle", "bull"
                elif uh < -flat and abs(ul) < flat:
                    name, d = "Descending triangle", "bear"
                elif uh < -flat and ul > flat:
                    name, d = "Symmetrical triangle", "neutral"
                elif uh > flat and ul > uh:
                    name, d = "Rising wedge", "bear"
                elif ul < -flat and uh < ul:
                    name, d = "Falling wedge", "bull"
                if name:
                    up = _closed_beyond(c, i1, lambda j: sh * j + bh, below=False)
                    dn = _closed_beyond(c, i1, lambda j: sl * j + bl, below=True)
                    first = min((x for x in (up, dn) if x is not None), default=None)
                    status = "forming" if first is None else ("broke up" if first == up else "broke down")
                    end = n - 1 if first is None else first
                    out.append({"name": name, "direction": d, "status": status, "points": [],
                                "upper": [[i0, sh * i0 + bh], [end, sh * end + bh]],
                                "lower": [[i0, sl * i0 + bl], [end, sl * end + bl]], "end": i1})
    # only patterns that end in the latest 40% of the chart are current
    return [p for p in out if p["end"] >= n * 0.6]


def candle_patterns(c: Sequence[Candle]) -> list[dict]:
    """Patterns on the last candle (or the last three). Returns at most the strongest one."""
    if len(c) < 3 or not all(x.body_seen for x in c[-3:]):
        return []
    a, b, x = c[-3], c[-2], c[-1]

    def body(k):
        return abs(k.close - k.open)

    def rng(k):
        return max(k.high - k.low, 1e-9)

    avg = sum(body(k) for k in c[-15:]) / len(c[-15:]) or 1e-9
    found = []
    up, down = x.close > x.open, x.close < x.open
    if up and b.close < b.open and x.close >= b.open and x.open <= b.close and body(x) > body(b):
        found.append(("Bullish engulfing", "bull"))
    if down and b.close > b.open and x.close <= b.open and x.open >= b.close and body(x) > body(b):
        found.append(("Bearish engulfing", "bear"))
    if (a.close < a.open and body(a) >= avg and body(b) <= 0.4 * body(a) and up
            and x.close > (a.open + a.close) / 2):
        found.append(("Morning star", "bull"))
    if (a.close > a.open and body(a) >= avg and body(b) <= 0.4 * body(a) and down
            and x.close < (a.open + a.close) / 2):
        found.append(("Evening star", "bear"))
    lo_w = min(x.open, x.close) - x.low
    hi_w = x.high - max(x.open, x.close)
    if body(x) > 0.1 * rng(x) and lo_w >= 2 * body(x) and hi_w <= 0.15 * rng(x):
        found.append(("Hammer", "bull"))
    if body(x) > 0.1 * rng(x) and hi_w >= 2 * body(x) and lo_w <= 0.15 * rng(x):
        found.append(("Shooting star", "bear"))
    if not found and body(x) <= 0.1 * rng(x):
        found.append(("Doji", "neutral"))
    return [{"name": nm, "direction": d, "index": len(c) - 1} for nm, d in found[:1]]

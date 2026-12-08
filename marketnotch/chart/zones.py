"""Fair value gaps, order blocks and support/resistance levels.

Definitions (also in docs/METHODOLOGY.md):

- Bullish FVG: three candles A, B, C in a row with low(C) > high(A). The zone is high(A) .. low(C).
  Bearish FVG: high(C) < low(A). The zone is high(C) .. low(A).
  A gap smaller than `min_size` (pixel precision or a share of ATR) is ignored as noise. Overlapping gaps of the
  same direction on back-to-back candles (one impulse) are merged into one.
  Status after C: "partial" once a later candle trades into the zone, "filled" once a later candle trades through
  the far edge (low <= bottom of a bullish FVG, high >= top of a bearish FVG).
- Bullish OB (order block): the last down candle (close < open) at or before the lowest low of the leg that produced
  a bullish BOS or CHoCH, searched back at most `lookback` candles. The zone is that candle's low .. high.
  Bearish OB is the mirror: the last up candle at or before the highest high of the leg that produced a bearish
  BOS or CHoCH.
  Status after the break: "mitigated" once price trades back into the zone, "invalidated" once a candle closes
  beyond the far side (below a bullish OB, above a bearish OB). Otherwise "fresh".
- Breaker block: an order block that failed. When a candle closes beyond the far side of an OB (the OB is
  "invalidated"), the same price range flips role: a failed bullish OB becomes a bearish breaker (resistance on the
  way back up) and a failed bearish OB becomes a bullish breaker (support on the way back down).
  Status after the breaking candle: "mitigated" (retested) once price trades back into it, "invalidated" once a
  candle closes beyond its other side (above a bearish breaker, below a bullish breaker). Otherwise "fresh".
- Key zone (major horizontal zone, "institutional zone"): a price band where the market turned in a big way.
  Major turning points are fractal swings with k = max(3, n/40) candles on each side (so a zoomed-out daily
  chart uses only the big tops and bottoms). Turning points within 1 ATR are one zone. The band is the points'
  range plus padding, between 0.9 and 1.8 ATR tall (ATR of the latest candle, so all bands have one height scale);
  the highest high and lowest low on screen get a band reaching 1.2 ATR inward from the extreme.
  Strength = 2 per major turn + 1 per later reaction (a smaller k=3 swing inside the band) + half the size of the
  move away from it in ATR + 2 when it acted as both support and resistance (a flipped level). The bands at the
  chart's highest high and lowest low are always kept; then the strongest others without overlapping, at most 8. A band starts at its
  first touch and runs to the right edge.
- Liquidity (SMC): equal highs (EQH) are two or more swing highs within `tol` of each other, equal lows (EQL) the
  same for swing lows; stops rest just beyond them. "swept" once a later candle trades beyond the level but closes
  back inside (a liquidity grab), "taken" once a candle closes beyond it. Otherwise "resting".
- Premium / discount (SMC): the dealing range is the leg that made the last main-structure break (`leg_range`),
  or, before any main break, the latest swing high and swing low. Above its 50% level
  (equilibrium) is premium, below is discount.
- Support / resistance: confirmed swing prices clustered within a tolerance. A cluster below the last close is
  support, above it is resistance. Touches = swings in the cluster. A support level built mostly from swing highs
  is old resistance that price broke (it "was resistance"), and the mirror for resistance built from swing lows.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .model import Candle, Level, StructureEvent, Swing, Zone


def fvgs(c: Sequence[Candle], min_size: float = 0.0) -> list[Zone]:
    out: list[Zone] = []
    for i in range(1, len(c) - 1):
        a, b = c[i - 1], c[i + 1]
        if b.low > a.high and b.low - a.high > min_size:
            out.append(Zone("FVG", "bull", top=b.low, bottom=a.high, index=i - 1))
        elif b.high < a.low and a.low - b.high > min_size:
            out.append(Zone("FVG", "bear", top=a.low, bottom=b.high, index=i - 1))
    # one impulse often leaves gaps on back-to-back candles that overlap: they are one imbalance, merged
    merged: list[Zone] = []
    for z in out:
        p = merged[-1] if merged else None
        if (p and p.direction == z.direction and z.index - p.index <= 2
                and z.bottom <= p.top and z.top >= p.bottom):
            p.top, p.bottom = max(p.top, z.top), min(p.bottom, z.bottom)
            continue
        merged.append(z)
    out = merged
    for z in out:
        for j in range(z.index + 3, len(c)):
            x = c[j]
            if z.direction == "bull":
                if x.low <= z.bottom:
                    z.status, z.filled_index = "filled", j
                    break
                if x.low < z.top:
                    z.status = "partial"
            else:
                if x.high >= z.top:
                    z.status, z.filled_index = "filled", j
                    break
                if x.high > z.bottom:
                    z.status = "partial"
    return out


def order_blocks(c: Sequence[Candle], ev: Sequence[StructureEvent], lookback: int = 10) -> list[Zone]:
    out: list[Zone] = []
    seen: set[int] = set()
    for e in ev:
        lo_i, hi_i = e.swing_index, e.index
        if e.direction == "bull":
            origin = min(range(lo_i, hi_i + 1), key=lambda j: c[j].low)
            k = next((j for j in range(origin, max(-1, origin - lookback - 1), -1) if c[j].close < c[j].open), None)
        else:
            origin = max(range(lo_i, hi_i + 1), key=lambda j: c[j].high)
            k = next((j for j in range(origin, max(-1, origin - lookback - 1), -1) if c[j].close > c[j].open), None)
        if k is None or k in seen:
            continue
        seen.add(k)
        z = Zone("OB", e.direction, top=c[k].high, bottom=c[k].low, index=k, scope=e.scope)
        for j in range(e.index + 1, len(c)):
            x = c[j]
            if e.direction == "bull":
                if x.close < z.bottom:
                    z.status, z.filled_index = "invalidated", j
                    break
                if x.low <= z.top and z.status == "fresh":
                    z.status, z.filled_index = "mitigated", j
            else:
                if x.close > z.top:
                    z.status, z.filled_index = "invalidated", j
                    break
                if x.high >= z.bottom and z.status == "fresh":
                    z.status, z.filled_index = "mitigated", j
        out.append(z)
    return out


def breakers(c: Sequence[Candle], obs: Sequence[Zone]) -> list[Zone]:
    out: list[Zone] = []
    for ob in obs:
        if ob.status != "invalidated" or ob.filled_index is None:
            continue
        d = "bear" if ob.direction == "bull" else "bull"
        z = Zone("Breaker", d, top=ob.top, bottom=ob.bottom, index=ob.index)
        z.start_index = ob.filled_index
        for j in range(ob.filled_index + 1, len(c)):
            x = c[j]
            if d == "bear":
                if x.close > z.top:
                    z.status, z.filled_index = "invalidated", j
                    break
                if x.high >= z.bottom and z.status == "fresh":
                    z.status, z.filled_index = "mitigated", j
            else:
                if x.close < z.bottom:
                    z.status, z.filled_index = "invalidated", j
                    break
                if x.low <= z.top and z.status == "fresh":
                    z.status, z.filled_index = "mitigated", j
        out.append(z)
    return out


def major_zones(c: Sequence[Candle], atr_vals: Sequence[Optional[float]], max_zones: int = 8) -> list[Zone]:
    from .structure import swings as find_swings
    n = len(c)
    if n < 20:
        return []
    a = atr_vals[-1] or (sum(x.high - x.low for x in c[-20:]) / 20)
    if not a or a <= 0:
        return []
    k = max(3, n // 40)
    major = find_swings(c, k)
    minor = find_swings(c, 3)
    hi_i = max(range(n), key=lambda j: c[j].high)
    lo_i = min(range(n), key=lambda j: c[j].low)
    pts = [(s.price, s.index, s.kind) for s in major]
    for j, kind in ((hi_i, "high"), (lo_i, "low")):             # the extremes always count
        if all(p[1] != j for p in pts):
            pts.append((c[j].high if kind == "high" else c[j].low, j, kind))

    def move_away(j, kind):
        seg = c[j + 1:min(n, j + 1 + 2 * k)]
        if not seg:
            return 0.0
        return ((c[j].high - min(x.low for x in seg)) if kind == "high" else (max(x.high for x in seg) - c[j].low)) / a

    clusters: list[list[tuple]] = []
    for p in sorted(pts):
        if clusters and abs(p[0] - sum(q[0] for q in clusters[-1]) / len(clusters[-1])) <= a:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    cands = []
    for cl in clusters:
        prices = [q[0] for q in cl]
        idxs = [q[1] for q in cl]
        if hi_i in idxs:
            top, bottom = c[hi_i].high, c[hi_i].high - 1.2 * a
        elif lo_i in idxs:
            bottom, top = c[lo_i].low, c[lo_i].low + 1.2 * a
        else:
            mid = (max(prices) + min(prices)) / 2
            h = min(max(max(prices) - min(prices) + 0.6 * a, 0.9 * a), 1.8 * a)
            top, bottom = mid + h / 2, mid - h / 2
        near = [s for s in minor if bottom - 0.25 * a <= s.price <= top + 0.25 * a]
        kinds = {q[2] for q in cl} | {s.kind for s in near}
        reactions = len({s.index for s in near} - set(idxs))
        mv = max(move_away(q[1], q[2]) for q in cl)
        score = 2 * len(cl) + reactions + mv / 2 + 2 * (len(kinds) == 2)
        first = min(idxs + [s.index for s in near])
        z = Zone("Zone", "bull" if top < c[-1].close else "bear", top=top, bottom=bottom, index=first)
        z.reactions, z.move_atr = len(cl) + reactions, round(mv, 1)
        extreme = hi_i in idxs or lo_i in idxs
        cands.append((score + (1000 if extreme else 0), z))       # the chart's highest and lowest bands always stay
    out: list[Zone] = []
    for score, z in sorted(cands, key=lambda t: -t[0]):
        score = score - 1000 if score >= 1000 else score
        if len(out) >= max_zones:
            break
        if any(min(o.top, z.top) + 0.3 * a > max(o.bottom, z.bottom) for o in out):
            continue
        z.strength = round(score, 1)
        out.append(z)
    return sorted(out, key=lambda z: -z.top)


def liquidity(c: Sequence[Candle], sw: Sequence[Swing], tol: float) -> list[dict]:
    out: list[dict] = []
    for kind, name in (("high", "EQH"), ("low", "EQL")):
        pts = [s for s in sw if s.kind == kind]
        used: set[int] = set()
        for i, a in enumerate(pts):
            if a.index in used:
                continue
            group = [a] + [b for b in pts[i + 1:] if abs(b.price - a.price) <= tol and b.index not in used]
            if len(group) < 2:
                continue
            used |= {g.index for g in group}
            price = max(g.price for g in group) if kind == "high" else min(g.price for g in group)
            last = max(g.index for g in group)
            status, at = "resting", None
            for j in range(last + 1, len(c)):
                x = c[j]
                beyond = x.high > price if kind == "high" else x.low < price
                closed = x.close > price if kind == "high" else x.close < price
                if closed:
                    status, at = "taken", j
                    break
                if beyond and status == "resting":
                    status, at = "swept", j
            out.append({"kind": name, "price": price, "first": min(g.index for g in group), "last": last,
                        "touches": len(group), "status": status, "at": at})
    return out


def dealing_range(sw: Sequence[Swing]) -> Optional[dict]:
    hi = next((s for s in reversed(sw) if s.kind == "high"), None)
    lo = next((s for s in reversed(sw) if s.kind == "low"), None)
    if not hi or not lo or hi.price <= lo.price:
        return None
    return {"high": hi.price, "low": lo.price, "eq": (hi.price + lo.price) / 2, "start": min(hi.index, lo.index)}


def leg_range(c: Sequence[Candle], e: Optional[StructureEvent]) -> Optional[dict]:
    """Dealing range of the leg that made the last main-structure break, as SMC traders draw it.
    Bullish break: from the lowest low between the broken swing and the break (where the move started) up to the
    highest high since. Bearish: the mirror. Its 50% level splits premium (above) from discount (below)."""
    if e is None or not (0 <= e.swing_index <= e.index < len(c)):
        return None
    if e.direction == "bull":
        o = min(range(e.swing_index, e.index + 1), key=lambda j: c[j].low)
        lo = c[o].low
        hi = max(x.high for x in c[o:])
    else:
        o = max(range(e.swing_index, e.index + 1), key=lambda j: c[j].high)
        hi = c[o].high
        lo = min(x.low for x in c[o:])
    if hi <= lo:
        return None
    return {"high": hi, "low": lo, "eq": (hi + lo) / 2, "start": o}


def levels(sw: Sequence[Swing], last_close: float, tol: float, per_side: int = 3) -> list[Level]:
    clusters: list[list[Swing]] = []
    for s in sorted(sw, key=lambda s: s.price):
        if clusters and abs(s.price - sum(x.price for x in clusters[-1]) / len(clusters[-1])) <= tol:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    lv = []
    for cl in clusters:
        p = sum(s.price for s in cl) / len(cl)
        kind = "resistance" if p > last_close else "support"
        highs = sum(s.kind == "high" for s in cl)
        was = None
        if kind == "support" and highs > len(cl) / 2:
            was = "resistance"
        elif kind == "resistance" and highs < len(cl) / 2:
            was = "support"
        lv.append(Level(kind, p, len(cl), max(s.index for s in cl), was))
    sup = sorted((l for l in lv if l.kind == "support"), key=lambda l: last_close - l.price)[:per_side]
    res = sorted((l for l in lv if l.kind == "resistance"), key=lambda l: l.price - last_close)[:per_side]
    return sup + res


def zone_hit(zones: Sequence[Zone], price: float) -> Optional[Zone]:
    """The zone the price is inside, if any: OBs first, then breakers, then FVGs. A zone still counts while price is
    retesting it (mitigated / partial); a filled or invalidated zone does not."""
    order = {"OB": 0, "Breaker": 1, "Zone": 2, "FVG": 3}
    act = [z for z in zones if z.status in ("fresh", "partial", "mitigated") and z.contains(price)]
    act.sort(key=lambda z: (order.get(z.kind, 3), -z.index))
    return act[0] if act else None

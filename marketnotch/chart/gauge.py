"""Price map: one horizontal bar for the notch that shows, at a glance, where price is between the nearest support
and resistance, the likely range of the next candles, and the price where the trend would change.

layout(r) returns positions as fractions 0..1 of the bar's width (computed in Python from the reading); the notch
only draws them. Every item comes from numbers the reading already has: nothing new is estimated here.
"""
from __future__ import annotations

from typing import Optional

from .plain import levels_near


def layout(r: dict) -> Optional[dict]:
    """{"lo", "hi", "items": [{"kind", "a", "b", "price"}]} or None when there is nothing to place.
    kinds: support / resistance / inside (bands, a..b), range (band), inv (tick at a), price (marker at a)."""
    if r.get("status") != "ok" or not r.get("last_close"):
        return None
    last = r["last_close"]
    ins, bel, abv = levels_near(r)
    pts = [last]
    bands = []
    for z, kind in ((bel, "support"), (abv, "resistance"), (ins, "inside")):
        if z:
            bands.append((kind, z["bottom"], z["top"]))
            pts += [z["bottom"], z["top"]]
    cn = (r.get("cone") or {}).get("points") or []
    rng = (cn[-1]["lo"], cn[-1]["hi"]) if cn else None
    if rng:
        pts += list(rng)
    if len(pts) == 1:
        return None
    inv = (r.get("invalidation") or {}).get("price")
    lo, hi = min(pts), max(pts)
    # the trend-change price is shown only if it is not far outside what is already on the bar
    span = hi - lo
    if inv and lo - 0.5 * span <= inv <= hi + 0.5 * span:
        lo, hi = min(lo, inv), max(hi, inv)
    else:
        inv = None
    pad = (hi - lo) * 0.04 or last * 0.01
    lo, hi = lo - pad, hi + pad

    def f(p):
        return (p - lo) / (hi - lo)
    items = []
    if rng:
        items.append({"kind": "range", "a": f(rng[0]), "b": f(rng[1]), "price": None, "lo": rng[0], "hi": rng[1]})
    for kind, b, t in bands:
        items.append({"kind": kind, "a": f(b), "b": f(t), "price": t if kind == "support" else b})
    if inv:
        items.append({"kind": "inv", "a": f(inv), "b": f(inv), "price": inv})
    items.append({"kind": "price", "a": f(last), "b": f(last), "price": last})
    return {"lo": lo, "hi": hi, "items": items}

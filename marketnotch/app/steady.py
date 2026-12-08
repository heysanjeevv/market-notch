"""Keep the on-chart drawing steady.

The overlay is hidden only when the chart really moved: it was scrolled or zoomed (a big part of the plot changed),
resized, switched to another symbol or timeframe, closed or covered, or the user turned the drawing off. Small
changes (a live price ticking, the price line and countdown moving, the mouse crosshair, a tooltip) keep the
drawing where it is; the next regular reading updates it in place, without hiding it.

A reading that disagrees with the one on screen while the chart did not move (a stray misread) does not replace
it. If two readings in a row agree with each other but not with the one drawn, the chart really changed and the
new one is drawn.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

BIG_CHANGE = 0.10        # share of the plot's cells that changed: above this the chart was scrolled or zoomed
CELL = 8                 # downsampling step in pixels
CELL_DIFF = 24           # grey-level change that counts a cell as changed


def small_frame(a: np.ndarray, plot) -> np.ndarray:
    """Downsampled grey image of the plot area (the price axis and toolbars are left out)."""
    x0, y0, x1, y1 = (int(v) for v in plot)
    sub = a[max(0, y0):y1:CELL, max(0, x0):x1:CELL, :3].astype(np.int16)
    return sub.mean(axis=2)


def changed_share(prev: Optional[np.ndarray], cur: np.ndarray) -> float:
    """0..1: share of cells that changed. A different size means the layout changed: 1."""
    if prev is None or prev.shape != cur.shape:
        return 1.0
    return float((np.abs(cur - prev) > CELL_DIFF).mean())


def _key(r: dict) -> tuple:
    w = r.get("window") or {}
    m = r.get("meta") or {}
    return (w.get("wid"), round(w.get("w") or 0), round(w.get("h") or 0), m.get("symbol"), m.get("timeframe"))


def consistent(a: dict, b: dict) -> bool:
    """Two readings of the same chart agree: about the same candles and the same price scale (within 3 px)."""
    if _key(a) != _key(b):
        return False
    if abs((a.get("n_candles") or 0) - (b.get("n_candles") or 0)) > 3:
        return False
    ca, cb = a.get("calibration") or {}, b.get("calibration") or {}
    pa, pb = a.get("plot") or [0, 0, 0, 0], b.get("plot") or [0, 0, 0, 0]
    if any(abs(x - y) > 3 for x, y in zip(pa, pb)):
        return False
    sa, sb = ca.get("slope"), cb.get("slope")
    if not sa or not sb or ca.get("log") != cb.get("log"):
        return False
    mid = (pa[1] + pa[3]) / 2                          # the price at the middle of the plot, in pixels of b's scale
    price_a = ca["slope"] * mid + ca["intercept"]
    price_b = cb["slope"] * mid + cb["intercept"]
    return abs(price_a - price_b) <= 3 * abs(sb) and abs(sa - sb) <= 0.02 * abs(sb)


class Steady:
    """Chooses which reading the overlay draws."""

    def __init__(self):
        self.drawn: Optional[dict] = None
        self.odd: Optional[dict] = None          # a disagreeing reading waiting for a second one to confirm it
        self.misses = 0

    def offer(self, r: dict, moved: bool = False) -> Optional[dict]:
        if r.get("status") != "ok":
            # one failed reading of a chart that did not move is a misread: keep the drawing; two in a row (or a
            # moved chart) mean the chart is gone. A closed or hidden window is hidden by the window check anyway.
            self.misses += 1
            if moved or self.misses >= 2:
                self.drawn, self.odd = None, None
            return self.drawn
        self.misses = 0
        d = self.drawn
        if d is None or moved or _key(r) != _key(d) or consistent(r, d):
            self.drawn, self.odd = r, None
        elif self.odd is not None and consistent(r, self.odd):
            self.drawn, self.odd = r, None       # two readings agree: the chart really changed
        else:
            self.odd = r                         # a stray reading: keep drawing the steady one
        return self.drawn

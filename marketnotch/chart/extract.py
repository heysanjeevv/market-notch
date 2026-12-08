"""Find candles in a chart image by colour, then turn pixel rows into prices.

The image is an RGB uint8 numpy array (H, W, 3), y downward. Steps:
1. Colour masks for up and down candles (hue rules by default, or exact colours the user sets).
2. Erase text boxes found by OCR (legend values, price tags) and thin horizontal lines (price line, drawn lines).
3. Drop volume bars: many columns whose coloured pixels end on the same baseline row in the lower part.
4. Per column keep the longest vertical run; group neighbouring columns of the same colour into candles.
5. A candle's wick is its full vertical extent; its body is the rows at least 60% as wide as the widest row.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Iterable, Optional, Sequence

import numpy as np

from .model import Calibration, Candle, PixelCandle


@dataclass
class Colours:
    up: Optional[tuple[int, int, int]] = None      # None = automatic (green/teal hues)
    down: Optional[tuple[int, int, int]] = None    # None = automatic (red hues)
    tolerance: float = 60.0


def hex_rgb(s: str) -> tuple[int, int, int]:
    s = s.strip().lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def masks(img: np.ndarray, colours: Colours = Colours()) -> tuple[np.ndarray, np.ndarray]:
    rgb = img[..., :3]
    if colours.up and colours.down:
        def near(c):
            d = rgb - np.array(c, dtype=np.int16)
            return (d.astype(np.int32) ** 2).sum(-1) <= colours.tolerance ** 2
        return near(colours.up), near(colours.down)
    # cheap integer pre-filter: saturated, not dark pixels only, then hue on those pixels
    mx8 = rgb.max(-1)
    mn8 = rgb.min(-1)
    delta8 = mx8.astype(np.int16) - mn8
    cand = (mx8 >= 84) & (delta8 >= 46) & (delta8 * 100 >= 38 * mx8.astype(np.int16))
    ys, xs = np.nonzero(cand)
    f = rgb[ys, xs].astype(np.float32) / 255.0
    r, g, b = f[:, 0], f[:, 1], f[:, 2]
    mx = f.max(-1)
    d = np.maximum(mx - f.min(-1), 1e-6)
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    up = np.zeros(rgb.shape[:2], bool)
    down = np.zeros(rgb.shape[:2], bool)
    hu = (hue >= 80) & (hue <= 200)
    hd = (hue <= 22) | (hue >= 330)
    up[ys[hu], xs[hu]] = True
    down[ys[hd], xs[hd]] = True
    bg = background(img)
    return _refine(rgb, up, bg, colours.tolerance), _refine(rgb, down, bg, colours.tolerance)


def background(img: np.ndarray) -> np.ndarray:
    """Most common colour of the image (sampled)."""
    s = img[::4, ::4, :3].reshape(-1, 3).astype(np.int32)
    packed = (s[:, 0] << 16) | (s[:, 1] << 8) | s[:, 2]
    v, n = np.unique(packed, return_counts=True)
    m = int(v[np.argmax(n)])
    return np.array([(m >> 16) & 255, (m >> 8) & 255, m & 255], dtype=np.int16)


def _refine(rgb: np.ndarray, m: np.ndarray, bg: np.ndarray, tol: float) -> np.ndarray:
    """Keep only pixels near the solid candle colour. Candles are opaque; volume bars and fills are blended toward
    the background, so among the frequent colours of this hue the candle colour is the one farthest from it."""
    rgb = rgb.astype(np.int16) if rgb.dtype != np.int16 else rgb
    px = rgb[m].astype(np.int32)
    if px.shape[0] < 50:
        return m
    packed = ((px[:, 0] >> 2) << 12) | ((px[:, 1] >> 2) << 6) | (px[:, 2] >> 2)     # 6 bits per channel
    v, n = np.unique(packed, return_counts=True)
    order = np.argsort(-n)
    cands = [int(v[i]) for i in order[:6] if n[i] >= 0.04 * px.shape[0]]
    if not cands:
        return m
    def rgbof(q):
        return np.array([((q >> 12) & 63) * 4 + 2, ((q >> 6) & 63) * 4 + 2, (q & 63) * 4 + 2], dtype=np.int32)
    # candles are spread across the plot; a logo, icon or button of the same hue sits in one place. Only colours
    # found in at least half as many 16-px columns as the most widespread one may be the candle colour.
    xs_all = np.nonzero(m)[1]
    spread = {q: np.unique(xs_all[packed == q] >> 4).size for q in cands}
    top = max(spread.values())
    cands = [q for q in cands if spread[q] >= 0.5 * top]
    best = max(cands, key=lambda q: float(((rgbof(q) - bg) ** 2).sum()))
    ref = rgbof(best)
    # Project each pixel on the background -> candle colour line. t = 1 is the solid colour, t = 0.5 a half-covered
    # edge pixel or a 50%-alpha volume bar. Keeping t >= 0.6 keeps edge pixels that are mostly candle (so edges are
    # not eroded) while dropping half-transparent volume bars and fills.
    v = (ref - bg.astype(np.int32)).astype(np.float32)
    vv = float((v * v).sum())
    if vv < 400:                      # candle colour too close to the background to separate
        d = ((rgb.astype(np.int32) - ref) ** 2).sum(-1)
        return m & (d <= (tol * 0.75) ** 2)
    ys, xs = np.nonzero(m)                     # only pixels that passed the hue test
    pr = rgb[ys, xs].astype(np.float32) - bg.astype(np.float32)
    t = (pr @ v) / vv
    perp = np.sqrt(np.maximum(0.0, (pr * pr).sum(-1) - t * t * vv))
    keep = (t >= 0.6) & (t <= 1.35) & (perp <= max(28.0, 0.3 * vv ** 0.5))
    out = np.zeros_like(m)
    out[ys[keep], xs[keep]] = True
    return out


def _erase_boxes(m: np.ndarray, boxes: Iterable[dict], pad: int = 3) -> None:
    H, W = m.shape
    for b in boxes:
        x0, y0 = max(0, int(b["x0"]) - pad), max(0, int(b["y0"]) - pad)
        x1, y1 = min(W, int(b["x1"]) + pad + 1), min(H, int(b["y1"]) + pad + 1)
        if x1 <= x0 or y1 <= y0:          # box outside this image (negative ends would wrap around)
            continue
        m[y0:y1, x0:x1] = False


def _erase_hlines(m: np.ndarray, frac: float = 0.2) -> list[int]:
    """Remove thin horizontal lines (last-price line, user lines). A pixel is 'thin' when the rows 3 above and
    3 below are empty in its column; a row with many thin pixels is a line and those pixels are cleared."""
    H, W = m.shape
    if H < 8:
        return []
    up = np.zeros_like(m)
    dn = np.zeros_like(m)
    up[3:] = m[:-3]
    dn[:-3] = m[3:]
    thin = m & ~up & ~dn
    rows = np.flatnonzero(thin.sum(1) > frac * W)
    for r in rows:
        # clear the whole row: a dot of a dotted price line that touches a candle is not "thin" there, and would
        # stretch that candle. A candle crossing the line loses one row, which the run joining bridges again.
        m[r, :] = False
    return [int(r) for r in rows]


def _runs(idx: np.ndarray, gap: int = 2) -> list[tuple[int, int]]:
    if idx.size == 0:
        return []
    br = np.flatnonzero(np.diff(idx) > gap + 1)
    starts = np.concatenate(([idx[0]], idx[br + 1]))
    ends = np.concatenate((idx[br], [idx[-1]]))
    return list(zip(starts.tolist(), ends.tolist()))


def find_candles(img: np.ndarray, *, plot: Optional[tuple[int, int, int, int]] = None,
                 text_boxes: Iterable[dict] = (), colours: Colours = Colours()) -> list[PixelCandle]:
    """plot = (x0, y0, x1, y1) region to search, exclusive end. Returns candles left to right."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = plot or (0, 0, W, H)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 20 or y1 - y0 < 20:
        return []
    out = _find(img[y0:y1, x0:x1], [{**b, "x0": b["x0"] - x0, "x1": b["x1"] - x0, "y0": b["y0"] - y0,
                                     "y1": b["y1"] - y0} for b in text_boxes], colours)
    for c in out:
        c.x0 += x0
        c.x1 += x0
        c.top += y0
        c.body_top += y0
        c.body_bottom += y0
        c.bottom += y0
    return out


def _find(img: np.ndarray, text_boxes: list[dict], colours: Colours) -> list[PixelCandle]:
    H, W = img.shape[:2]
    x0, y0, x1, y1 = 0, 0, W, H
    up, down = masks(img, colours)
    erased: set[int] = set()
    for m in (up, down):
        _erase_boxes(m, text_boxes)
        erased |= set(_erase_hlines(m))
    anym = up | down

    # volume baseline: bottom-most coloured row per column
    cols = np.flatnonzero(anym.any(0))
    baseline = None
    if cols.size > 20:
        bottoms = np.array([np.flatnonzero(anym[:, x])[-1] for x in cols])
        vals, counts = np.unique(bottoms, return_counts=True)
        best = vals[np.argmax(counts)]
        near = np.abs(bottoms - best) <= 1
        if near.sum() >= 0.3 * cols.size and best > y0 + 0.55 * (y1 - y0):
            baseline = int(best)

    per_col: dict[int, tuple[int, int, bool]] = {}
    for x in cols:
        best_seg = None
        for colour_up, m in ((True, up), (False, down)):
            ys = np.flatnonzero(m[:, x])
            if baseline is not None and ys.size:
                # cut the volume bar: the strictly contiguous run that ends on the baseline
                strict = _runs(ys, gap=0)
                if abs(strict[-1][1] - baseline) <= 1:
                    ys = ys[ys < strict[-1][0]]
            for a, b in _runs(ys):
                if best_seg is None or (b - a) > (best_seg[1] - best_seg[0]):
                    best_seg = (a, b, colour_up)
        if best_seg:
            per_col[int(x)] = best_seg

    # group columns into candles
    groups: list[list[int]] = []
    for x in sorted(per_col):
        a, b, u = per_col[x]
        if groups:
            px = groups[-1][-1]
            pa, pb, pu = per_col[px]
            if x == px + 1 and u == pu and a <= pb and b >= pa:
                groups[-1].append(x)
                continue
        groups.append([x])

    groups = _split_touching(groups, per_col)

    raw: list[PixelCandle] = []
    for g in groups:
        u = per_col[g[0]][2]
        m = up if u else down
        top = min(per_col[x][0] for x in g)
        bot = max(per_col[x][1] for x in g)
        sub = m[top:bot + 1, g[0]:g[-1] + 1]
        widths = sub.sum(1)
        wmax = widths.max() if widths.size else 0
        seen = True
        if len(g) >= 3 and wmax >= 3:
            wide = np.flatnonzero(widths >= max(2, 0.6 * wmax))
            bt, bb = top + int(wide[0]), top + int(wide[-1])
        elif len(g) == 2 and wmax == 2 and (widths < 2).any():
            wide = np.flatnonzero(widths >= 2)           # 2-px body with a 1-px wick
            bt, bb = top + int(wide[0]), top + int(wide[-1])
        else:
            bt, bb = top, bot
        if (bt, bb) == (top, bot) and len(g) >= 2 and not (widths < wmax).any():
            seen = False                                 # a solid bar: body and wick look the same
        raw.append(PixelCandle(g[0], g[-1], top, bt, bb, bot, u, seen))
    if not raw:
        return []

    # drop specks and blobs much wider than a candle (buttons, boxes, banners, outlined tags). Candles on a chart
    # always have empty columns between them, so a wide blob is never several candles merged together.
    tall = [c.width for c in raw if (c.bottom - c.top) >= 2]
    wmed = median(tall) if tall else 1
    out: list[PixelCandle] = []
    for c in raw:
        if c.width < max(1, 0.4 * wmed) and (c.bottom - c.top) < 2:
            continue
        if c.width > max(2.2 * wmed, wmed + 3):
            continue
        if (c.width < 0.6 * wmed and (c.body_top, c.body_bottom) == (c.top, c.bottom)
                and (rows := [r for r in erased if c.top <= r <= c.bottom])):
            # only the wick is left: the body was a 1-2 px doji lying on a price line that was erased with the line
            c.body_top, c.body_bottom, c.body_seen = min(rows), max(rows), True
        out.append(c)
    out.sort(key=lambda c: c.x0)
    out = _drop_slivers(out, wmed)
    out = _drop_edge_clusters(out)
    for _ in range(4):                      # junk next to junk shields itself: repeat until nothing changes
        kept = _drop_price_islands(out)
        if len(kept) == len(out):
            break
        out = kept
    return out


def _drop_slivers(pc: list[PixelCandle], wmed: float) -> list[PixelCandle]:
    """Drop thin bits squeezed between candles: pieces of moving-average lines, event markers (earnings "E",
    dividend "D") and anti-aliased edges. Candles sit at a regular spacing; a blob under half a candle wide whose
    centre is closer than 0.6 spacing to a full candle cannot be a candle of its own. A real thin candle (a doji
    whose body is hidden) sits on its own slot, about one spacing from its neighbours, and stays."""
    if wmed < 3 or len(pc) < 5:
        return pc
    full = [c for c in pc if c.width >= 0.6 * wmed]
    cx = [(c.x0 + c.x1) / 2 for c in full]
    gaps = [b - a for a, b in zip(cx, cx[1:]) if b > a]
    if len(gaps) < 4:
        return pc
    sp = median(gaps)
    out = []
    for c in pc:
        if c.width < 0.5 * wmed:
            m = (c.x0 + c.x1) / 2
            if any(abs(m - x) < 0.6 * sp for x in cx):
                continue
        out.append(c)
    return out


def _drop_edge_clusters(pc: list[PixelCandle]) -> list[PixelCandle]:
    """Drop a small group of blobs at the left or right end that is cut off from the candles by an empty stretch
    much wider than the candle spacing: badges, avatars and icons beside the plot (a round red badge split into
    thin columns looks like a row of candles). The chart's own candles run without such breaks."""
    if len(pc) < 20:
        return pc
    cx = [(c.x0 + c.x1) / 2 for c in pc]
    gaps = [b - a for a, b in zip(cx, cx[1:])]
    sp = median(gaps)
    big = max(10.0, 5 * sp)
    cuts = [i + 1 for i, g in enumerate(gaps) if g > big]
    if not cuts:
        return pc
    lo, hi = 0, len(pc)
    small = max(6, int(0.05 * len(pc)))
    h = median([max(1, c.bottom - c.top) for c in pc])

    def mid(cs):
        return median([(c.top + c.bottom) / 2 for c in cs])

    def far(group, near):
        # a cut-off group that also sits far above or below where the candles next to the cut are (badges at
        # the bottom of the plot), however many thin pieces it broke into, as long as it is under a quarter
        return len(group) <= len(pc) // 4 and abs(mid(group) - mid(near)) > 8 * h
    if cuts[0] <= small or far(pc[:cuts[0]], pc[cuts[0]:cuts[0] + 5]):
        lo = cuts[0]
    if (len(pc) - cuts[-1] <= small or far(pc[cuts[-1]:], pc[cuts[-1] - 5:cuts[-1]])) and cuts[-1] > lo:
        hi = cuts[-1]
    return pc[lo:hi]


def _split_touching(groups: list[list[int]], per_col: Optional[dict] = None) -> list[list[int]]:
    """Zoomed far out, many charts draw candles as solid bars with no empty column between them. Two neighbouring
    candles of the same colour then form one wider group. When most groups touch their neighbour, split each group
    into pieces of the usual candle width."""
    if len(groups) >= 20 and per_col:
        widths = [len(g) for g in groups]
        w0 = max(set(widths), key=widths.count)
        touching = sum(1 for a, b in zip(groups, groups[1:]) if b[0] == a[-1] + 1) / (len(groups) - 1)
        if touching < 0.5 and w0 <= 4:
            # a dense chart where most candles have gaps, but a steep run of same-colour candles touches (each
            # candle a little higher than the last): split such a run back into candles. A flat block (button,
            # box) has the same top and bottom in every column and stays whole, to be dropped as too wide.
            out: list[list[int]] = []
            for g in groups:
                k = round(len(g) / w0)
                if len(g) > max(2.2 * w0, w0 + 3) and k >= 2:
                    pieces = [g[round(i * len(g) / k):round((i + 1) * len(g) / k)] for i in range(k)]
                    spans = [(min(per_col[x][0] for x in pc), max(per_col[x][1] for x in pc)) for pc in pieces]
                    tops = [a for a, _ in spans]
                    bots = [b for _, b in spans]
                    if max(tops) - min(tops) >= 3 and max(bots) - min(bots) >= 3:
                        out += pieces
                        continue
                out.append(g)
            return out

    if len(groups) < 20:
        return groups
    touching = sum(1 for a, b in zip(groups, groups[1:]) if b[0] == a[-1] + 1) / (len(groups) - 1)
    if touching < 0.5:
        return groups
    widths = [len(g) for g in groups]
    w0 = max(set(widths), key=widths.count)              # the most common width is one candle
    out: list[list[int]] = []
    for g in groups:
        k = round(len(g) / w0)
        if k <= 1:
            out.append(g)
            continue
        step = len(g) / k
        out += [g[round(i * step):round((i + 1) * step)] for i in range(k)]
    return out


def _drop_price_islands(pc: list[PixelCandle]) -> list[PixelCandle]:
    """Drop 'candles' that do not belong to the price path: button borders (BUY/SELL panels), toolbar icons,
    dividend markers and toasts in candle colour. A blob is dropped when it is far from the price on both sides:
    from its nearest neighbours (±2) and from the median price of the 8 candles on each side. Real gaps and crashes
    stay, because the price continues from them on at least one side."""
    n = len(pc)
    if n < 8:
        return pc
    hs = sorted(c.bottom - c.top + 1 for c in pc)
    span = max(c.bottom for c in pc) - min(c.top for c in pc)
    far = 4 * max(hs[n // 2], 3)
    far_w = max(6 * max(hs[n // 2], 3), 0.12 * span)
    mids = [(c.top + c.bottom) / 2 for c in pc]

    def gap(a: PixelCandle, y: float) -> float:
        return max(a.top - y, y - a.bottom, 0)

    def med(v):
        v = sorted(v)
        return v[len(v) // 2] if v else None

    keep = []
    for i, c in enumerate(pc):
        near = [pc[j] for j in (i - 2, i - 1, i + 1, i + 2) if 0 <= j < n]
        if min(max(c.top - b.bottom, b.top - c.bottom, 0) for b in near) > far:
            continue
        left, right = med(mids[max(0, i - 8):i]), med(mids[i + 1:i + 9])
        sides = [gap(c, m) for m in (left, right) if m is not None]
        if sides and min(sides) > far_w:
            continue
        keep.append(c)
    return keep


def to_ohlc(pc: Sequence[PixelCandle], cal: Calibration) -> list[Candle]:
    """Pixel candle -> prices. Pixel row r covers y in [r, r+1). Charts fill a candle from its top price line to its
    bottom price line, so the high is the top edge of the first row and the low is the bottom edge of the last row."""
    out = []
    for c in pc:
        hi, lo = cal.price(c.top), cal.price(c.bottom + 1)
        bt, bb = cal.price(c.body_top), cal.price(c.body_bottom + 1)
        o, cl = (bb, bt) if c.up else (bt, bb)
        out.append(Candle(o, hi, lo, cl, x=c.x, width=c.width, body_seen=c.body_seen))
    return out


def chart_likeness(pc: Sequence[PixelCandle], cal: Optional[Calibration]) -> float:
    """0..1: how much this looks like a candlestick chart (used to auto-find the chart window).

    Real charts have many candles of one consistent width, evenly spaced, with real height, in both colours.
    Photos, video, noise and coloured UI blocks fail at least one of these."""
    if len(pc) < 8:
        return 0.0
    heights = sorted(c.bottom - c.top + 1 for c in pc)
    widths = sorted(c.width for c in pc)
    hmed, wmed = heights[len(heights) // 2], widths[len(widths) // 2]
    if hmed < 4:
        return 0.0
    same_w = sum(1 for w in widths if abs(w - wmed) <= max(1, 0.35 * wmed)) / len(widths)
    ups = sum(c.up for c in pc)
    both = min(ups, len(pc) - ups) / len(pc)
    xs = [c.x for c in pc]
    gaps = [b - a for a, b in zip(xs, xs[1:])]
    g = median(gaps)
    regular = sum(1 for d in gaps if abs(d - g) <= max(1.5, 0.35 * g)) / len(gaps) if g > 0 else 0
    if g < wmed + 1:                  # candles always have empty columns between them
        regular = 0.0
    score = (0.25 * min(1, len(pc) / 30) + 0.2 * min(1, both / 0.25) + 0.25 * regular + 0.15 * same_w)
    # price continuity: neighbouring candles of a real chart overlap in price (or nearly) almost always;
    # noise and scattered UI blobs do not
    cont = sum(1 for a, b in zip(pc, pc[1:]) if min(a.bottom, b.bottom) - max(a.top, b.top) >= -hmed) / (len(pc) - 1)
    if cont < 0.6:
        score *= 0.5
    if cal is not None and cal.n_labels >= 3:
        score += 0.15
    return round(min(1.0, score), 3)


# ------------------------------------------------------------------ line charts
def find_line(img: np.ndarray, *, plot: Optional[tuple[int, int, int, int]] = None,
              text_boxes: Iterable[dict] = (), bars: int = 200) -> list[PixelCandle]:
    """A line chart (one coloured price line, no candles) read as bars. The line is the coloured (non-grey) hue that
    covers the most columns of the plot; it must run across at least half of it. In each column the line's run
    nearest to the previous column is kept (so a moving average or marker of the same colour elsewhere is ignored).
    Columns are then grouped into about `bars` bars: open = the line at the bar's first column, close = at its last,
    high / low = the highest / lowest point of the line inside the bar. Returns [] when there is no such line."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = plot or (0, 0, W, H)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 60 or y1 - y0 < 40:
        return []
    sub = img[y0:y1, x0:x1, :3].astype(np.int16)
    mx, mn = sub.max(2), sub.min(2)
    sat = (mx - mn) >= 60
    for b in text_boxes:
        bx0, by0 = max(0, int(b["x0"]) - x0 - 3), max(0, int(b["y0"]) - y0 - 3)
        bx1, by1 = int(b["x1"]) - x0 + 3, int(b["y1"]) - y0 + 3
        if bx1 > 0 and by1 > 0:
            sat[by0:by1, bx0:bx1] = False
    if sat.sum() < 50:
        return []
    r, g, bl = sub[..., 0], sub[..., 1], sub[..., 2]
    hue = np.zeros(sat.shape, dtype=np.int16)
    d = np.maximum(mx - mn, 1)
    hr = ((g - bl) * 60 // d) % 360
    hg = (bl - r) * 60 // d + 120
    hb = (r - g) * 60 // d + 240
    hue = np.where(mx == r, hr, np.where(mx == g, hg, hb))
    bins = (hue // 30) % 12
    # candidate lines: one hue band of 1-3 neighbouring 30° bins (a line may fade from one colour to another).
    # Moving averages are smooth and the price line is jagged, so among lines crossing at least half the plot the
    # one with the most turning points wins.
    best = None
    for w_ in (1, 2, 3):
        for k in range(12):
            sel = np.zeros(12, dtype=bool)
            sel[[(k + j) % 12 for j in range(w_)]] = True
            m = sat & sel[bins]
            if int(m.any(0).sum()) < 0.5 * (x1 - x0):
                continue
            m &= ~_rows_mostly_filled(m)
            ys_k = _trace(m)
            if len(ys_k) < 0.5 * (x1 - x0):
                continue
            turns = _turns([(a + b) / 2 for _, (a, b) in sorted(ys_k.items())])
            score = len(ys_k) * (1 + turns)
            if best is None or score > best[0] * 1.15:      # a wider band must be clearly better to win
                best = (score, ys_k)
    if best is None:
        return []
    ys = best[1]
    xs = sorted(ys)
    if len(xs) < 0.5 * (x1 - x0):
        return []
    # the line is drawn a few pixels thick: the price sits on its centre, so trim half the thickness off each end
    th = int(np.median([ys[x][1] - ys[x][0] + 1 for x in xs]))
    half = max(0, (th - 1) // 2)
    ys = {x: (a + half, max(a + half, b - half)) for x, (a, b) in ys.items()}
    span = xs[-1] - xs[0] + 1
    w = max(2, int(round(span / bars)))
    out: list[PixelCandle] = []
    for s0 in range(xs[0], xs[-1] + 1, w):
        cols = [x for x in range(s0, s0 + w) if x in ys]
        if not cols:
            continue
        top = min(ys[x][0] for x in cols)
        bot = max(ys[x][1] for x in cols)
        yo = sum(ys[cols[0]]) / 2
        yc = sum(ys[cols[-1]]) / 2
        bt, bb = int(round(min(yo, yc))), int(round(max(yo, yc)))
        out.append(PixelCandle(cols[0] + x0, cols[-1] + x0, top + y0, bt + y0, bb + y0, bot + y0, yc <= yo))
    return out


def _trace(m: np.ndarray) -> dict[int, tuple[int, int]]:
    """Follow a line column by column: in each column the run nearest the previous column's position."""
    ys: dict[int, tuple[int, int]] = {}
    prev = None
    for x in range(m.shape[1]):
        rows = np.flatnonzero(m[:, x])
        if not rows.size:
            continue
        runs = _runs(rows, gap=1)
        run = (min(runs, key=lambda ab: abs((ab[0] + ab[1]) / 2 - prev)) if prev is not None
               else max(runs, key=lambda ab: ab[1] - ab[0]))
        ys[x] = run
        prev = (run[0] + run[1]) / 2
    return ys


def _turns(y: list[float], min_move: float = 3.0) -> int:
    """Turning points of a path, ignoring wiggles smaller than min_move pixels (zigzag count)."""
    turns, ext, d = 0, y[0] if y else 0.0, 0
    for v in y[1:]:
        if d >= 0 and v <= ext - min_move:
            turns += d > 0
            d, ext = -1, v
        elif d <= 0 and v >= ext + min_move:
            turns += d < 0
            d, ext = 1, v
        elif (d > 0 and v > ext) or (d < 0 and v < ext):
            ext = v
    return turns


def _rows_mostly_filled(m: np.ndarray) -> np.ndarray:
    """Rows coloured across most of the width (a price line or a horizontal drawing): masked out."""
    full = m.sum(1) >= 0.6 * m.shape[1]
    return np.repeat(full[:, None], m.shape[1], axis=1)

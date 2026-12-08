"""Price axis calibration and symbol / timeframe reading from OCR text.

OCR items are dicts: {"text", "x0", "y0", "x1", "y1", "conf"} in image pixels, y downward.
OCR text is untrusted: it is only parsed into numbers or matched against patterns, never executed or shown as HTML.
"""
from __future__ import annotations

import math
import re
from itertools import combinations
from statistics import median
from typing import Iterable, Optional

from .model import Calibration

_NUM = re.compile(r"^[-−–]?\d{1,3}(?:[,   ]\d{2,3})*(?:\.\d+)?$|^[-−–]?\d+(?:\.\d+)?$")


def parse_number(text: str) -> Optional[float]:
    t = text.strip().strip("[]()|{}<>'\"`")
    if re.fullmatch(r"[\dO,.\s]+", t or "x"):
        t = t.replace("O", "0")
    if not _NUM.match(t):
        return None
    t = t.replace("−", "-").replace("–", "-")
    t = re.sub(r"[,   ]", "", t)
    try:
        return float(t)
    except ValueError:
        return None


def _cx(it):
    return (it["x0"] + it["x1"]) / 2


def _cy(it):
    return (it["y0"] + it["y1"]) / 2


def axis_candidates(items: Iterable[dict], width: int) -> list[list[dict]]:
    """Numeric labels grouped into vertical columns, best column first."""
    nums = []
    for it in items:
        v = parse_number(it["text"])
        if v is not None and v > 0:
            nums.append({**it, "value": v})
    if not nums:
        return []
    nums.sort(key=lambda it: it["x1"])
    cols: list[list[dict]] = []
    for it in nums:
        h = max(4.0, it["y1"] - it["y0"])
        for col in cols:
            ref = median(x["x1"] for x in col)
            ref0 = median(x["x0"] for x in col)
            if abs(it["x1"] - ref) <= 1.2 * h or abs(it["x0"] - ref0) <= 1.2 * h:
                col.append(it)
                break
        else:
            cols.append([it])

    def rank(col):
        ys = [_cy(x) for x in col]
        spread = (max(ys) - min(ys)) if ys else 0
        edge = max(median(x["x1"] for x in col) / max(width, 1), 1 - median(x["x0"] for x in col) / max(width, 1))
        return (len({round(x["value"], 6) for x in col}) >= 3, len(col) * (0.5 + edge), spread)

    cols = [c for c in cols if len(c) >= 3]
    cols.sort(key=rank, reverse=True)
    return cols


def _fit(points, log: bool):
    xs = [p[0] for p in points]
    ys = [math.log(p[1]) if log else p[1] for p in points]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    b = my - a * mx
    if a == 0:
        return None
    res = [abs(y_px - ((math.log(v) if log else v) - b) / a) for y_px, v in points]
    return a, b, (sum(r * r for r in res) / n) ** 0.5, res


def grid_row(img, cy: float, h: float, x0: int, x1: int, bg) -> Optional[float]:
    """Charts draw a faint grey grid line exactly at each axis label. Find it within ±0.8 label heights of the
    label's OCR centre and return its y, or None if there is no grid line."""
    import numpy as np
    H = img.shape[0]
    r0, r1 = max(0, int(cy - 0.8 * h)), min(H, int(cy + 0.8 * h) + 1)
    if r1 - r0 < 2 or x1 - x0 < 40:
        return None
    band = img[r0:r1, x0:x1, :3].astype(np.int16)
    diff = np.abs(band - np.asarray(bg, dtype=np.int16)).sum(-1)
    grey = (band.max(-1) - band.min(-1)) < 40
    score = ((diff >= 6) & (diff <= 160) & grey).mean(1)
    best = int(np.argmax(score))
    if score[best] < 0.35:
        return None
    rows = [best]
    for d in (-1, 1):
        k = best + d
        while 0 <= k < len(score) and score[k] >= 0.6 * score[best]:
            rows.append(k)
            k += d
    if len(rows) > max(4, 0.25 * h):          # a thick band is not a grid line
        return None
    return r0 + sum(rows) / len(rows)          # a line drawn at round(y) occupies row round(y)


def find_border(img, cal: Calibration, bg) -> Optional[int]:
    """The vertical line between plot and price axis: a column within ~1.6 label heights of the labels whose pixels
    differ from the background over most of the labelled span."""
    import numpy as np
    y0, y1 = int(cal.label_top), int(cal.label_bottom)
    if y1 - y0 < 20:
        return None
    reach = int(1.6 * cal.label_h) + 2
    if cal.axis_side == "right":
        xs = range(cal.axis_x0 - 2, max(0, cal.axis_x0 - reach), -1)
    else:
        xs = range(cal.axis_x0 + 2, min(img.shape[1], cal.axis_x0 + reach))
    for x in xs:
        col = img[y0:y1, x, :3].astype(np.int16)
        diff = np.abs(col - np.asarray(bg, dtype=np.int16)).sum(-1)
        if ((diff >= 6) & ((col.max(-1) - col.min(-1)) < 40)).mean() >= 0.8:
            return x
    return None


def find_panel_edges(img, cal: Calibration, y_top: int, y_bot: int, bg) -> tuple[int, int]:
    """Tighten the plot's vertical extent to the separator lines of a toolbar above or a time axis below.

    A separator runs across the whole window, through the price-axis column too; grid lines stop at the axis.
    Rows are searched from just outside the outermost labels outward, the nearest line wins."""
    import numpy as np
    H, W = img.shape[:2]
    x0, x1 = int(0.04 * W), int(0.97 * W)
    bgv = np.asarray(bg, dtype=np.int16)

    def is_line(y: int) -> bool:
        row = img[y, x0:x1, :3].astype(np.int16)
        diff = np.abs(row - bgv).sum(-1)
        if (diff >= 6).mean() < 0.92:
            return False
        return float(np.abs(row - np.median(row, 0)).sum(-1).mean()) < 12     # one colour: a drawn line

    gap = max(3, int(0.3 * cal.label_step))
    top, bot = y_top, y_bot
    for y in range(int(cal.label_top) - gap, y_top - 1, -1):
        if 0 <= y < H and is_line(y):
            top = y + 1
            break
    for y in range(int(cal.label_bottom) + gap, y_bot):
        if 0 <= y < H and is_line(y):
            bot = y
            break
    return top, bot


def calibrate(items: Iterable[dict], width: int, img=None) -> Optional[Calibration]:
    """Fit price against pixel row from the price-axis labels. Robust to a few misread labels.
    With the image, each label is snapped to its grid line when one is found (exact, unlike OCR box centres)."""
    best: Optional[Calibration] = None
    bg = None
    if img is not None:
        from .extract import background
        bg = background(img)
    for col in axis_candidates(list(items), width)[:3]:
        pts = [(_cy(x), x["value"]) for x in col]
        if img is not None:
            side_right = median(_cx(x) for x in col) > width / 2
            gx0, gx1 = (int(0.04 * width), int(min(x["x0"] for x in col)) - 4) if side_right else \
                (int(max(x["x1"] for x in col)) + 4, int(0.96 * width))
            snapped = [grid_row(img, y, x["y1"] - x["y0"], gx0, gx1, bg) for (y, _), x in zip(pts, col)]
            if sum(s is not None for s in snapped) >= 3:
                pts = [(s if s is not None else y, v) for (y, v), s in zip(pts, snapped)]
        hts = [x["y1"] - x["y0"] for x in col]
        tol = max(2.0, 0.45 * median(hts))
        cand = None
        for log in (False, True):
            top = None
            for (y1, v1), (y2, v2) in combinations(pts, 2):
                if y1 == y2 or v1 == v2:
                    continue
                f1, f2 = (math.log(v1), math.log(v2)) if log else (v1, v2)
                a = (f1 - f2) / (y1 - y2)
                if a >= 0:          # prices must rise toward the top of the image
                    continue
                b = f1 - a * y1
                inl = [(y, v) for y, v in pts if abs(y - ((math.log(v) if log else v) - b) / a) <= tol]
                if top is None or len(inl) > len(top):
                    top = inl
            if not top or len({v for _, v in top}) < 3:
                continue
            fit = _fit(top, log)
            if fit is None:
                continue
            a, b, rms, _ = fit
            # linear is tried first; log replaces it only with more inliers or a clearly better fit
            if cand is None or len(top) > cand[0] or (len(top) == cand[0] and rms < cand[3] * 0.6 - 0.05):
                cand = (len(top), a, b, rms, log, top)
        if cand is None:
            continue
        n, a, b, rms, log, inl = cand
        ys = sorted(y for y, _ in inl)
        gaps = [q - p for p, q in zip(ys, ys[1:])]
        big = [g for g in gaps if g >= 0.6 * max(gaps)] if gaps else [0.0]
        x0 = int(min(x["x0"] for x in col))
        side = "right" if median(_cx(x) for x in col) > width / 2 else "left"
        cal = Calibration(a, b, log, n, round(rms, 3), x0 if side == "right" else int(max(x["x1"] for x in col)), side,
                          float(median(hts)), ys[0], ys[-1], float(median(big)))
        if best is None or (n, -rms) > (best.n_labels, -best.residual_px):
            best = cal
    if best is not None and img is not None:
        best.border_x = find_border(img, best, bg)
    return best


def last_price_tag(items: Iterable[dict], cal: Calibration, img, measured: float) -> Optional[float]:
    """The chart's own last-price tag on the price axis (a number on a coloured box, as TradingView and most
    platforms draw it). Used only when it sits within 12 px of where the measured last close is, its value is within
    1% of the measured close, and its box is coloured (not a plain grey grid label). Returns its value or None."""
    import numpy as np
    best = None
    y_meas = cal.y(measured)
    for it in items:
        v = parse_number(it["text"].replace("|", ""))
        if v is None or not measured or abs(v / measured - 1) > 0.01:
            continue
        if cal.axis_side == "right" and it["x0"] < cal.axis_x0 - 10:
            continue
        if cal.axis_side == "left" and it["x1"] > cal.axis_x0 + 10:
            continue
        cy = (it["y0"] + it["y1"]) / 2
        if abs(cy - y_meas) > 12 * max(1.0, img.shape[1] / 1600):
            continue
        x0, x1 = int(max(0, it["x0"] - 6)), int(min(img.shape[1], it["x1"] + 6))
        y0, y1 = int(max(0, it["y0"] - 3)), int(min(img.shape[0], it["y1"] + 3))
        box = img[y0:y1, x0:x1, :3].astype(np.int16)
        if box.size == 0:
            continue
        sat = ((box.max(-1) - box.min(-1)) >= 60).mean()
        if sat < 0.35:
            continue
        d = abs(cy - y_meas)
        if best is None or d < best[0]:
            best = (d, v)
    return best[1] if best else None


def calibration_ok(cal: Optional[Calibration]) -> bool:
    return bool(cal and cal.n_labels >= 3 and cal.residual_px <= 3.0)


# ------------------------------------------------------------------ symbol and timeframe
_TF = re.compile(r"^(?:(\d{1,3})\s*(s|m|min|h|H|D|W|M)?|(D|W|M))$")
_TF_MIN = {"s": 1 / 60, "m": 1, "min": 1, "h": 60, "H": 60, "D": 1440, "W": 10080, "M": 43200}
_SYM = re.compile(r"(?:NSE|BSE)\s*:\s*([A-Z][A-Z0-9&\-]{1,19})|^([A-Z][A-Z0-9&\-]{1,19})$")
_STOP = {"NSE", "BSE", "INR", "USD", "VOL", "LOG", "AUTO", "ADJ", "EXT", "UTC", "IST", "TRADINGVIEW", "THE", "AND",
         "BUY", "SELL", "O", "H", "L", "C", "D", "W", "M", "EMA", "SMA", "RSI", "MACD", "VWAP", "OPEN", "HIGH",
         "LOW", "CLOSE", "CHART", "ALERT", "REPLAY", "TRADE", "PUBLISH", "SAVE", "UNNAMED", "INDICATORS"}


def timeframe_minutes(tok: str) -> Optional[float]:
    tok = tok.strip()
    m = _TF.match(tok)
    if not m or tok.startswith("0"):
        return None
    if m.group(3):
        return _TF_MIN[m.group(3)]
    n = int(m.group(1))
    unit = m.group(2) or "m"          # TradingView shows minutes as a bare number ("15")
    if unit == "m" and n not in (1, 2, 3, 5, 10, 15, 30, 45, 60, 75, 120, 125, 180, 240):
        return None
    return n * _TF_MIN[unit]


def tf_label(minutes: Optional[float]) -> Optional[str]:
    if minutes is None:
        return None
    if minutes >= 43200:
        return f"{int(minutes // 43200)}M"
    if minutes >= 10080:
        return f"{int(minutes // 10080)}W"
    if minutes >= 1440:
        return f"{int(minutes // 1440)}D"
    if minutes >= 60 and minutes % 60 == 0:
        return f"{int(minutes // 60)}h"
    return f"{int(minutes)}m"


_INDEX_NAMES = {"nifty 50": "NIFTY", "nifty": "NIFTY", "nifty bank": "BANKNIFTY", "bank nifty": "BANKNIFTY",
                "nifty financial services": "FINNIFTY", "nifty fin service": "FINNIFTY", "nifty it": "NIFTYIT",
                "nifty midcap select": "MIDCPNIFTY", "nifty next 50": "NIFTYNEXT50", "india vix": "INDIAVIX",
                "nifty auto": "NIFTYAUTO", "nifty pharma": "NIFTYPHARMA", "nifty fmcg": "NIFTYFMCG",
                "nifty metal": "NIFTYMETAL", "nifty midcap 100": "NIFTYMIDCAP"}


def index_symbol(name: str) -> Optional[str]:
    """'Nifty 50 Index' -> 'NIFTY'. Only known NSE index names."""
    n = re.sub(r"\s+", " ", re.sub(r"\bindex\b", "", (name or "").lower())).strip()
    return _INDEX_NAMES.get(n)


def read_meta(items: Iterable[dict], height: int, title: str = "", known: Optional[set] = None) -> dict:
    """Symbol and timeframe from the chart's header text and the window title.

    Timeframe priority: a part of a separated header ("Name · 15 · NSE"), then a lone toolbar token with a unit
    ("15m", "1h", "1D"). Only the top 45% of the window is searched (the bottom has range buttons like "1D 5D")."""
    known = known or set()
    items = list(items)
    head = sorted((it for it in items if it["y1"] <= 0.45 * height), key=lambda it: (it["y0"], it["x0"]))
    texts = [title] + [it["text"] for it in head]
    tf_sep = tf_unit = None
    sep_score = -1
    cands = []
    for t in texts:
        if not t:
            continue
        for m in re.finditer(r"(?:NSE|BSE)\s*:\s*([A-Z][A-Z0-9&\-]{1,19})", t):
            cands.append((0, m.group(1)))
        # OCR sometimes reads the header's "·" as a hyphen: a hyphen with spaces around it separates too
        parts = [p.strip() for p in re.split(r"[·•|]|\s[-–]\s", t) if p.strip()]
        if len(parts) > 1:
            # the chart header ("Name · 1D · NSE") beats other separated text ("1• TradingRX" in a toolbar):
            # prefer one naming an exchange, then one with three or more parts
            sc = 2 * bool(re.search(r"\b(NSE|BSE|NFO|MCX|NASDAQ|NYSE)\b", t)) + (len(parts) >= 3)
            for p in parts:
                first = p.split()[0] if p.split() else ""
                tok = p if len(p.split()) == 1 else first
                bare = tok.isdigit()
                if bare and sc == 0:
                    continue                        # a bare number needs a real header around it
                if sc > sep_score and (v := timeframe_minutes(tok)) is not None:
                    tf_sep, sep_score = v, sc
                    break
            idx = index_symbol(parts[0])
            if idx:
                cands.append((0, idx))
        else:
            tok = t.strip()
            if tf_unit is None and re.fullmatch(r"\d{1,3}\s*(m|min|h|H|D|W|M)|[DWM]", tok):
                tf_unit = timeframe_minutes(tok.replace(" ", ""))
        for p in parts:
            for tok in p.split():
                tok = tok.strip("()[]")
                if _SYM.match(tok) and tok not in _STOP and not tok.isdigit():
                    cands.append((1 if tok in known else 2, tok))
    symbol = None
    if cands:
        cands.sort(key=lambda c: c[0])
        symbol = cands[0][1]
    tf = tf_sep if tf_sep is not None else tf_unit
    return {"symbol": symbol, "timeframe_min": tf, "timeframe": tf_label(tf),
            "nse_listed": bool(symbol and symbol in known)}

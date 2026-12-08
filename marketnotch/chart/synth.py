"""Synthetic charts with known ground truth, for tests and for checking accuracy.

`render()` draws TradingView-style candles, a right price axis, a header ("SYMBOL · TF · NSE"), optional volume
bars and a dashed last-price line, and returns the image plus the exact label boxes (a stand-in for OCR).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .model import Candle

THEMES = {
    "dark": {"bg": (19, 23, 34), "grid": (42, 46, 57), "text": (178, 181, 190), "up": (8, 153, 129), "down": (242, 54, 69)},
    "light": {"bg": (255, 255, 255), "grid": (240, 243, 250), "text": (19, 23, 34), "up": (8, 153, 129), "down": (242, 54, 69)},
    "classic": {"bg": (255, 255, 255), "grid": (235, 235, 235), "text": (60, 60, 60), "up": (38, 166, 154), "down": (239, 83, 80)},
}

_FONTS = ["/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Helvetica.ttc",
          "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf"]


def font(size: int):
    for f in _FONTS:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def walk(n: int, start: float = 1000.0, drift: float = 0.0, vol: float = 0.01, seed: int = 1) -> list[Candle]:
    rnd = random.Random(seed)
    out = []
    p = start
    for _ in range(n):
        o = p
        c = o * (1 + drift + rnd.gauss(0, vol))
        hi = max(o, c) * (1 + abs(rnd.gauss(0, vol * 0.5)))
        lo = min(o, c) * (1 - abs(rnd.gauss(0, vol * 0.5)))
        out.append(Candle(round(o, 2), round(hi, 2), round(lo, 2), round(c, 2)))
        p = c
    return out


def nice_step(span: float, n: int = 8) -> float:
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


@dataclass
class Rendered:
    image: np.ndarray
    ocr: list[dict]
    candles: list[Candle]
    x_centers: list[float]
    price_to_y: callable = field(repr=False)
    plot: tuple[int, int, int, int] = (0, 0, 0, 0)


def render(candles: Sequence[Candle], *, width: int = 1400, height: int = 800, theme: str = "dark",
           symbol: str = "RELIANCE", tf: str = "15", pitch: Optional[float] = None, body_frac: float = 0.7,
           wick: int = 1, volume: bool = True, price_line: bool = True, scale: int = 1, header: bool = True,
           log: bool = False, style: str = "candles", line_colour=(41, 98, 255)) -> Rendered:
    """style "line" draws a TradingView-style line chart of the closes (2 px, blue) instead of candles."""
    th = THEMES[theme]
    W, H = width * scale, height * scale
    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)
    axis_w, top, bottom = 80 * scale, 50 * scale, 40 * scale
    px0, px1, py0, py1 = 10 * scale, W - axis_w, top, H - bottom
    lo = min(c.low for c in candles)
    hi = max(c.high for c in candles)
    pad = (hi - lo) * 0.08
    lo, hi = lo - pad, hi + pad
    if log:
        flo, fhi = math.log(lo), math.log(hi)
        p2y = lambda p: py0 + (fhi - math.log(p)) / (fhi - flo) * (py1 - py0)
    else:
        p2y = lambda p: py0 + (hi - p) / (hi - lo) * (py1 - py0)
    n = len(candles)
    pitch = (pitch * scale) if pitch else (px1 - px0 - 40 * scale) / n
    bw = max(1, int(round(pitch * body_frac)))
    fnt = font(12 * scale)

    step = nice_step(hi - lo)
    ocr = []
    v = math.ceil(lo / step) * step
    while v <= hi:
        y = p2y(v)
        d.line([(px0, y), (px1, y)], fill=th["grid"])
        txt = f"{v:,.2f}" if step < 1 else f"{v:,.2f}" if v < 100 else f"{v:,.1f}" if step < 10 else f"{v:,.0f}"
        bb = d.textbbox((0, 0), txt, font=fnt)
        tw, tht = bb[2] - bb[0], bb[3] - bb[1]
        tx, ty = px1 + 8 * scale, y - tht / 2 - bb[1]
        if py0 + 4 < y < py1 - 4:
            d.text((tx, ty), txt, fill=th["text"], font=fnt)
            ocr.append({"text": txt, "x0": tx, "y0": y - tht / 2, "x1": tx + tw, "y1": y + tht / 2, "conf": 1.0})
        v += step

    vol_rnd = random.Random(7)
    xs = []
    for i, c in enumerate(candles):
        cx = px0 + 20 * scale + i * pitch + pitch / 2
        xs.append(cx)
        col = th["up"] if c.close >= c.open else th["down"]
        if volume and style != "line":
            vh = vol_rnd.uniform(0.03, 0.15) * (py1 - py0)
            vc = tuple(int(0.5 * a + 0.5 * b) for a, b in zip(col, th["bg"]))
            d.rectangle([cx - bw / 2, py1 - vh, cx + bw / 2 - 1, py1 - 1], fill=vc)
    if style == "line":
        d.line([(cx, p2y(c.close)) for cx, c in zip(xs, candles)], fill=line_colour, width=2 * scale)
    for cx, c in zip(xs, candles):
        if style == "line":
            break
        col = th["up"] if c.close >= c.open else th["down"]
        ww = wick * scale
        # canvas semantics: a fill from y0 to y1 covers rows round(y0) .. round(y1) - 1
        d.rectangle([round(cx - ww / 2), round(p2y(c.high)), round(cx - ww / 2) + ww - 1,
                     max(round(p2y(c.high)), round(p2y(c.low)) - 1)], fill=col)
        yt, yb = p2y(max(c.open, c.close)), p2y(min(c.open, c.close))
        d.rectangle([round(cx - bw / 2), round(yt), round(cx - bw / 2) + bw - 1, max(round(yt), round(yb) - 1)], fill=col)
    if price_line:
        last = candles[-1]
        col = th["up"] if last.close >= last.open else th["down"]
        y = round(p2y(last.close))
        for x in range(px0, px1, 6 * scale):
            d.line([(x, y), (x + 2 * scale, y)], fill=col, width=scale)
        txt = f"{last.close:,.2f}"
        bb = d.textbbox((0, 0), txt, font=fnt)
        tw, tht = bb[2] - bb[0], bb[3] - bb[1]
        d.rectangle([px1 + 2 * scale, y - tht / 2 - 4 * scale, W - 2 * scale, y + tht / 2 + 4 * scale], fill=col)
        d.text((px1 + 8 * scale, y - tht / 2 - bb[1]), txt, fill=(255, 255, 255), font=fnt)
        ocr.append({"text": txt, "x0": px1 + 8 * scale, "y0": y - tht / 2, "x1": px1 + 8 * scale + tw,
                    "y1": y + tht / 2, "conf": 1.0})
    if header:
        last = candles[-1]
        hdr = f"{symbol} · {tf} · NSE"
        hf = font(14 * scale)
        d.text((px0 + 4 * scale, 12 * scale), hdr, fill=th["text"], font=hf)
        bb = d.textbbox((px0 + 4 * scale, 12 * scale), hdr, font=hf)
        ocr.append({"text": hdr, "x0": bb[0], "y0": bb[1], "x1": bb[2], "y1": bb[3], "conf": 1.0})
        col = th["up"] if last.close >= last.open else th["down"]
        leg = f"O{last.open:,.2f} H{last.high:,.2f} L{last.low:,.2f} C{last.close:,.2f}"
        lx = bb[2] + 20 * scale
        d.text((lx, 12 * scale), leg, fill=col, font=hf)
        lb = d.textbbox((lx, 12 * scale), leg, font=hf)
        ocr.append({"text": leg, "x0": lb[0], "y0": lb[1], "x1": lb[2], "y1": lb[3], "conf": 1.0})
    return Rendered(np.asarray(img), ocr, list(candles), xs, p2y, (px0, py0, px1, py1))

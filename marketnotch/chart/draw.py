"""Draw a reading onto an image (PIL). Used to check overlay alignment against real screenshots and by
`marketnotch read --annotate`. The live overlay draws the same shapes from `shapes()`.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image, ImageDraw

from .bias import rs
from .synth import font

BULL = (38, 194, 129)
BEAR = (240, 70, 80)
LEVEL_S = (66, 165, 245)
LEVEL_R = (255, 167, 38)
FVG_BULL = (0, 188, 212)
FVG_BEAR = (236, 64, 122)
OB_BULL = (76, 175, 80)
OB_BEAR = (244, 67, 54)
KEY_ZONE = (41, 98, 255)
BRK_BULL = (0, 150, 136)
BRK_BEAR = (255, 112, 67)
EMA20 = (255, 213, 79)
EMA50 = (171, 71, 188)


# The two switches in the notch. Each turns on a group of drawings:
#   smc = Smart Money Concept: structure breaks (BOS / CHoCH), order blocks, breaker blocks, fair value gaps,
#         liquidity (equal highs / lows, sweeps) and premium / discount of the dealing range
#   msw = Institutional zones (major horizontal zones, see zones.major_zones)
LAYERS = {"smc": "Smart Money Concept (SMC)", "msw": "Institutional Zone (MSW)", "pat": "Patterns",
          "range": "Likely range", "simple": "Simple view", "labels": "Labels"}
DEFAULT_LAYERS = ["smc", "msw", "pat", "range"]
GROUPS = {"smc": {"ob", "breaker", "fvg", "bos", "choch", "liq", "pd", "ladder", "inv", "sess"}, "msw": {"inst", "ladder"},
          "pat": {"chart_pat", "candle_pat"}, "range": {"cone"}}
PAT_BULL = (0, 200, 150)
PAT_BEAR = (255, 99, 132)
PAT_NEU = (179, 136, 255)
# Finer layers stay available to the CLI (`marketnotch read --annotate`): levels, breaker, fvg, swings, ema.


def price_y(r: dict, price: float):
    """Pixel row of a price on this reading's axis, or None."""
    import math
    c = r.get("calibration") or {}
    if not c.get("slope") or not price or price <= 0:
        return None
    v = math.log(price) if c.get("log") else price
    return (v - c["intercept"]) / c["slope"]


def shapes(r: dict, *, ppt: float = 1.0, show_filled: bool = False, emas: bool = False,
           per_side: int = 2, measure=None, layers=None) -> list[dict]:
    """Device-independent drawing list in image pixels. Kinds: rect, line, text, polyline.
    ppt = image pixels per point (2 on Retina), used for label sizes and spacing. alpha is 0..1.
    measure(text, size_pt) -> width in points, from the real font; a character-count estimate is used without it.
    Active zones are solid; filled FVGs and mitigated OBs are faded and dashed and end where they were hit."""
    if r.get("status") != "ok":
        return []
    on = set(DEFAULT_LAYERS if layers is None else layers) | ({"ema"} if emas else set())
    simple = "simple" in on
    # words on the chart (zone names, BOS / CHoCH, pattern names, prices) only when "Labels" is switched on: by
    # default the chart shows colours and shapes only, readable at a glance
    words = "labels" in on or layers is None
    for g in list(on):
        on |= GROUPS.get(g, set())
    if simple:
        # Simple view: only the nearest support and resistance (bands and tags), where the trend would change,
        # and a candlestick pattern on the last candle. Everything else is left off.
        on = {"ladder", "inv", "near_bands", "candle_pat", "sess", "cone"}
    out: list[dict] = []
    placed: list[tuple[float, float, float, float]] = []
    x_start = r["plot"][0]
    x_end = r["plot"][2]
    bars = r.get("bars") or r["candles"]          # zone indices refer to the bars the SMC rules used
    n = len(bars)

    def label(x, y, text, col, alpha=1.0, anchor="left", size=10.5, prefer=1):
        tw = measure(text, size) if measure else len(text) * size * 0.56
        w = tw * ppt + 8 * ppt
        h = size * 1.45 * ppt
        x0 = x - (w if anchor == "right" else w / 2 if anchor == "center" else 0)
        for k in range(6):
            yy = y + prefer * k * (h + 1)
            box = (x0, yy, x0 + w, yy + h)
            if all(box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3] for b in placed):
                placed.append(box)
                out.append({"kind": "text", "x": x0 + 4 * ppt, "y": yy + 0.15 * h, "text": text, "color": col,
                            "alpha": alpha, "size": size, "bg": (box[0], box[1], box[2], box[3])})
                return
        # no free slot: skip the label rather than overlap

    def zone(z, colours):
        col = colours[0] if z["direction"] == "bull" else colours[1]
        active = z["status"] in ("fresh", "partial", "retested")
        y0, y1 = min(z["y_top"], z["y_bottom"]), max(z["y_top"], z["y_bottom"])
        x1 = x_end
        if not active and z.get("filled_index") is not None:
            fi = z["filled_index"] - (len(r.get("_all_candles", [])) - n if r.get("_all_candles") else 0)
            if 0 <= fi < n:
                x1 = bars[fi]["x"]
        # levels more than 2 typical candles from price held less often (evidence.CHANCE): drawn quieter, "far"
        lc, a_ = r.get("last_close"), r.get("atr_candle") or r.get("atr")
        far = bool(lc and a_ and min(abs(lc - z["top"]), abs(lc - z["bottom"])) > 2 * a_
                   and not (z["bottom"] <= lc <= z["top"]))
        k = 0.55 if far else 1.0
        out.append({"kind": "rect", "x0": z["x"], "y0": y0, "x1": x1, "y1": max(y1, y0 + ppt), "color": col,
                    "alpha": (0.20 if active else 0.06) * k, "border": (0.85 if active else 0.3) * k,
                    "dashed": not active})
        status = "" if z["status"] == "fresh" else f" · {z['status']}"
        label(z["x"] + 2 * ppt, y0 + 1 * ppt, z["label"] + status + (" · far" if far else ""), col,
              (0.92 if active else 0.6) * (0.8 if far else 1.0), prefer=1)

    last_px = r.get("last_close")
    hs = [b["high"] for b in bars] or [0]
    ls_ = [b["low"] for b in bars] or [0]
    reach = 0.3 * (max(hs) - min(ls_))           # zones further than 30% of the price range on screen are not drawn

    def pick(zs, statuses, k):
        """Per direction, the k zones nearest to price on their own side: bullish zones at or below price (where
        it could find support), bearish zones at or above it. Far-away and wrong-side zones are not drawn."""
        res = []
        for d in ("bull", "bear"):
            cand = [z for z in zs if z["direction"] == d and z["status"] in statuses]
            if last_px is not None:
                if d == "bull":
                    cand = sorted((z for z in cand if z["bottom"] <= last_px and last_px - z["top"] <= reach),
                                  key=lambda z: last_px - z["top"])
                else:
                    cand = sorted((z for z in cand if z["top"] >= last_px and z["bottom"] - last_px <= reach),
                                  key=lambda z: z["bottom"] - last_px)
            res += cand[:k] if last_px is not None else cand[-k:]
        return res

    fv = r["fvgs"] if "fvg" in on else []
    ob = r["obs"] if "ob" in on else []
    bb = r.get("breakers", []) if "breaker" in on else []
    iz = r.get("inst", []) if "inst" in on else []
    lc0 = r.get("last_close")
    if lc0 and len(iz) > 4:
        # only the zones that matter now: price inside, and the 2 nearest above and below (the notch counts all)
        inside = [z for z in iz if z["bottom"] <= lc0 <= z["top"]]
        below = sorted((z for z in iz if z["top"] < lc0), key=lambda z: lc0 - z["top"])[:2]
        above = sorted((z for z in iz if z["bottom"] > lc0), key=lambda z: z["bottom"] - lc0)[:2]
        iz = inside + below + above
    pal = {"OB": (OB_BULL, OB_BEAR), "FVG": (FVG_BULL, FVG_BEAR), "Breaker": (BRK_BULL, BRK_BEAR),
           "Zone": (KEY_ZONE, KEY_ZONE)}
    # premium / discount of the dealing range: faint shading from the range start to the right edge
    dr = r.get("dealing_range") if "pd" in on else None
    if dr:
        for y0, y1, col, name in ((dr["y_high"], dr["y_eq"], BEAR, "Premium"), (dr["y_eq"], dr["y_low"], BULL, "Discount")):
            out.append({"kind": "rect", "x0": dr["x"], "y0": min(y0, y1), "x1": x_end, "y1": max(y0, y1), "color": col,
                        "alpha": 0.05, "border": 0.0, "dashed": False})
        out.append({"kind": "line", "x0": dr["x"], "y0": dr["y_eq"], "x1": x_end, "y1": dr["y_eq"], "color": (190, 190, 200),
                    "alpha": 0.7, "width": 1.0, "dashed": True})
        label(x_end - 2 * ppt, dr["y_eq"] - 15 * ppt, "EQ 50%", (190, 190, 200), 0.85, anchor="right", prefer=-1)
    # key zones first, underneath everything: solid bands from their first touch to the right edge
    for z in iz:
        y0, y1 = min(z["y_top"], z["y_bottom"]), max(z["y_top"], z["y_bottom"])
        out.append({"kind": "rect", "x0": z["x"], "y0": y0, "x1": x_end, "y1": max(y1, y0 + ppt), "color": KEY_ZONE,
                    "alpha": 0.38, "border": 0.0, "dashed": False})
        label(z["x"] + 2 * ppt, y0 + 1 * ppt, z["label"], KEY_ZONE, 0.9, prefer=1)
    if "near_bands" in on and r.get("last_close"):
        from .plain import levels_near
        for z, sup in zip(levels_near(r)[1:], (True, False)):
            if z and z.get("y_top") is not None:
                col = (46, 160, 110) if sup else (210, 70, 80)
                y0, y1 = min(z["y_top"], z["y_bottom"]), max(z["y_top"], z["y_bottom"])
                out.append({"kind": "rect", "x0": z["x"], "y0": y0, "x1": x_end, "y1": max(y1, y0 + ppt), "color": col,
                            "alpha": 0.22, "border": 0.7, "dashed": False})
    # level ladder: the nearest tested support below and resistance above, as tags on the right edge, with the
    # distance from price and the grade from the level's size and distance (evidence.CHANCE); plus the price that would change
    # the main trend, as a thin dashed line
    if "ladder" in on and r.get("last_close"):
        from .plain import levels_near
        from .evidence import grade
        _, bel, abv = levels_near(r)
        lc = r["last_close"]
        for z, sup in ((bel, True), (abv, False)):
            if not z:
                continue
            g = grade(z, lc, r.get("atr_candle") or r.get("atr"))[0]
            edge = z["top"] if sup else z["bottom"]
            y = z["y_top"] if sup else z["y_bottom"]
            if y is None:
                continue
            txt = f"{'Support' if sup else 'Resistance'} {rs(edge)} {(edge / lc - 1) * 100:+.1f}% · {g}"
            col = (46, 160, 110) if sup else (210, 70, 80)
            out.append({"kind": "line", "x0": x_end - 60 * ppt, "y0": y, "x1": x_end, "y1": y, "color": col,
                        "alpha": 1.0, "width": 2.0, "dashed": False})
            label(x_end - 2 * ppt, y + (2 * ppt if sup else -16 * ppt), txt, col, 0.95, anchor="right",
                  prefer=1 if sup else -1)
    inv = r.get("invalidation") if "inv" in on else None
    if inv and inv.get("y") is not None:
        call = (r.get("structure") or {}).get("call")
        col = (160, 160, 175)
        out.append({"kind": "line", "x0": inv["x"], "y0": inv["y"], "x1": x_end, "y1": inv["y"], "color": col,
                    "alpha": 0.8, "width": 1.0, "dashed": True})
        word = "Uptrend ends below" if call == "bullish" else "Downtrend ends above"
        label(x_end - 2 * ppt, inv["y"] + (2 * ppt if call == "bullish" else -16 * ppt), f"{word} {rs(inv['price'])}",
              col, 0.85, anchor="right", size=9.5, prefer=1 if call == "bullish" else -1)

    # the user's own alerts on this symbol (set in the notch): a thin line with a bell, always drawn
    for al in r.get("alerts") or []:
        y = price_y(r, al["price"])
        if y is None or not (r["plot"][1] <= y <= r["plot"][3]):
            continue
        col = (255, 200, 60)
        out.append({"kind": "line", "x0": x_start, "y0": y, "x1": x_end, "y1": y, "color": col, "alpha": 0.7,
                    "width": 1.0, "dashed": True})
        label(x_start + 4 * ppt, y - 15 * ppt, f"🔔 {rs(al['price'])}", col, 0.9, size=9, prefer=-1)

    # likely range: a faint fan from the last close, where the close has usually been 1..10 candles later
    # (the middle 70% of this chart's own moves; inside 72% of the time on NSE history, see cone.py)
    cn = r.get("cone") if "cone" in on else None
    if cn and cn.get("points"):
        xmax = r["plot"][2] - 2 * ppt
        pts = [p for p in cn["points"] if p["x"] <= xmax]
        if len(pts) >= 2:
            col = (150, 160, 255)
            upper = [(cn["x0"], cn["y0"])] + [(p["x"], p["y_hi"]) for p in pts]
            lower = [(p["x"], p["y_lo"]) for p in pts][::-1]
            out.append({"kind": "poly", "points": upper + lower, "color": col, "alpha": 0.13})
            out.append({"kind": "polyline", "points": upper, "color": col, "alpha": 0.55, "width": 1.0})
            out.append({"kind": "polyline", "points": [(cn["x0"], cn["y0"])] + lower[::-1], "color": col,
                        "alpha": 0.55, "width": 1.0})
            e = pts[-1]
            label(e["x"], e["y_hi"] - 16 * ppt, f"Likely range {rs(e['lo'])}–{rs(e['hi'])}", col, 0.85,
                  anchor="right", size=9, prefer=-1)

    # the last official NSE session's high and low (intraday charts of NSE stocks only, see pipeline)
    ss = r.get("session") if "sess" in on else None
    if ss:
        y_top, y_bot = r["plot"][1], r["plot"][3]
        for key, word in (("high", "high"), ("low", "low")):
            y = ss.get(f"y_{key}")
            if y is None or not (y_top <= y <= y_bot):
                continue
            col = (120, 170, 230)
            out.append({"kind": "line", "x0": x_start, "y0": y, "x1": x_end, "y1": y, "color": col,
                        "alpha": 0.55, "width": 1.0, "dashed": True})
            label(x_start + 4 * ppt, y + (-15 * ppt if key == "high" else 2 * ppt),
                  f"Last session {word} {rs(ss[key])}", col, 0.8, size=9, prefer=-1 if key == "high" else 1)

    if show_filled:
        for z in pick(fv, ("filled",), 1) + pick(ob, ("mitigated",), 1):
            zone(z, pal[z["kind"]])
    # main-structure OBs (up to per_side a side), then the latest minor (internal) OB a side
    for z in pick([z for z in ob if z.get("scope", "swing") != "internal"], ("fresh",), per_side):
        zone(z, pal["OB"])
    for z in pick([z for z in ob if z.get("scope") == "internal"], ("fresh",), 1):
        zone(z, pal["OB"])
    for z in pick(bb, ("fresh", "mitigated"), 1):
        zone(dict(z, status="fresh" if z["status"] == "fresh" else "retested"), pal["Breaker"])
    for z in pick(fv, ("fresh", "partial"), per_side):
        zone(z, pal["FVG"])

    # liquidity: only the nearest resting pool on each side of price, and sweeps among the last 30 candles
    liq = r.get("liquidity", []) if "liq" in on else []
    last = r.get("last_close")
    pools = []
    if last is not None:
        above = [q for q in liq if q["status"] == "resting" and q["kind"] == "EQH" and q["price"] >= last]
        below = [q for q in liq if q["status"] == "resting" and q["kind"] == "EQL" and q["price"] <= last]
        pools += [min(above, key=lambda q: q["price"])] if above else []
        pools += [max(below, key=lambda q: q["price"])] if below else []
    n_all = n                                   # liquidity indices are bar indices
    pools += [q for q in liq if q["status"] == "swept" and q["at"] is not None and q["at"] >= n_all - 30]
    for q in pools:
        col = (255, 193, 7)
        x1 = q["x_at"] if q["status"] == "swept" and q["x_at"] else x_end
        out.append({"kind": "line", "x0": q["x0"], "y0": q["y"], "x1": x1, "y1": q["y"], "color": col,
                    "alpha": 0.9, "width": 1.2, "dashed": True})
        name = f"{q['kind']} {'swept' if q['status'] == 'swept' else 'liquidity'}"
        up = q["kind"] == "EQH"
        label(x1 - 2 * ppt, q["y"] + (-15 * ppt if up else 2 * ppt), "$ " + name, col, 0.9, anchor="right",
              prefer=-1 if up else 1)

    for l in (r["levels"] if "levels" in on else []):
        col = LEVEL_S if l["kind"] == "support" else LEVEL_R
        out.append({"kind": "line", "x0": x_start, "y0": l["y"], "x1": x_end, "y1": l["y"], "color": col,
                    "alpha": 0.85, "width": 1.25, "dashed": True})
        txt = f"{'S' if l['kind'] == 'support' else 'R'} {rs(l['price'])}" + (f" ×{l['touches']}" if l["touches"] > 1 else "")
        if l.get("was"):
            txt += f" (was {'R' if l['was'] == 'resistance' else 'S'})"
        label(x_end - 2 * ppt, l["y"] - 15 * ppt, txt, col, anchor="right", prefer=-1)

    # structure breaks: the last 3 of the main structure (bold), and the small-swing (internal) breaks after the
    # last main break, at most 2 (thin, dashed, small label), which show the pullback inside the trend
    evs = [e for e in r["events"] if ("bos" if e["kind"] == "BOS" else "choch") in on]
    main = [e for e in evs if e.get("scope", "swing") == "swing"]
    after = main[-1]["index"] if main else -1
    minor = [e for e in evs if e.get("scope") == "internal" and e["index"] > after]
    for e, big in [(e, True) for e in main[-3:]] + [(e, False) for e in minor[-2:]]:
        col = BULL if e["direction"] == "bull" else BEAR
        out.append({"kind": "line", "x0": e["x0"], "y0": e["y"], "x1": e["x1"], "y1": e["y"], "color": col,
                    "alpha": 0.95 if big else 0.7, "width": 1.8 if big else 1.0, "dashed": not big})
        up = e["direction"] == "bull"
        label((e["x0"] + e["x1"]) / 2, e["y"] + (-16 * ppt if up else 2 * ppt), e["kind"] if big else "minor " + e["kind"],
              col, 0.95 if big else 0.75, anchor="center", size=10.5 if big else 9, prefer=-1 if up else 1)

    for s_ in (r["swings"][-8:] if "swings" in on else []):
        if not s_["label"]:
            continue
        col = BULL if s_["label"] in ("HH", "HL") else BEAR
        hi = s_["kind"] == "high"
        label(s_["x"], s_["y"] + (-17 * ppt if hi else 3 * ppt), s_["label"], col, 0.9, anchor="center", size=9.5,
              prefer=-1 if hi else 1)

    # chart patterns: the outline through their swing points, the neckline / trend lines, and a name label
    # only the first (most relevant) pattern, drawn faint so it never hides the candles; the zig-zag outline only
    # when labels are on, since without its name it reads as stray lines
    for p in ((r.get("patterns") or [])[:1] if "chart_pat" in on else []):
        col = {"bull": PAT_BULL, "bear": PAT_BEAR}.get(p["direction"], PAT_NEU)
        pts = p.get("points_px") or []
        if len(pts) > 1 and words:
            out.append({"kind": "polyline", "points": pts, "color": col, "alpha": 0.5, "width": 1.1})
        for key in ("line_px", "upper_px", "lower_px"):
            ln = p.get(key)
            if ln:
                out.append({"kind": "line", "x0": ln[0][0], "y0": ln[0][1], "x1": ln[1][0], "y1": ln[1][1],
                            "color": col, "alpha": 0.6, "width": 1.1, "dashed": key == "line_px"})
        anchor = pts[-1] if pts else (p.get("upper_px") or [[x_end, 0]])[-1]
        top = p["direction"] != "bull"
        label(anchor[0], anchor[1] + (-18 * ppt if top else 4 * ppt), f"{p['name']} · {p['status']}", col,
              anchor="center", prefer=-1 if top else 1)
    cp = r.get("candle_pattern") if "candle_pat" in on else None
    if cp:
        col = {"bull": PAT_BULL, "bear": PAT_BEAR}.get(cp["direction"], PAT_NEU)
        below = cp["direction"] == "bull"
        label(cp["x"], cp["y_low"] + 4 * ppt if below else cp["y_high"] - 18 * ppt, cp["name"], col, anchor="center",
              size=9.5, prefer=1 if below else -1)

    if "ema" in on:
        for key, col in (("ema20_px", EMA20), ("ema50_px", EMA50)):
            pts = r.get(key) or []
            if len(pts) > 1:
                out.append({"kind": "polyline", "points": pts, "color": col, "alpha": 0.7, "width": 1.2})
    # labels on top of every box and line (they were placed in priority order above)
    return [s for s in out if s["kind"] != "text"] + ([s for s in out if s["kind"] == "text"] if words else [])


def annotate(img: np.ndarray, r: dict, scale: float = 1.0, candles: bool = False, ppt: float = 0,
             layers=None) -> Image.Image:
    """Draw shapes on a copy of the image. scale = pixels per shape unit (shape units are image pixels)."""
    base = Image.fromarray(img[..., :3]).convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    k = scale
    ppt = ppt or (2.0 if img.shape[1] > 1800 else 1.0)
    fs = {}

    def f(sz):
        if sz not in fs:
            fs[sz] = font(int(round(sz * ppt)))
        return fs[sz]

    if candles:
        for c in r.get("candle_px", []):
            d.rectangle([c["x0"], c["top"], c["x1"], c["bottom"]], outline=(255, 255, 0, 200))
    def measure(t, sz):
        bb = f(sz).getbbox(t)
        return (bb[2] - bb[0]) / ppt

    for s in shapes(r, ppt=ppt, measure=measure, layers=layers):
        col = s["color"]
        a = int(255 * s.get("alpha", 1))
        if s["kind"] == "rect":
            d.rectangle([s["x0"] * k, s["y0"] * k, s["x1"] * k, s["y1"] * k], fill=col + (a,),
                        outline=col + (int(255 * s.get("border", 0.6)),), width=max(1, int(k)))
        elif s["kind"] == "line":
            w = max(1, int(s.get("width", 1) * k * 1.5))
            if s.get("dashed"):
                x = s["x0"] * k
                while x < s["x1"] * k:
                    d.line([(x, s["y0"] * k), (min(x + 10, s["x1"] * k), s["y1"] * k)], fill=col + (a,), width=w)
                    x += 18
            else:
                d.line([(s["x0"] * k, s["y0"] * k), (s["x1"] * k, s["y1"] * k)], fill=col + (a,), width=w)
        elif s["kind"] == "poly":
            d.polygon([(x * k, y * k) for x, y in s["points"]], fill=col + (a,))
        elif s["kind"] == "polyline":
            d.line([(x * k, y * k) for x, y in s["points"]], fill=col + (a,), width=max(1, int(2 * k)))
        elif s["kind"] == "text":
            ft = f(s.get("size", 11))
            if s.get("bg"):
                b = s["bg"]
                d.rounded_rectangle([b[0] * k, b[1] * k, b[2] * k, b[3] * k], radius=int(3 * ppt),
                                    fill=col + (int(235 * s.get("alpha", 1)),))
            d.text((s["x"] * k, s["y"] * k), s["text"], fill=(255, 255, 255, int(255 * min(1, a + 0.3))), font=ft)
    return Image.alpha_composite(base, layer).convert("RGB")

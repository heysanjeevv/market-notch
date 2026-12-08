"""One frame in, one reading out. Pure Python + numpy: no screen access, no AI. Every number comes from here."""
from __future__ import annotations

from statistics import median

import time
from typing import Iterable, Optional

import numpy as np

from . import axis, nse
from .bias import rs, score
from .extract import Colours, chart_likeness, find_candles, find_line, to_ohlc
from .indicators import atr, ema
from .model import Calibration, to_dict
from .patterns import candle_patterns, chart_patterns
from .structure import events, swing_k, swings
from .zones import breakers, dealing_range, leg_range, fvgs, levels, liquidity, major_zones, order_blocks, zone_hit

MIN_CANDLES = 12
CHART_LIKENESS_MIN = 0.55


def text_boxes(ocr: list[dict]) -> list[dict]:
    """OCR boxes worth erasing before candle search. Vision sometimes reads a row of volume bars or candles as one
    long 'word' with a tall box, or a small candle as "-" or "|"; erasing those would cut candles. So only boxes of
    normal text height, read with some confidence, holding at least two letters or digits are erased."""
    hs = sorted(it["y1"] - it["y0"] for it in ocr)
    if not hs:
        return []
    med = hs[len(hs) // 2]
    return [it for it in ocr if (it["y1"] - it["y0"]) <= 2.2 * med and it.get("conf", 1) >= 0.3
            and sum(ch.isalnum() for ch in it["text"]) >= 2]


def _ev_text(e, n) -> str:
    ago = n - 1 - e.index
    return (f"{e.kind} {'up' if e.direction == 'bull' else 'down'} at {rs(e.level)}, "
            f"{ago} candle{'s' if ago != 1 else ''} ago")


def structure_call(trend, ev, n, internal_trend=None, internal_ev=None) -> dict:
    """The market-structure call shown in the notch. It comes from the main (swing) structure: bullish after a
    bullish BOS/CHoCH of the big swings, bearish after a bearish one. Before any main break, the small (internal)
    swings decide and the call says so. When the small swings broke the other way, that is a pullback inside the
    trend, shown as a note: it does not flip the call. Python rules only."""
    internal_ev = internal_ev or []
    word = {"bull": "bullish", "bear": "bearish"}
    if trend in word and ev:
        why = f"main {_ev_text(ev[-1], n)}"
        pull = None
        if internal_trend in word and internal_trend != trend and internal_ev:
            pull = f"pullback: small-swing {_ev_text(internal_ev[-1], n)}"
            why += " · " + pull
        return {"call": word[trend], "level": "main", "why": why, "pullback": pull}
    if internal_trend in word and internal_ev:
        return {"call": word[internal_trend], "level": "internal", "pullback": None,
                "why": f"small swings only (no main break on screen): {_ev_text(internal_ev[-1], n)}"}
    return {"call": "neutral", "level": None, "pullback": None, "why": "no break of structure on screen yet"}


def smc_checklist(trend, last, dr, hit, liq) -> dict:
    """The Smart Money Concept conditions, each a yes/no from the rules above (a description, never a trade).
    Long side: bullish structure, price in discount, price at a bullish OB / FVG / breaker, sell-side liquidity
    swept. Short side is the mirror. `met` counts the conditions that hold for the side of the structure."""
    if trend not in ("bull", "bear"):
        return {"side": None, "items": [], "met": 0, "text": "No break of structure yet: no SMC side"}
    bull = trend == "bull"
    where = (dr and (last < dr["eq"] if bull else last > dr["eq"]))
    at_poi = bool(hit and hit.kind in ("OB", "FVG", "Breaker") and hit.direction == ("bull" if bull else "bear"))
    want = "EQL" if bull else "EQH"
    swept = any(q["kind"] == want and q["status"] == "swept" for q in liq)
    items = [("Structure " + ("bullish" if bull else "bearish"), True),
             (("In discount (below 50%)" if bull else "In premium (above 50%)"), bool(where)),
             (("At a bullish" if bull else "At a bearish") + " OB / FVG / breaker", at_poi),
             (("Sell-side" if bull else "Buy-side") + " liquidity swept", swept)]
    met = sum(ok for _, ok in items)
    return {"side": "long" if bull else "short", "items": items, "met": met,
            "text": f"SMC {'long' if bull else 'short'} conditions: {met} of 4"}


def zone_name(z) -> str:
    """'Bull OB', 'Bear Breaker', 'Demand 4.2 ATR ×2' (move size and reactions for institutional zones)."""
    if z.kind == "Zone":
        return f"Inst. zone ×{z.reactions}"
    minor = " · minor" if z.kind == "OB" and z.scope == "internal" else ""
    return f"{'Bull' if z.direction == 'bull' else 'Bear'} {z.kind}{minor}"


LINE_MODE_CANDLES = 250      # more candles than this on screen: read as a price line of merged bars
LINE_MODE_BARS = 160         # about this many bars after merging


def gap_of(s: dict) -> Optional[dict]:
    """The opening gap of an official NSE session: open vs previous close, whether that day traded back to the
    previous close, and the tested fill rates for gaps of that size (evidence.GAP_FILL). None under 0.3%."""
    from .evidence import GAP_FILL
    pc = s.get("prev_close")
    if not pc or not s.get("open"):
        return None
    g = (s["open"] / pc - 1) * 100
    side = "up" if g > 0 else "down"
    band = next((b for b in GAP_FILL[side] if b[0] <= abs(g) < b[1]), None)
    if not band:
        return None
    filled = s["low"] <= pc if side == "up" else s["high"] >= pc
    same, later = GAP_FILL[side][band]
    return {"date": s["date"], "pct": round(g, 2), "side": side, "prev_close": pc, "open": s["open"],
            "filled": filled, "band": list(band), "same_day": same, "later": later}


def action_in_view(acts: list, tfm: Optional[float], n: int, last_day: Optional[str]) -> Optional[dict]:
    """The latest split / bonus whose ex-date falls inside the period the chart shows, or None. The period is
    estimated from the candle count and timeframe (375 trading minutes a day; 7 calendar days per 5 sessions), with
    10% to spare. last_day: the latest NSE session date (YYYY-MM-DD)."""
    if not acts or not tfm or not n or not last_day:
        return None
    from datetime import date
    try:
        end = date.fromisoformat(last_day)
    except ValueError:
        return None
    if tfm < 1440:
        days = n * tfm / 375 * 1.4
    elif tfm < 10080:
        days = n * tfm / 1440 * 1.4
    else:
        days = n * tfm / 1440
    days *= 1.1
    for a in reversed(acts):
        try:
            age = (end - date.fromisoformat(a["ex_date"])).days
        except (ValueError, KeyError):
            continue
        if 0 <= age <= days:
            return {**a, "age_days": age}
    return None


def read_mode(c) -> int:
    """Candles per bar for the SMC reading. A shrunk (zoomed-out) chart is read like a line chart: when there are
    more than LINE_MODE_CANDLES candles, or most candle bodies cannot be seen, neighbouring candles are merged into
    bars (open of the first, close of the last, highest high, lowest low), about LINE_MODE_BARS of them, like a
    higher timeframe. Structure, order blocks, FVGs, liquidity and premium/discount then come from those bars, so
    the levels stay the big, meaningful ones instead of pixel noise. 1 = read candle by candle."""
    n = len(c)
    unseen = sum(not x.body_seen for x in c) > n / 2
    if n <= LINE_MODE_CANDLES and not unseen:
        return 1
    return max(2, -(-n // LINE_MODE_BARS))


def merge_bars(c, m: int):
    """Merge every m candles (from the right edge, so the latest bar is complete) into one bar. Pure arithmetic on
    the prices read from screen; x is the middle of the merged candles, width their span."""
    from .model import Candle
    out = []
    start = len(c) % m
    groups = ([c[:start]] if start else []) + [c[i:i + m] for i in range(start, len(c), m)]
    for g in groups:
        xs = None not in (g[0].x, g[-1].x)
        x0 = g[0].x - (g[0].width or 0) / 2 if xs else None
        x1 = g[-1].x + (g[-1].width or 0) / 2 if xs else None
        out.append(Candle(g[0].open, max(x.high for x in g), min(x.low for x in g), g[-1].close,
                          x=(g[0].x + g[-1].x) / 2 if xs else None, width=(x1 - x0) if xs else None,
                          body_seen=sum(x.body_seen for x in g) * 2 >= len(g)))
    return out


def _vol_ratio(raw):
    """Today's typical move against usual: ATR(14) of the last candle / median ATR(14) of the last 60 candles."""
    vals = [v for v in atr(raw, 14)[-60:] if v]
    if len(vals) < 20:
        return None
    med = sorted(vals)[len(vals) // 2]
    return round(vals[-1] / med, 2) if med else None


def _refine_ob(z, raw, m):
    """Zoomed out, an order block found on a merged bar is narrowed to the real candle inside that bar: for a
    bullish OB the candle with the lowest low (where the move started), or the last down candle at or before it in
    the bar; bearish is the mirror. Index, status and position stay those of the merged bar."""
    start = len(raw) % m
    i0 = 0 if (start and z.index == 0) else (start + (z.index - (1 if start else 0)) * m)
    i1 = start if (start and z.index == 0) else i0 + m
    g = list(range(max(0, i0), min(len(raw), i1)))
    if not g:
        return z
    if z.direction == "bull":
        o = min(g, key=lambda j: raw[j].low)
        k = next((j for j in range(o, g[0] - 1, -1) if raw[j].close < raw[j].open), o)
    else:
        o = max(g, key=lambda j: raw[j].high)
        k = next((j for j in range(o, g[0] - 1, -1) if raw[j].close > raw[j].open), o)
    z.top, z.bottom = raw[k].high, raw[k].low
    return z


def analyze(img: np.ndarray, ocr: Iterable[dict], *, title: str = "", known_symbols: Optional[set] = None,
            colours: Colours = Colours(), small_k: int = 2) -> dict:
    t0 = time.perf_counter()
    ocr = list(ocr)
    H, W = img.shape[:2]
    meta = axis.read_meta(ocr, H, title, known_symbols)
    from .bias import set_unit, unit_for
    set_unit(unit_for(meta))
    cal = axis.calibrate(ocr, W, img)
    if cal is not None:
        # vertical extent: the axis labels span the plot, so stay within about one label step of them
        # (this keeps window chrome such as traffic-light buttons and toolbars out)
        y_top = max(0, int(cal.label_top - 1.15 * cal.label_step))
        y_bot = min(H, int(cal.label_bottom + 1.15 * cal.label_step))
        from .extract import background
        y_top, y_bot = axis.find_panel_edges(img, cal, y_top, y_bot, background(img))
        plot = (0, y_top, max(0, cal.plot_edge), y_bot) if cal.axis_side == "right" else (cal.plot_edge, y_top, W, y_bot)
    else:
        plot = (0, 0, W, H)
    pc = find_candles(img, plot=plot, text_boxes=text_boxes(ocr), colours=colours)
    likeness = chart_likeness(pc, cal)
    base = {"time": time.time(), "meta": meta, "size": [W, H], "plot": list(plot), "likeness": likeness,
            "n_candles": len(pc)}
    line_chart = False
    if (likeness < CHART_LIKENESS_MIN or len(pc) < MIN_CANDLES) and cal is not None and axis.calibration_ok(cal):
        pl = find_line(img, plot=plot, text_boxes=text_boxes(ocr))
        if len(pl) >= 30:                         # a line chart: one price line across the plot, read as bars
            pc, likeness, line_chart = pl, 0.75, True
            base.update(likeness=likeness, n_candles=len(pc))
    if likeness < CHART_LIKENESS_MIN or len(pc) < MIN_CANDLES:
        return {**base, "status": "no_chart", "message": "No candlestick chart found in this window",
                "ms": round((time.perf_counter() - t0) * 1000)}
    if cal is None:
        return {**base, "status": "no_axis",
                "message": "Candles found, but the price axis could not be read. Show the price scale.",
                "ms": round((time.perf_counter() - t0) * 1000)}

    raw = to_ohlc(pc, cal)
    # the platform's own last-price tag, when it agrees with what was measured, is the exact last close
    tag = axis.last_price_tag(ocr, cal, img, raw[-1].close) if raw else None
    if tag is not None:
        x = raw[-1]
        x.close = tag
        x.high, x.low = max(x.high, tag), min(x.low, tag)
    per_bar = 1 if line_chart else read_mode(raw)
    c = merge_bars(raw, per_bar) if per_bar > 1 else raw
    last = c[-1].close
    per_px = cal.per_px(last)
    a = atr(c, 14)[-1] or (sum(x.high - x.low for x in c) / len(c))
    sw = swings(c, small_k)                                  # internal (small) swings
    iev, itrend = events(c, sw, small_k, "internal")
    mk = swing_k(len(c))
    msw = swings(c, mk)                                      # main (swing) structure
    mev, mtrend = events(c, msw, mk, "swing")
    trend = mtrend or itrend                                 # the call: main structure first
    ev = sorted(mev + iev, key=lambda e: (e.index, e.scope != "swing"))
    # a line has no wicks, and a gap between merged bars (zoomed out) is not a real fair value gap: no FVGs then
    fv = [] if line_chart or per_bar > 1 else fvgs(c, min_size=max(2.5 * per_px, 0.05 * a))
    # order blocks of the main breaks first, so a candle used by both is a main ("swing") OB
    ob = order_blocks(c, mev)
    used = {z.index for z in ob}
    ob += [z for z in order_blocks(c, iev) if z.index not in used]
    ob.sort(key=lambda z: z.index)
    if per_bar > 1:
        ob = [_refine_ob(z, raw, per_bar) for z in ob]
    bb = breakers(c, ob)
    iz = major_zones(raw, atr(raw, 14))          # institutional zones keep the candle-by-candle reading
    liq = liquidity(c, sw, tol=max(0.15 * a, 2 * per_px))
    dr = leg_range(c, mev[-1] if mev else None) or dealing_range(sw)
    lv = levels(sw, last, tol=max(0.6 * a, 4 * per_px), per_side=2)
    b = score(c, sw, mev if mtrend else iev, trend, axis.calibration_ok(cal))
    closes = [x.close for x in c]
    e20, e50 = ema(closes, 20), ema(closes, 50)
    hit = zone_hit(fv + ob + bb + iz, last)
    # the price that would change the main structure: a close beyond the latest confirmed main swing against it
    inv = None
    if mtrend in ("bull", "bear"):
        kind = "low" if mtrend == "bull" else "high"
        cand = [s for s in msw if s.kind == kind and s.index + mk <= len(c) - 1]
        if cand:
            inv = {"price": cand[-1].price, "index": cand[-1].index, "kind": kind}
    pats = chart_patterns(c, msw + [s for s in sw if s.index > (msw[-1].index if msw else -1)], a)
    cpat = candle_patterns(c) if per_bar == 1 and not line_chart else []

    def ppx(pt):
        i = max(0, min(len(c) - 1, int(pt[0])))
        return [c[i].x, cal.y(pt[1])]
    err_rs = (1 + cal.residual_px) * per_px
    # NSE stocks and NSE indices (NIFTY, BANKNIFTY ...) are both checked against the official close
    nse_data = bool(meta.get("nse_listed") or nse.is_index(meta.get("symbol")))
    if nse.is_index(meta.get("symbol")):
        meta["nse_index"] = True
    check = (nse.cross_check(meta["symbol"], last, err_rs, meta["timeframe_min"]) if nse_data
             else {"status": "unavailable", "text": "Not an NSE symbol in the local list"})
    if check.get("status") == "differs" and abs(check.get("diff_pct") or 0) > 25:
        # no NSE stock moves 25% from its last close (price bands are at most 20%): the symbol read from the screen
        # is another instrument's (a browser tab, a watchlist), or the chart is not split-adjusted. Its NSE data is
        # not used for this chart.
        check = {**check, "status": "symbol_doubt",
                 "text": f"{meta['symbol']}'s NSE close {check['nse_close']:,.2f} is {check['diff_pct']:+.0f}% from this "
                         f"chart's price: the symbol read from the screen is probably not this chart's. NSE data not used."}
        meta["nse_listed"], meta["symbol_doubt"] = False, True     # base["meta"] is this same dict
        meta.pop("nse_index", None)
        nse_data = False
        set_unit(unit_for(meta))

    # the latest official NSE session's high / low / close: the levels intraday traders watch. Only on intraday
    # charts of NSE stocks, and only when the chart's price is near that session (else the symbol is not the same)
    sess = gap = None
    tfm = meta.get("timeframe_min")
    s0 = nse.eod_session(meta["symbol"]) if nse_data else None
    if s0 and s0["close"] and abs(last / s0["close"] - 1) <= 0.15:
        if tfm and tfm < 1440:
            sess = {**s0, "y_high": cal.y(s0["high"]), "y_low": cal.y(s0["low"]), "y_close": cal.y(s0["close"])}
        gap = gap_of(s0)

    # a split or bonus inside the period on screen: an unadjusted chart has a false cliff there
    corp = action_in_view(nse.actions(meta["symbol"]), tfm, len(raw), check.get("nse_date")) \
        if meta.get("nse_listed") else None

    # likely range for the next 10 candles, from how far the last 120 candles on screen moved (cone.py)
    from .cone import cone
    from .evidence import CONE_INSIDE, CONE_LEVEL, CONE_WINDOW
    cn = cone([x.close for x in raw[-CONE_WINDOW:]], 10, CONE_LEVEL) if len(raw) >= CONE_WINDOW // 2 else None
    cone_out = None
    if cn:
        xs = [x.x for x in raw[-40:] if x.x is not None]
        step = median([b - a for a, b in zip(xs, xs[1:])]) if len(xs) > 2 else None
        if step:
            cone_out = {"level": round(CONE_LEVEL * 100), "tested": CONE_INSIDE, "x0": raw[-1].x, "y0": cal.y(last),
                        "points": [{**p, "x": raw[-1].x + step * p["h"], "y_lo": cal.y(p["lo"]), "y_hi": cal.y(p["hi"])}
                                   for p in cn]}

    def zpx(z, cs=c):
        x_i = z.start_index if z.start_index is not None else z.index
        return {**to_dict(z), "x": cs[x_i].x - (cs[z.index].width or 0) / 2, "y_top": cal.y(z.top),
                "y_bottom": cal.y(z.bottom), "label": zone_name(z)}

    out = {
        **base,
        "status": "ok",
        "message": f"{b.bias.capitalize()} {b.confidence}: " + ", ".join(b.reasons),
        "bias": to_dict(b),
        "last_close": round(last, 6),
        "atr": round(a, 6),
        "atr_candle": round(atr(raw, 14)[-1] or a, 6),
        "unit": unit_for(meta),
        "last_from_tag": tag is not None,
        "vol_ratio": _vol_ratio(raw),     # per real candle (a = per bar when zoomed out)
        "trend": trend,
        "structure": structure_call(mtrend, mev, len(c), itrend, iev),
        "internal_trend": itrend,
        "swing_k": mk,
        "read_as": ({"mode": "line chart", "per_bar": 1, "bars": len(c),
                     "text": f"Line chart: the price line read as {len(c)} bars (no candle wicks, so no FVGs)"}
                    if line_chart else
                    {"mode": "line", "per_bar": per_bar, "bars": len(c),
                     "text": f"Zoomed out: read as a price line, {per_bar} candles per bar ({len(c)} bars)"}
                    if per_bar > 1 else {"mode": "candles", "per_bar": 1, "bars": len(c), "text": ""}),
        "liquidity": [{**q, "x0": c[q["first"]].x, "x_at": (c[q["at"]].x if q["at"] is not None else None),
                       "y": cal.y(q["price"])} for q in liq],
        "dealing_range": ({**dr, "x": c[dr["start"]].x, "y_high": cal.y(dr["high"]), "y_low": cal.y(dr["low"]),
                           "y_eq": cal.y(dr["eq"]), "zone": ("premium" if last > dr["eq"] else "discount")}
                          if dr else None),
        "smc": smc_checklist(trend, last, dr, hit, liq),
        "calibration": {"per_px": round(per_px, 4), "labels": cal.n_labels, "residual_px": cal.residual_px,
                        "log": cal.log, "ok": axis.calibration_ok(cal),
                        "error_rs": round((1 + cal.residual_px) * per_px, 2), "slope": cal.slope,
                        "intercept": cal.intercept, "axis_x0": cal.axis_x0},
        "candles": [{**to_dict(x), "x": x.x, "width": x.width} for x in raw[-400:]],   # as read, one per candle
        "bars": [{**to_dict(x), "x": x.x, "width": x.width} for x in c],    # what the SMC rules used (indices)
        "bodies_seen": round(sum(x.body_seen for x in raw[-30:]) / max(1, len(raw[-30:])), 2),
        "candle_px": [{"x0": p.x0, "x1": p.x1, "top": p.top, "bottom": p.bottom} for p in pc[-400:]],
        "swings": [{**to_dict(s), "x": c[s.index].x, "y": cal.y(s.price)} for s in sw],
        "events": [{**to_dict(e), "x0": c[e.swing_index].x, "x1": c[e.index].x, "y": cal.y(e.level)} for e in ev],
        "fvgs": [zpx(z) for z in fv],
        "obs": [zpx(z) for z in ob],
        "breakers": [zpx(z) for z in bb],
        "inst": [zpx(z, raw) for z in iz],
        "levels": [{**to_dict(l), "y": cal.y(l.price)} for l in lv],
        "ema20": e20[-1], "ema50": e50[-1],
        "ema20_px": [[x.x, cal.y(v)] for x, v in zip(c, e20) if v is not None],
        "ema50_px": [[x.x, cal.y(v)] for x, v in zip(c, e50) if v is not None],
        "patterns": [{**p, "points_px": [ppx(q) for q in p.get("points", [])],
                      **({"line_px": [ppx(q) for q in p["line"]]} if p.get("line") else {}),
                      **({"upper_px": [ppx(q) for q in p["upper"]], "lower_px": [ppx(q) for q in p["lower"]]}
                         if p.get("upper") else {})} for p in pats],
        "candle_pattern": ({**cpat[0], "x": c[-1].x, "y_high": cal.y(c[-1].high), "y_low": cal.y(c[-1].low)}
                           if cpat else None),
        "session": sess,
        "gap": gap,
        "cone": cone_out,
        "invalidation": ({**inv, "x": c[inv["index"]].x, "y": cal.y(inv["price"])} if inv else None),
        "nse_check": check,
        "corp_action": corp,
        "in_zone_zone": ({"kind": hit.kind, "direction": hit.direction, "top": hit.top, "bottom": hit.bottom}
                         if hit else None),
        "in_zone": (f"{zone_name(hit)} {rs(hit.bottom)}–{rs(hit.top)}"
                    if hit else None),
        "ms": round((time.perf_counter() - t0) * 1000),
    }
    from .plain import summary
    out["plain"] = summary(out)
    return out


def summary_line(r: dict) -> str:
    m = r.get("meta", {})
    head = " ".join(x for x in (m.get("symbol"), m.get("timeframe")) if x) or "Chart"
    if r.get("status") != "ok":
        return f"{head}: {r.get('message')}"
    return f"{head}: {r['message']}  (±{rs(r['calibration']['error_rs'])} per reading)"

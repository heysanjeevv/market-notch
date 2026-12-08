"""The chart in plain words, for someone who does not read charts. Every sentence is built from numbers that
Python computed in pipeline.analyze; nothing here is AI and nothing is advice. It says what the chart shows, where
the nearest tested levels are, how far away they are, and which price would change the picture.
"""
from __future__ import annotations

from typing import Optional

from .bias import rs
from .evidence import FAR_ATR, NEARER_FIRST, NO_EDGE, STALE_AFTER, TYPE_NOTE, grade


def _atr(r: dict) -> Optional[float]:
    return r.get("atr_candle") or r.get("atr")


def _pct(a: float, b: float) -> str:
    return f"{(a / b - 1) * 100:+.1f}%"


def levels_near(r: dict) -> tuple[Optional[dict], Optional[dict], Optional[dict]]:
    """The level price is inside, the nearest one below (support) and the nearest above (resistance).
    Institutional zones, order blocks and breakers that are still active; FVGs only when nothing else is near."""
    last = r["last_close"]
    act = [z for z in (r.get("inst") or []) if z.get("status", "fresh") in ("fresh", "partial", "mitigated")]
    act += [z for z in (r.get("obs") or []) + (r.get("breakers") or [])
            if z.get("status") in ("fresh", "partial", "mitigated")]
    weak = [z for z in (r.get("fvgs") or []) if z.get("status") in ("fresh", "partial")]

    def pick(zs):
        inside = [z for z in zs if z["bottom"] <= last <= z["top"]]
        below = [z for z in zs if z["top"] < last]
        above = [z for z in zs if z["bottom"] > last]
        rank = {"Strong": 0, "Good": 1, "Fair": 2, "Weak": 3}
        ins = min(inside, key=lambda z: rank[grade(z, last, _atr(r))[0]]) if inside else None
        bel = max(below, key=lambda z: z["top"]) if below else None
        abv = min(above, key=lambda z: z["bottom"]) if above else None
        return ins, bel, abv
    ins, bel, abv = pick(act)
    wi, wb, wa = pick(weak)
    return ins or wi, bel or wb, abv or wa


def _name(z: dict) -> str:
    k = z.get("kind")
    if k == "Zone":
        return f"institutional zone (turned the market {z.get('reactions', 0)}×)"
    if k == "OB":
        return "order block" + (" (minor)" if z.get("scope") == "internal" else "")
    if k == "Breaker":
        return "breaker (a broken level that flipped)"
    return "price gap (FVG)"


def last_touch(candles: list, z: dict, support: bool) -> Optional[int]:
    """Candles since price last traded inside or through the band (the newest candle not counted), or None."""
    for k, x in enumerate(reversed(candles[:-1]), start=1):
        if x.get("low") is None or x.get("high") is None:
            continue
        if (x["low"] <= z["top"]) if support else (x["high"] >= z["bottom"]):
            return k
    return None


def _level_line(word: str, z: dict, last: float, candles: Optional[list] = None, atr: Optional[float] = None) -> str:
    g, held = grade(z, last, atr)
    ev = f" · held {held}% for its size and distance" if held else ""
    lt = last_touch(candles, z, word.startswith("Support")) if candles else None
    when = (f" · last touched {lt} candle{'s' if lt != 1 else ''} ago" if lt is not None else "")
    if lt is not None and lt > STALE_AFTER:
        when += " (a long time)"
    edge = z["top"] if word.startswith("Support") else z["bottom"]
    if atr and abs(last - edge) > FAR_ATR * atr:
        when += f" · far: {abs(last - edge) / atr:.1f} typical candles away"
    return (f"{word}: {rs(z['bottom'])}–{rs(z['top'])} ({_pct(z['top'] if word.startswith('Support') else z['bottom'], last)})"
            f" · {g} {_name(z)}{ev}{when}")


def summary(r: dict) -> list[str]:
    """3-7 short lines. Empty when the reading is not ok."""
    if r.get("status") != "ok":
        return []
    last = r["last_close"]
    st = r.get("structure") or {}
    out = []
    call = st.get("call")
    if call == "bullish":
        head = "Uptrend: price has been making higher highs"
    elif call == "bearish":
        head = "Downtrend: price has been making lower lows"
    else:
        head = "No clear trend yet"
    if st.get("pullback"):
        head += ", and right now it is pulling back against that trend"
    out.append(head + ".")
    ins, bel, abv = levels_near(r)
    if ins:
        g, held = grade(ins, last, _atr(r))
        out.append(f"Price {rs(last)} is inside a {g.lower()} level: {_name(ins)} {rs(ins['bottom'])}–{rs(ins['top'])}"
                   + (f" · held {held}% for its size." if held else "."))
    if bel:
        out.append(_level_line("Support below", bel, last, r.get("candles"), r.get("atr_candle") or r.get("atr")))
    if abv:
        out.append(_level_line("Resistance above", abv, last, r.get("candles"), r.get("atr_candle") or r.get("atr")))
    if ins or bel or abv:
        out.append(TYPE_NOTE)
    if bel and abv and not ins:
        up = (abv["bottom"] / last - 1) * 100
        dn = (1 - bel["top"] / last) * 100
        if dn > 0 and up > 0:
            near = "support" if dn < up else "resistance"
            out.append(f"Watch first: {near}, {min(up, dn):.1f}% away ({'resistance' if near == 'support' else 'support'}"
                       f" {max(up, dn):.1f}%). The nearer level was touched first {NEARER_FIRST}% of the time; "
                       f"not a direction call.")
    inv = r.get("invalidation")
    if inv:
        out.append(f"The {'uptrend' if call == 'bullish' else 'downtrend'} changes if a candle closes "
                   f"{'below' if call == 'bullish' else 'above'} {rs(inv['price'])} ({_pct(inv['price'], last)}).")
    a = r.get("atr_candle") or r.get("atr")
    if a and last:
        vr = r.get("vol_ratio")
        mood = ("" if vr is None else " – wilder than usual" if vr >= 1.3 else " – calmer than usual" if vr <= 0.75
                else "")
        out.append(f"A typical candle here moves about {rs(a)} ({a / last * 100:.1f}%){mood}.")
    cn = r.get("cone")
    if cn and cn.get("points"):
        e = cn["points"][-1]
        from .evidence import CONE_CALM, CONE_WILD
        vr = r.get("vol_ratio")
        if vr is not None and vr <= 0.75:
            how = (f"After calm stretches like this the close ended inside {CONE_CALM}% of the time in the test: "
                   f"calm was followed by smaller moves, not a breakout")
        elif vr is not None and vr >= 1.3:
            how = (f"After wild stretches like this the close ended inside only {CONE_WILD}% of the time in the test: "
                   f"bigger moves tended to follow, so the range may be too narrow")
        else:
            how = f"The close ended inside {cn['tested']}% of the time in the test"
        out.append(f"Likely range in {e['h']} candles: {rs(e['lo'])}–{rs(e['hi'])} "
                   f"({_pct(e['lo'], last)} / {_pct(e['hi'], last)}). {how}; how far, not which way.")
        reach = []
        for z, word, edge in ((bel, "support", bel["top"] if bel else None), (abv, "resistance", abv["bottom"] if abv else None)):
            if z and not ins:
                inside = e["lo"] <= edge <= e["hi"]
                reach.append((word, inside))
        if reach:
            ins_w = [w for w, i in reach if i]
            out_w = [w for w, i in reach if not i]
            bits = []
            if ins_w:
                bits.append(f"{' and '.join(ins_w)} {'is' if len(ins_w) == 1 else 'are'} within that usual move")
            if out_w:
                bits.append(f"{' and '.join(out_w)} would need a bigger move than usual")
            txt = "; ".join(bits)
            out.append(txt[0].upper() + txt[1:] + ".")
    ca = r.get("corp_action")
    if ca:
        from datetime import date
        try:
            d = date.fromisoformat(ca["ex_date"]).strftime("%d %b %Y")
        except (ValueError, KeyError):
            d = ca.get("ex_date")
        f = ca.get("factor") or 0
        ratio = f"price ÷{f:g}" if f and abs(f - round(f)) < 0.01 else f"price ÷{f:.2f}"
        out.append(f"Split or bonus ({ratio}) on {d}, inside this chart's period: if the chart is not adjusted, "
                   f"the drop there is not real and levels before it are at the old price.")
    gl = gap_line(r.get("gap"))
    if gl:
        out.append(gl)
    sl = session_line(r)
    if sl:
        out.append(sl)
    pats = [p for p in (r.get("patterns") or [])]
    if pats:
        p = pats[0]
        out.append(f"Shape on the chart: {p['name'].lower()} ({p['status']}).")
    return out


def gap_line(g: Optional[dict]) -> Optional[str]:
    """'Last session (04 Dec) opened +1.1% above the previous close ₹1,320 and came back to fill it the same day
    (gaps this size did 64% of the time on NSE).'"""
    if not g:
        return None
    from datetime import date
    try:
        d = date.fromisoformat(g["date"]).strftime("%d %b")
    except (ValueError, TypeError):
        d = str(g.get("date"))
    lo, hi = g["band"]
    size = f"{lo:g}–{hi:g}%" if hi < 100 else f"over {lo:g}%"
    head = (f"Last session ({d}) opened {abs(g['pct']):.1f}% {'above' if g['side'] == 'up' else 'below'} the previous "
            f"close {rs(g['prev_close'])}")
    if g["filled"]:
        return head + f" and came back to it the same day (gaps of {size} did {g['same_day']}% of the time on NSE)."
    return (head + f" and did not come back to it that day. Gaps of {size} that stayed open filled within the next "
            f"5 sessions {g['later']}% of the time on NSE.")


def session_line(r: dict) -> Optional[str]:
    """'Last NSE session (04 Dec): high ₹1,347 (+0.4%), low ₹1,323 (-1.4%), close ₹1,342. Price is above its
    high.' From the official end-of-day file, on intraday charts only (see pipeline)."""
    s = r.get("session")
    last = r.get("last_close")
    if not s or not last:
        return None
    from datetime import date
    try:
        d = date.fromisoformat(s["date"]).strftime("%d %b")
    except (ValueError, TypeError):
        d = str(s.get("date"))
    where = ("Price is above that day's high." if last > s["high"] else
             "Price is below that day's low." if last < s["low"] else "Price is inside that day's range.")
    return (f"Last NSE session ({d}): high {rs(s['high'])} ({_pct(s['high'], last)}), low {rs(s['low'])} "
            f"({_pct(s['low'], last)}), close {rs(s['close'])}. {where}")


def glance(r: dict) -> str:
    """A few characters for the closed notch: 'S −0.3% · R +2.1%' (distance to the nearest support and resistance)
    or 'inside Strong level'. Empty when there is nothing to say."""
    if r.get("status") != "ok" or not r.get("last_close"):
        return ""
    last = r["last_close"]
    ins, bel, abv = levels_near(r)
    if ins:
        return f"inside {grade(ins, last, _atr(r))[0]} level"
    bits = []
    if bel:
        bits.append(f"S {(bel['top'] / last - 1) * 100:+.1f}%".replace("-", "−"))
    if abv:
        bits.append(f"R {(abv['bottom'] / last - 1) * 100:+.1f}%")
    return " · ".join(bits)


def honesty() -> str:
    return NO_EDGE


def chart_key(r: dict) -> str:
    m = r.get("meta") or {}
    return f"{m.get('symbol') or '?'}|{m.get('timeframe') or '?'}"


def snapshot_for_later(r: dict, now: float) -> dict:
    """What to remember about this chart, to say later what changed."""
    ins, bel, abv = levels_near(r)
    return {"t": now, "last": r.get("last_close"), "call": (r.get("structure") or {}).get("call"),
            "support": bel["top"] if bel else None, "resistance": abv["bottom"] if abv else None}


def since_text(prev: Optional[dict], r: dict, now: float, unit: str = "₹") -> Optional[str]:
    """'Since you last looked (2 h ago): price +1.2%, trend unchanged, broke above resistance ₹1,360.'
    None when there is nothing earlier or it was under 2 minutes ago."""
    if not prev or r.get("status") != "ok" or not prev.get("last") or now - prev["t"] < 120:
        return None
    mins = (now - prev["t"]) / 60
    ago = f"{mins:.0f} min" if mins < 90 else f"{mins / 60:.0f} h" if mins < 48 * 60 else f"{mins / 1440:.0f} days"
    last = r["last_close"]
    bits = [f"price {(last / prev['last'] - 1) * 100:+.1f}%"]
    call = (r.get("structure") or {}).get("call")
    bits.append("trend unchanged" if call == prev.get("call") else f"trend changed from {prev.get('call')} to {call}")
    if prev.get("resistance") and last > prev["resistance"]:
        bits.append(f"broke above the resistance at {rs(prev['resistance'])}")
    if prev.get("support") and last < prev["support"]:
        bits.append(f"broke below the support at {rs(prev['support'])}")
    return f"Since you last looked ({ago} ago): " + ", ".join(bits) + "."


def watch_lines(seen: dict, close_of, limit: int = 5) -> list[str]:
    """Charts the user looked at, checked against the latest official close: a watchlist that builds itself.
    seen: chart_key -> snapshot_for_later. close_of(symbol) -> (date, close) or None (NSE end-of-day files only).
    Newest first, one line per symbol. A close more than 25% from the price when looked is skipped (another
    instrument, or a split)."""
    from .bias import set_unit, unit_for
    out, done = [], set()
    for key, snap in sorted(seen.items(), key=lambda kv: -(kv[1].get("t") or 0)):
        sym = key.split("|")[0]
        if sym in done or sym == "?" or not snap.get("last"):
            continue
        ref = close_of(sym)
        if not ref:
            continue
        day, close = ref
        if not close or abs(close / snap["last"] - 1) > 0.25:
            continue
        done.add(sym)
        set_unit(unit_for({"symbol": sym, "nse_listed": True}))
        sup, res = snap.get("support"), snap.get("resistance")
        if res and close > res:
            where = f"closed above the resistance {rs(res)} you saw"
        elif sup and close < sup:
            where = f"closed below the support {rs(sup)} you saw"
        elif sup and res:
            where = f"between support {rs(sup)} ({_pct(sup, close)}) and resistance {rs(res)} ({_pct(res, close)})"
        elif sup:
            where = f"support {rs(sup)} ({_pct(sup, close)})"
        elif res:
            where = f"resistance {rs(res)} ({_pct(res, close)})"
        else:
            where = ""
        tf = key.split("|")[1] if "|" in key else ""
        out.append(f"{sym} {tf}: {rs(close)} ({_pct(close, snap['last'])} since you looked)"
                   + (f" · {where}" if where else ""))
        if len(out) >= limit:
            break
    return out


def crossings(seen: dict, close_of) -> list[dict]:
    """Charts the user looked at whose latest official close is past the support or resistance seen then, in a
    session newer than the look and not told before. [{"key", "symbol", "day", "close", "text"}]. The caller marks
    seen[key]["told"] = day after telling."""
    from datetime import datetime, timedelta, timezone
    from .bias import set_unit, unit_for
    ist = timezone(timedelta(hours=5, minutes=30))
    out = []
    for key, snap in seen.items():
        sym = key.split("|")[0]
        ref = close_of(sym) if sym and sym != "?" else None
        if not ref or not snap.get("last") or not snap.get("t"):
            continue
        day, close = ref
        if snap.get("told") == day or not close or abs(close / snap["last"] - 1) > 0.25:
            continue
        try:
            end = datetime.fromisoformat(day).replace(hour=15, minute=30, tzinfo=ist)
        except ValueError:
            continue
        if end.timestamp() <= snap["t"]:
            continue
        set_unit(unit_for({"symbol": sym, "nse_listed": True}))
        res, sup = snap.get("resistance"), snap.get("support")
        if res and close > res:
            txt = f"{sym} closed at {rs(close)}, above the resistance {rs(res)} you saw"
        elif sup and close < sup:
            txt = f"{sym} closed at {rs(close)}, below the support {rs(sup)} you saw"
        else:
            continue
        out.append({"key": key, "symbol": sym, "day": day, "close": close, "text": txt + f" (NSE close {day})."})
    return out


def approaching(r: dict, within_atr: float = 0.5) -> Optional[dict]:
    """A Strong or Good level that price is close to but not inside: within `within_atr` typical candles of its
    near edge. Returns {"side": "support"/"resistance", "zone", "dist_pct", "text"} or None."""
    if r.get("status") != "ok":
        return None
    last = r["last_close"]
    a = r.get("atr_candle") or r.get("atr")
    ins, bel, abv = levels_near(r)
    if ins or not a:
        return None
    best = None
    for z, side in ((bel, "support"), (abv, "resistance")):
        if not z or grade(z, last, a)[0] not in ("Strong", "Good"):
            continue
        edge = z["top"] if side == "support" else z["bottom"]
        d = abs(last - edge)
        if d <= within_atr * a and (best is None or d < best[0]):
            best = (d, z, side, edge)
    if not best:
        return None
    d, z, side, edge = best
    g, held = grade(z, last, a)
    pct = (edge / last - 1) * 100
    text = (f"{g} {side} {rs(z['bottom'])}–{rs(z['top'])} is {abs(pct):.1f}% away ({_name(z)}"
            + (f", levels this size and distance held {held}%)" if held else ")"))
    return {"side": side, "zone": z, "edge": edge, "dist_pct": pct, "grade": g, "text": text}


def brief(r: dict) -> list[tuple[str, str]]:
    """At most 3 short (kind, text) lines for the compact card: nearest support, nearest resistance, and the price
    that would change the trend. kind: support / resistance / inside / trend. Numbers from the reading only."""
    if r.get("status") != "ok" or not r.get("last_close"):
        return []
    last = r["last_close"]
    ins, bel, abv = levels_near(r)
    out = []
    if ins:
        out.append(("inside", f"Inside level {rs(ins['bottom'])}–{rs(ins['top'])}"))
    if bel:
        out.append(("support", f"Support {rs(bel['top'])}  {_pct(bel['top'], last)}"))
    if abv:
        out.append(("resistance", f"Resistance {rs(abv['bottom'])}  {_pct(abv['bottom'], last)}"))
    inv = r.get("invalidation")
    call = (r.get("structure") or {}).get("call")
    if inv and call in ("bullish", "bearish"):
        word = "Turns bearish below" if call == "bullish" else "Turns bullish above"
        out.append(("trend", f"{word} {rs(inv['price'])}  {_pct(inv['price'], last)}"))
    return out

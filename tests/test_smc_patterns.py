"""Main vs minor structure, leg dealing range, FVG merging, zoomed-out bar merging, junk filters and patterns."""
import sys

import pytest

from marketnotch.chart.extract import _drop_edge_clusters, _drop_slivers
from marketnotch.chart.model import Candle, PixelCandle, StructureEvent, Swing
from marketnotch.chart.patterns import candle_patterns, chart_patterns
from marketnotch.chart.pipeline import merge_bars, read_mode, structure_call
from marketnotch.chart.structure import swing_k
from marketnotch.chart.zones import fvgs, leg_range


def C(o, h, l, c, seen=True):
    return Candle(o, h, l, c, body_seen=seen)


def path(points, steps=6, wick=0.3):
    """Candles walking linearly through price points."""
    out = []
    for a, b in zip(points, points[1:]):
        for k in range(steps):
            o = a + (b - a) * k / steps
            c = a + (b - a) * (k + 1) / steps
            out.append(C(o, max(o, c) + wick, min(o, c) - wick, c))
    return out


def test_swing_k_scales_with_candles():
    assert swing_k(50) == 5 and swing_k(200) == 10 and swing_k(1000) == 15


def test_main_trend_holds_through_a_minor_pullback():
    main = [StructureEvent(50, "CHoCH", "bull", 120.0, 30, "swing")]
    minor = [StructureEvent(98, "CHoCH", "bear", 130.0, 95, "internal")]
    s = structure_call("bull", main, 100, "bear", minor)
    assert s["call"] == "bullish" and s["level"] == "main"
    assert "pullback" in s["why"] and s["pullback"]
    only_minor = structure_call(None, [], 100, "bear", minor)
    assert only_minor["call"] == "bearish" and only_minor["level"] == "internal"
    assert structure_call(None, [], 100, None, [])["call"] == "neutral"


def test_leg_range_runs_from_the_leg_origin_to_the_extreme_since():
    c = path([100, 90, 80, 110, 130, 120], steps=5)
    lo_i = min(range(len(c)), key=lambda j: c[j].low)
    e = StructureEvent(len(c) - 8, "BOS", "bull", 105.0, 3, "swing")
    dr = leg_range(c, e)
    assert dr["low"] == c[lo_i].low
    assert dr["high"] == max(x.high for x in c[lo_i:])
    assert dr["eq"] == (dr["high"] + dr["low"]) / 2
    assert leg_range(c, None) is None


def test_back_to_back_fvgs_merge_into_one():
    # gaps A0-C2 (10.5..11.5) and A1-C3 (11..11.2) overlap: one impulse, one merged FVG
    c = [C(10, 10.5, 9.5, 10), C(10, 11, 9.8, 11), C(11.5, 14, 11.5, 14), C(11.5, 16, 11.2, 16),
         C(16, 16.5, 13.9, 15)]
    z = [f for f in fvgs(c) if f.direction == "bull"]
    assert len(z) == 1 and z[0].bottom == 10.5 and z[0].top == 11.5


def test_zoomed_out_chart_is_read_as_merged_bars():
    many = path([100, 150, 120, 180, 140], steps=100)          # 400 candles
    m = read_mode(many)
    assert m >= 2
    bars = merge_bars(many, m)
    assert len(bars) <= 170
    assert max(b.high for b in bars) == max(x.high for x in many)
    assert min(b.low for b in bars) == min(x.low for x in many)
    assert bars[-1].close == many[-1].close
    assert read_mode(many[:100]) == 1
    hidden = [C(x.open, x.high, x.low, x.close, seen=False) for x in many[:100]]
    assert read_mode(hidden) >= 2                               # bodies not visible: read as a line too


def pc(x0, x1, top, bottom, up=True):
    return PixelCandle(x0, x1, top, top, bottom, bottom, up)


def test_slivers_between_candles_are_dropped_but_own_slot_kept():
    cs = [pc(i * 6, i * 6 + 4, 100, 120) for i in range(10)]
    junk = pc(6 * 3 + 5, 6 * 3 + 5, 50, 52)                     # 1 px piece right next to candle 3
    real = pc(10 * 6 + 2, 10 * 6 + 2, 100, 118)                 # thin candle on its own slot
    out = _drop_slivers(sorted(cs + [junk, real], key=lambda c: c.x0), 5)
    assert junk not in out and real in out


def test_badge_cut_off_at_the_edge_is_dropped():
    badge = [pc(i * 2, i * 2 + 1, 5, 30) for i in range(4)]
    cs = [pc(60 + i * 6, 64 + i * 6, 100, 120) for i in range(40)]
    assert _drop_edge_clusters(badge + cs) == cs


def test_double_top_and_neckline():
    c = path([100, 130, 112, 130.2, 105], steps=8)
    sw = [Swing(8, 130.3, "high"), Swing(16, 111.7, "low"), Swing(24, 130.5, "high")]
    p = chart_patterns(c, sw, atr=2.0)
    assert p and p[0]["name"] == "Double top" and p[0]["status"] == "confirmed"


def test_inverse_head_and_shoulders():
    c = path([130, 110, 122, 100, 122.5, 110.5, 135], steps=6)
    sw = [Swing(6, 110, "low"), Swing(12, 122, "high"), Swing(18, 100, "low"), Swing(24, 122.5, "high"),
          Swing(30, 110.5, "low")]
    p = chart_patterns(c, sw, atr=3.0)
    assert any(x["name"] == "Inverse head and shoulders" and x["status"] == "confirmed" for x in p)


def test_ascending_triangle():
    c = path([100, 120, 106, 120, 110, 120, 114, 117], steps=5)
    sw = [Swing(5, 120, "high"), Swing(10, 106, "low"), Swing(15, 120.1, "high"), Swing(20, 110, "low"),
          Swing(25, 119.9, "high"), Swing(30, 114, "low")]
    p = chart_patterns(c, sw, atr=2.0)
    assert p and p[0]["name"] == "Ascending triangle" and p[0]["status"] == "forming"


def test_candle_patterns():
    base = [C(100, 101, 99, 100.5)] * 12
    assert candle_patterns(base + [C(103, 103.5, 101.5, 102), C(101.8, 104, 101.5, 103.6)])[0]["name"] \
        == "Bullish engulfing"
    assert candle_patterns(base + [C(100, 100.5, 99.5, 100.2), C(99.8, 100.6, 96, 100.5)])[0]["name"] == "Hammer"
    assert candle_patterns(base + [C(100, 101, 99, 100.5), C(100, 102, 98, 100.05)])[0]["name"] == "Doji"
    hidden = base + [C(1, 2, 0, 1.5, seen=False)] * 3
    assert candle_patterns(hidden) == []


def test_line_chart_is_read_as_bars():
    import random
    from marketnotch.chart import synth
    from marketnotch.chart.pipeline import analyze
    rnd = random.Random(3)
    p, cs = 1000.0, []
    for _ in range(180):
        q = p * (1 + rnd.uniform(-0.02, 0.021))
        cs.append(C(p, max(p, q) * 1.004, min(p, q) * 0.996, q))
        p = q
    r = synth.render(cs, theme="dark", scale=2, style="line")
    out = analyze(r.image, r.ocr)
    assert out["status"] == "ok" and out["read_as"]["mode"] == "line chart"
    assert out["fvgs"] == [] and out["candle_pattern"] is None
    per_px = out["calibration"]["per_px"]
    assert abs(out["last_close"] - cs[-1].close) <= 8 * per_px            # within the drawn line's thickness
    assert abs(max(b["high"] for b in out["bars"]) - max(c.close for c in cs)) <= 8 * per_px


def test_header_with_hyphen_separator_beats_toolbar_timeframe():
    from marketnotch.chart.axis import read_meta
    items = [{"text": "15m", "x0": 336, "y0": 13, "x1": 360, "y1": 25},
             {"text": "- Closed 15 min delayedGet real-time", "x0": 312, "y0": 51, "x1": 560, "y1": 63},
             {"text": "HDFC Bank Limited - 1D • NSE", "x0": 88, "y0": 51, "x1": 300, "y1": 63}]
    m = read_meta(items, 573)
    assert m["timeframe"] == "1D"


def test_market_overview_from_nse_files(tmp_path):
    from datetime import date
    from marketnotch.overview import Overview, build
    ix = (b"Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,"
          b"Points Change,Change(%),Volume\n"
          b"Nifty 50,04-12-2026,1,1,1,25698.9,50.4,.2,0\nNIFTY Midcap 100,04-12-2026,1,1,1,62037.35,-12,-.02,0\n"
          b"Nifty IT,04-12-2026,1,1,1,100,2,1.94,0\nNifty Metal,04-12-2026,1,1,1,100,-1,,0\n")
    bh = (b"TckrSymb,SctySrs,ClsPric,PrvsClsgPric,TtlTrfVal\n"
          b"AAA,EQ,110,100,500\nBBB,EQ,95,100,400\nCCC,EQ,100,100,300\nDDD,GB,1,2,9\n")
    d = build(ix, bh, date(2026, 12, 4))
    assert [i["name"] for i in d["indices"]] == ["Nifty 50", "Nifty Midcap 100"]
    assert d["breadth"] == {"up": 1, "down": 1, "flat": 1}
    assert d["gainers"][0]["symbol"] == "AAA" and abs(d["gainers"][0]["pct"] - 10) < 1e-9
    metal = next(s for s in d["sectors"] if s["name"] == "Nifty Metal")
    assert abs(metal["pct"] - (-1 / 101 * 100)) < 1e-9          # computed from Points Change when % is blank
    assert d["ok"] and d["lines"][0].startswith("Breadth: 1 up · 1 down")
    # index board: every index in the file, in board order; ▲/▼ only where the constituent list is known
    lists = {"ind_nifty50list.csv": ["AAA", "BBB", "ZZZ"], "ind_niftyitlist.csv": ["AAA", "CCC"]}
    b = build(ix, bh, date(2026, 12, 4), lists)["board"]
    assert [r["short"] for r in b] == ["Nifty 50", "Midcap 100", "IT", "Metal"]
    n50, mid, it = b[0], b[1], b[2]
    assert (n50["up"], n50["down"], n50["flat"], n50["n"]) == (1, 1, 0, 2)      # ZZZ is not in the bhavcopy
    assert (it["up"], it["down"], it["flat"]) == (1, 0, 1) and mid["n"] is None and mid["pct"] == -0.02
    # the latest weekday with a file wins; weekends are skipped; nothing found leaves the data empty
    calls = []

    def fetch(url):
        calls.append(url)
        return ix if "04122026" in url else (bh if "20261204" in url else None)
    o = Overview(tmp_path / "ov", fetch)
    assert o.refresh(date(2026, 12, 6))["date"] == "2026-12-04"
    assert not any("05122026" in u or "06122026" in u for u in calls)
    assert Overview(tmp_path / "x" / "ov", lambda u: None).refresh(date(2026, 12, 6)) is None


def test_overview_fetches_constituent_lists_weekly(tmp_path):
    from marketnotch.overview import BOARD, Overview
    calls = []

    def fetch(url):
        calls.append(url)
        return b"Company Name,Industry,Symbol,Series,ISIN Code\nA Ltd,IT,aaa,EQ,X\n"
    o = Overview(tmp_path / "ov", fetch)
    m = o.members()
    assert m["ind_nifty50list.csv"] == ["AAA"] and len(calls) == sum(1 for *_, l in BOARD if l)
    o.members()
    assert len(calls) == sum(1 for *_, l in BOARD if l)                          # cached for a week
    assert Overview(tmp_path / "ov", lambda u: None).members()["ind_niftyitlist.csv"] == ["AAA"]   # offline: old copy


def test_price_units_per_chart():
    from marketnotch.chart.bias import rs, set_unit, unit_for
    assert unit_for({"symbol": "RELIANCE", "nse_listed": True}) == "₹"
    assert unit_for({"symbol": "NIFTY"}) == "" and unit_for({"symbol": "EURUSD"}) == ""
    assert unit_for({}) == "₹"
    set_unit("")
    assert rs(1.07234) == "1.0723" and rs(25698.9) == "25,699"
    set_unit("₹")
    assert rs(1.26) == "₹1.26" and rs(1341.6) == "₹1,342"


def test_plain_summary_from_numbers():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import summary
    set_unit("₹")
    r = {"status": "ok", "last_close": 100.0, "atr": 2.0, "atr_candle": 2.0,
         "structure": {"call": "bullish", "pullback": "pullback: x"},
         "inst": [{"kind": "Zone", "reactions": 6, "top": 96.0, "bottom": 94.0, "status": "fresh"}],
         "obs": [{"kind": "OB", "scope": "swing", "top": 106.0, "bottom": 104.0, "status": "fresh"}],
         "breakers": [], "fvgs": [], "patterns": [], "invalidation": {"price": 90.0}}
    s = summary(r)
    assert s[0].startswith("Uptrend") and "pulling back" in s[0]
    # grades come from size and distance (1 ATR tall, 2 ATR away: 42% of random bands held), not the level type
    assert any(l.startswith("Support below: ₹94.00–₹96.00 (-4.0%) · Fair institutional zone") and
               l.endswith("· held 42% for its size and distance") for l in s)
    assert any(l.startswith("Resistance above: ₹104.00–₹106.00 (+4.0%) · Fair order block") for l in s)
    assert any("did no better than random bands of the same size" in l for l in s)
    assert any("closes below ₹90.00 (-10.0%)" in l for l in s)
    assert summary({"status": "no_chart"}) == []


def test_room_to_move():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import summary
    set_unit("₹")
    base = {"status": "ok", "last_close": 100.0, "atr": 2.0, "structure": {"call": "bullish"}, "breakers": [],
            "fvgs": [], "patterns": []}
    up = summary({**base, "inst": [{"kind": "Zone", "reactions": 3, "top": 99.0, "bottom": 98.0, "status": "fresh"}],
                  "obs": [{"kind": "OB", "scope": "swing", "top": 106.0, "bottom": 104.0, "status": "fresh"}]})
    assert "Watch first: support, 1.0% away (resistance 4.0%). The nearer level was touched first 71% of the time; " \
           "not a direction call." in up
    mid = summary({**base, "inst": [{"kind": "Zone", "reactions": 3, "top": 97.0, "bottom": 96.0, "status": "fresh"}],
                   "obs": [{"kind": "OB", "scope": "swing", "top": 105.0, "bottom": 103.0, "status": "fresh"}]})
    assert any(l.startswith("Watch first: resistance, 3.0% away (support 3.0%)") for l in mid)


def test_since_you_last_looked():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import since_text
    set_unit("₹")
    prev = {"t": 0, "last": 100.0, "call": "bullish", "support": 95.0, "resistance": 104.0}
    r = {"status": "ok", "last_close": 105.0, "structure": {"call": "bullish"}}
    t = since_text(prev, r, 7200)
    assert t == "Since you last looked (2 h ago): price +5.0%, trend unchanged, broke above the resistance at ₹104.00."
    assert since_text(prev, r, 60) is None and since_text(None, r, 7200) is None
    r2 = {"status": "ok", "last_close": 94.0, "structure": {"call": "bearish"}}
    assert "trend changed from bullish to bearish" in since_text(prev, r2, 600)


def test_approaching_a_strong_level():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import approaching
    set_unit("₹")
    base = {"status": "ok", "atr": 2.0, "atr_candle": 2.0, "obs": [], "breakers": [], "fvgs": []}
    strong = [{"kind": "Zone", "reactions": 6, "top": 99.5, "bottom": 96.5, "status": "fresh"}]   # 1.5 ATR tall
    n = approaching({**base, "last_close": 100.0, "inst": strong})
    assert n and n["side"] == "support" and n["grade"] == "Strong" and "0.5% away" in n["text"]
    assert approaching({**base, "last_close": 103.0, "inst": strong}) is None          # too far
    thin = [{"kind": "Zone", "reactions": 6, "top": 99.5, "bottom": 98.0, "status": "fresh"}]   # 0.75 ATR: 40%
    assert approaching({**base, "last_close": 100.0, "inst": thin}) is None            # only Fair: no alert


def test_last_price_tag_gives_the_exact_close():
    import random
    from marketnotch.chart import synth
    from marketnotch.chart.pipeline import analyze
    rnd = random.Random(5)
    p, cs = 500.0, []
    for _ in range(120):
        q = p * (1 + rnd.uniform(-0.015, 0.016))
        cs.append(C(p, max(p, q) * 1.003, min(p, q) * 0.997, q))
        p = q
    r = synth.render(cs, theme="dark", scale=2)
    out = analyze(r.image, r.ocr)
    assert out["last_from_tag"] is True
    assert abs(out["last_close"] - round(cs[-1].close, 2)) < 0.006
    r2 = synth.render(cs, theme="dark", scale=2, price_line=False)       # no tag: measured close is kept
    assert analyze(r2.image, r2.ocr)["last_from_tag"] is False


def test_last_session_levels(tmp_path, monkeypatch):
    from marketnotch.chart import nse
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import session_line
    (tmp_path / "latest_session.csv").write_text(
        "symbol,trade_date,open,high,low,close,prev_close,volume,turnover_inr\n"
        "ABC,2026-12-04,100,110,95,105,101,1,1\nBAD,2026-12-04,,,,50,49,1,1\n")
    monkeypatch.setenv("MARKETNOTCH_NSE_DIR", str(tmp_path))
    nse._load.cache_clear()
    try:
        s = nse.eod_session("abc")
        assert s == {"date": "2026-12-04", "open": 100.0, "high": 110.0, "low": 95.0, "close": 105.0, "prev_close": 101.0}
        assert nse.eod_session("BAD") is None and nse.eod_close("BAD") == ("2026-12-04", 50.0)
    finally:
        nse._load.cache_clear()
    set_unit("₹")
    line = session_line({"last_close": 100.0, "session": s})
    assert line == ("Last NSE session (04 Dec): high ₹110.00 (+10.0%), low ₹95.00 (-5.0%), close ₹105.00. "
                    "Price is inside that day's range.")
    assert "above that day's high" in session_line({"last_close": 111.0, "session": s})
    assert session_line({"last_close": 100.0}) is None


def test_session_lines_drawn_only_inside_the_plot():
    from marketnotch.chart import draw
    r = {"status": "ok", "plot": [0, 0, 800, 400], "last_close": 100.0, "candles": [], "bars": [], "fvgs": [],
         "obs": [], "events": [], "swings": [], "levels": [], "breakers": [], "inst": [],
         "session": {"date": "2026-12-04", "high": 110.0, "low": 95.0, "close": 105.0,
                     "y_high": 100.0, "y_low": 900.0, "y_close": 200.0}}
    texts = [s["text"] for s in draw.shapes(r, ppt=1, layers=["smc", "labels"]) if s["kind"] == "text"]
    assert any(t.startswith("Last session high") for t in texts)
    assert not any(t.startswith("Last session low") for t in texts)          # y 900 is below the plot
    assert not [s for s in draw.shapes(r, ppt=1, layers=["msw"]) if s["kind"] == "text"
                and s["text"].startswith("Last session")]


def test_glance_for_the_closed_notch():
    from marketnotch.chart.plain import glance
    base = {"status": "ok", "last_close": 100.0, "atr": 1.0, "breakers": [], "fvgs": []}
    r = {**base, "inst": [{"kind": "Zone", "reactions": 6, "top": 99.7, "bottom": 98.0, "status": "fresh"}],
         "obs": [{"kind": "OB", "scope": "swing", "top": 104.0, "bottom": 102.1, "status": "fresh"}]}
    assert glance(r) == "S −0.3% · R +2.1%"
    r["inst"][0]["top"] = 100.5
    assert glance(r) == "inside Strong level"                    # 2.5 ATR tall, price inside: 58%
    assert glance({"status": "no_chart"}) == ""


def test_watchlist_from_charts_looked_at():
    from marketnotch.chart.plain import watch_lines
    seen = {"ABC|1D": {"t": 2, "last": 100.0, "support": 95.0, "resistance": 110.0},
            "ABC|15m": {"t": 1, "last": 99.0, "support": 98.0, "resistance": 101.0},
            "XYZ|1h": {"t": 3, "last": 50.0, "support": 45.0, "resistance": 52.0},
            "SPLIT|1D": {"t": 4, "last": 1000.0, "support": 900.0, "resistance": 1100.0},
            "NIFTY|1D": {"t": 0, "last": 25000.0, "support": 24800.0, "resistance": 25200.0},
            "NONE|1D": {"t": 5, "last": 10.0}}
    closes = {"ABC": ("2026-12-04", 104.5), "XYZ": ("2026-12-04", 53.0), "SPLIT": ("2026-12-04", 500.0),
              "NIFTY": ("2026-12-04", 25100.0)}
    out = watch_lines(seen, closes.get)
    assert out == [
        "XYZ 1h: ₹53.00 (+6.0% since you looked) · closed above the resistance ₹52.00 you saw",
        "ABC 1D: ₹104.50 (+4.5% since you looked) · between support ₹95.00 (-9.1%) and resistance ₹110.00 (+5.3%)",
        "NIFTY 1D: 25,100 (+0.4% since you looked) · between support 24,800 (-1.2%) and resistance 25,200 (+0.4%)"]
    assert watch_lines({}, closes.get) == []


def _dense_chart(with_logo=True):
    """Dark chart of 2-px candles, 4 px apart, alternating teal / red, ending in a steep run of 4 teal candles
    that touch (no gap); optionally a bright green logo inside the plot."""
    import numpy as np
    img = np.full((400, 600, 3), 15, np.uint8)
    teal, red = (8, 153, 129), (242, 54, 69)
    x, y = 20, 200
    for i in range(80):
        col = teal if i % 2 else red
        img[y - 8:y + 8, x:x + 2] = col
        y += 3 if i % 2 else -3
        x += 4
    for k in range(4):                       # touching rising run
        img[y - 12 - 10 * k:y + 6 - 10 * k, x:x + 2] = teal
        x += 2
    if with_logo:
        img[300:380, 40:140] = (90, 200, 60)
    return img, x


def test_logo_of_the_same_hue_is_not_the_candle_colour():
    from marketnotch.chart.extract import find_candles
    img, _ = _dense_chart()
    pc = find_candles(img)
    ups = [c for c in pc if c.up]
    assert len(ups) >= 40                     # the teal candles, not the green logo


def test_steep_touching_run_is_split_not_dropped():
    from marketnotch.chart.extract import find_candles
    img, x_end = _dense_chart(with_logo=False)
    pc = find_candles(img)
    assert pc[-1].x1 >= x_end - 2             # the last candle of the run is read
    assert sum(1 for c in pc if c.x0 >= x_end - 8) == 4


def test_likely_range_cone():
    import math
    import random
    from marketnotch.chart.cone import cone
    rnd = random.Random(1)
    cs = [100.0]
    for _ in range(150):
        cs.append(cs[-1] * math.exp(rnd.gauss(0.002, 0.01)))     # drifting up 0.2% a candle
    cn = cone(cs, 10, 0.7)
    assert len(cn) == 10 and all(p["lo"] < cs[-1] < p["hi"] for p in cn)
    assert cn[-1]["hi"] - cn[-1]["lo"] > cn[0]["hi"] - cn[0]["lo"]          # wider further out
    mid = math.sqrt(cn[-1]["lo"] * cn[-1]["hi"])
    assert abs(mid / cs[-1] - 1) < 0.01                                      # drift removed: centred on price
    assert cone(cs[:30]) is None


def test_plain_says_which_levels_are_within_a_usual_move():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import summary
    set_unit("₹")
    r = {"status": "ok", "last_close": 100.0, "structure": {"call": "bullish"}, "breakers": [], "fvgs": [],
         "patterns": [], "inst": [{"kind": "Zone", "reactions": 3, "top": 98.0, "bottom": 97.0, "status": "fresh"}],
         "obs": [{"kind": "OB", "scope": "swing", "top": 112.0, "bottom": 110.0, "status": "fresh"}],
         "cone": {"tested": 72, "points": [{"h": 10, "lo": 96.0, "hi": 104.0}]}}
    s = summary(r)
    assert any(l.startswith("Likely range in 10 candles: ₹96.00–₹104.00 (-4.0% / +4.0%)") for l in s)
    assert "Support is within that usual move; resistance would need a bigger move than usual." in s
    assert any("inside 72% of the time" in l for l in s)
    calm = summary({**r, "vol_ratio": 0.6})
    assert any("calm stretches" in l and "inside 82%" in l and "not a breakout" in l for l in calm)
    wild = summary({**r, "vol_ratio": 1.5})
    assert any("wild stretches" in l and "only 62%" in l for l in wild)


def test_relative_strength(tmp_path):
    from marketnotch.strength import Strength
    days = [f"2026-{m:02d}-{d:02d}" for m in range(1, 5) for d in range(1, 29)][:80]
    rows = ["symbol,trade_date,open,high,low,close,prev_close,volume,turnover_inr"]
    for i, day in enumerate(days):
        rows.append(f"ABC,{day},0,0,0,{100 + i},0,0,0")                       # rising
        rows.append(f"XYZ,{day},0,0,0,{200 - i},0,0,0")                       # falling
        rows.append(f"SPL,{day},0,0,0,{(1000 if i < 70 else 500) + i},0,0,0")  # split 10 days ago
    (tmp_path / "nse_eod_prices.csv").write_text("\n".join(rows) + "\n")
    ix = ["index,trade_date,open,high,low,close,change,change_pct,pe,pb,div_yield"]
    for i, day in enumerate(days):
        ix.append(f"Nifty 50,{day},0,0,0,{1000 + i},0,0,,,")
        ix.append(f"Nifty IT,{day},0,0,0,{1000 + 2 * i},0,0,,,")
    (tmp_path / "nse_indices.csv").write_text("\n".join(ix) + "\n")
    (tmp_path / "index_members.csv").write_text("symbol,name,industry,isin,nifty50,nifty100,nifty500\n"
                                                "ABC,a,Information Technology,x,,,1\nXYZ,b,Unknown,y,,,1\n")
    st = Strength(tmp_path)
    st.load()
    a = st.of("abc")
    assert round(a["r20"], 1) == round((179 / 159 - 1) * 100, 1)
    assert a["sector"] == "Nifty IT" and a["text"].endswith("IT +3.6%: stronger than both.")
    x = st.of("XYZ")
    assert x["sector"] is None and "weaker than Nifty." in x["text"]
    assert st.of("SPL") is None              # only 10 sessions since the split: too little history
    assert st.of("NONE") is None


def test_alerts_fire_on_two_readings_in_a_row(tmp_path):
    from marketnotch.alerts import Alerts
    al = Alerts(tmp_path / "alerts.json")
    a = al.add("abc", 95.0, 100.0, "Support", now=1.0)
    assert a["dir"] == "down" and al.add("ABC", 95.05, 100.0) is None          # duplicate within 0.1%
    b = al.add("ABC", 110.0, 100.0, "Resistance", now=2.0)
    assert b["dir"] == "up"
    assert al.check("ABC", 94.0) == []                  # first reading past: wait for a second one
    assert al.check("ABC", 96.0) == []                  # back above: the misread is forgotten
    assert al.check("ABC", 94.5) == []
    fired = al.check("ABC", 94.0)
    assert [f["price"] for f in fired] == [95.0]
    assert [x["price"] for x in Alerts(tmp_path / "alerts.json").of("abc")] == [110.0]   # saved, fired one removed
    assert al.check("XYZ", 1000.0) == [] and al.add("", 1, 2) is None and al.add("A", 5, 5) is None


def test_alert_line_drawn_at_its_price():
    from marketnotch.chart import draw
    r = {"status": "ok", "plot": [0, 0, 800, 400], "last_close": 100.0, "candles": [], "bars": [], "fvgs": [],
         "obs": [], "events": [], "swings": [], "levels": [], "breakers": [], "inst": [],
         "calibration": {"slope": -0.1, "intercept": 120.0, "log": False},
         "alerts": [{"price": 105.0}, {"price": 500.0}]}
    assert draw.price_y(r, 105.0) == 150.0
    lines = [s for s in draw.shapes(r, ppt=1, layers=[]) if s["kind"] == "line"]
    assert len(lines) == 1 and lines[0]["y0"] == 150.0          # 500 is off the plot
    import math
    rl = {**r, "calibration": {"slope": -0.001, "intercept": math.log(120.0), "log": True}}
    assert abs(draw.price_y(rl, 100.0) - (math.log(100) - math.log(120)) / -0.001) < 1e-9


def test_price_map_layout():
    from marketnotch.chart.gauge import layout
    r = {"status": "ok", "last_close": 100.0, "breakers": [], "fvgs": [],
         "inst": [{"kind": "Zone", "reactions": 3, "top": 98.0, "bottom": 96.0, "status": "fresh"}],
         "obs": [{"kind": "OB", "scope": "swing", "top": 106.0, "bottom": 104.0, "status": "fresh"}],
         "cone": {"points": [{"h": 10, "lo": 97.0, "hi": 103.0}]}, "invalidation": {"price": 92.0}}
    g = layout(r)
    kinds = [i["kind"] for i in g["items"]]
    assert kinds == ["range", "support", "resistance", "inv", "price"]
    pos = {i["kind"]: i for i in g["items"]}
    assert 0 < pos["inv"]["a"] < pos["support"]["a"] < pos["support"]["b"] < pos["price"]["a"] \
        < pos["resistance"]["a"] < pos["resistance"]["b"] < 1
    assert pos["support"]["price"] == 98.0 and pos["resistance"]["price"] == 104.0
    far = layout({**r, "invalidation": {"price": 10.0}})          # far away: left off, the bar stays readable
    assert "inv" not in [i["kind"] for i in far["items"]]
    assert layout({"status": "ok", "last_close": 100.0}) is None


def test_last_touched():
    from marketnotch.chart.plain import last_touch
    cs = [{"low": 95, "high": 99}, {"low": 99, "high": 103}, {"low": 100, "high": 104}, {"low": 101, "high": 102}]
    assert last_touch(cs, {"bottom": 96, "top": 98}, True) == 3          # 3 candles before the newest one
    assert last_touch(cs, {"bottom": 103.5, "top": 105}, False) == 1
    assert last_touch(cs, {"bottom": 90, "top": 92}, True) is None


def test_opening_gap():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.pipeline import gap_of
    from marketnotch.chart.plain import gap_line
    set_unit("₹")
    s = {"date": "2026-12-04", "open": 101.0, "high": 103.0, "low": 99.5, "close": 102.0, "prev_close": 100.0}
    g = gap_of(s)
    assert g["side"] == "up" and g["filled"] and g["band"] == [0.7, 1.5] and g["same_day"] == 64
    assert gap_line(g) == ("Last session (04 Dec) opened 1.0% above the previous close ₹100.00 and came back to it "
                           "the same day (gaps of 0.7–1.5% did 64% of the time on NSE).")
    g2 = gap_of({**s, "open": 95.0, "high": 97.0, "low": 94.0})
    assert g2["side"] == "down" and not g2["filled"] and g2["band"] == [3.0, 100.0]
    assert gap_line(g2).endswith("Gaps of over 3% that stayed open filled within the next 5 sessions 44% of the "
                                 "time on NSE.")
    assert gap_of({**s, "open": 100.1}) is None and gap_of({**s, "prev_close": None}) is None


def test_nse_clock():
    from datetime import datetime
    from marketnotch.clock import clock
    assert clock(datetime(2026, 12, 7, 14, 25))["text"] == "NSE open · closes in 1h 05m (usual hours)"
    assert clock(datetime(2026, 12, 7, 9, 5))["text"] == "NSE pre-open · trading starts in 10m"
    assert clock(datetime(2026, 12, 7, 6, 0))["text"] == "NSE closed · opens today 09:15, in 3h 15m (usual hours)"
    assert clock(datetime(2026, 12, 7, 16, 0))["text"].startswith("NSE closed · opens tomorrow 09:15, in 17h 15m")
    assert clock(datetime(2026, 12, 11, 16, 0))["text"].startswith("NSE closed · opens Mon 09:15, in 65h 15m")
    assert clock(datetime(2026, 12, 12, 10, 0))["state"] == "closed"                  # Saturday
    assert clock(datetime(2026, 12, 7, 14, 25))["short"] == "NSE open · 1h 05m left"
    assert clock(datetime(2026, 12, 7, 16, 0))["short"] == "NSE opens in 17h 15m"


@pytest.mark.skipif(sys.platform != "darwin", reason="needs Apple Vision")
def test_half_size_ocr_boxes_are_in_frame_pixels():
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from marketnotch.app import ocr
    img = Image.new("RGB", (2400, 600), (15, 15, 15))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 40)
    d.text((1800, 300), "25,750.00", fill=(220, 220, 220), font=font)
    items = ocr.recognize_array(np.asarray(img))
    hit = [i for i in items if "25" in i["text"]]
    assert hit and abs(hit[0]["x0"] - 1800) < 20 and abs(hit[0]["y0"] - 305) < 25


def test_market_mood_line():
    from marketnotch.overview import mood_line
    ov = {"ok": True, "date": "2026-12-04", "indices": [{"name": "Nifty 50", "pct": 0.214}],
          "breadth": {"up": 1234, "down": 987, "flat": 50}}
    assert mood_line(ov) == "Market last session (04 Dec): Nifty +0.21%, 1,234 stocks up / 987 down."
    assert mood_line(None) is None and mood_line({"ok": False}) is None


def test_alerts_from_the_official_close(tmp_path):
    from datetime import datetime, timedelta, timezone
    from marketnotch.alerts import Alerts
    ist = timezone(timedelta(hours=5, minutes=30))
    made = datetime(2026, 12, 4, 12, 0, tzinfo=ist).timestamp()            # set during the 04 Dec session
    al = Alerts(tmp_path / "a.json")
    al.add("ABC", 95.0, 100.0, "Support", now=made)
    al.add("XYZ", 110.0, 100.0, "Resistance", now=made)
    closes = {"ABC": ("2026-12-04", 94.0), "XYZ": ("2026-12-04", 109.0)}
    fired = al.check_eod(closes.get)
    assert [(a["symbol"], d, c) for a, d, c in fired] == [("ABC", "2026-12-04", 94.0)]   # 15:30 close came after
    assert al.check_eod({"XYZ": ("2026-12-03", 120.0)}.get) == []           # a session before the alert: ignored
    assert [a["symbol"] for a, _, _ in al.check_eod({"XYZ": ("2026-12-07", 111.0)}.get)] == ["XYZ"]
    assert al.items == []


def test_glossary_uses_tested_numbers():
    from marketnotch.chart.evidence import CHANCE
    from marketnotch.glossary import terms
    t = dict(terms())
    assert "held 48%" in t["Institutional zone"] and "same size and distance held 47%" in t["Institutional zone"]
    assert f"{min(CHANCE.values())}%" in t["Held X%"] and f"{max(CHANCE.values())}%" in t["Held X%"]
    assert "no better than a random band" in t["Fair value gap (FVG)"]
    assert len(t) >= 8 and all(len(v) < 260 for v in t.values())


def test_far_level_is_marked():
    from marketnotch.chart.bias import set_unit
    from marketnotch.chart.plain import summary
    set_unit("₹")
    r = {"status": "ok", "last_close": 100.0, "atr": 1.0, "structure": {"call": "bullish"}, "breakers": [],
         "fvgs": [], "patterns": [], "inst": [{"kind": "Zone", "reactions": 3, "top": 99.5, "bottom": 99.0,
                                               "status": "fresh"}],
         "obs": [{"kind": "OB", "scope": "swing", "top": 104.0, "bottom": 102.5, "status": "fresh"}]}
    s = summary(r)
    sup = next(l for l in s if l.startswith("Support below"))
    res = next(l for l in s if l.startswith("Resistance above"))
    assert "far:" not in sup and res.endswith("· far: 2.5 typical candles away")


def test_crossings_of_levels_seen():
    from datetime import datetime, timedelta, timezone
    from marketnotch.chart.plain import crossings
    ist = timezone(timedelta(hours=5, minutes=30))
    t = datetime(2026, 12, 3, 20, 0, tzinfo=ist).timestamp()                 # looked on the evening of 03 Dec
    seen = {"ABC|1D": {"t": t, "last": 100.0, "support": 95.0, "resistance": 105.0},
            "XYZ|1h": {"t": t, "last": 50.0, "support": 45.0, "resistance": 55.0},
            "OLD|1D": {"t": t, "last": 10.0, "support": 9.0, "resistance": 11.0, "told": "2026-12-04"}}
    closes = {"ABC": ("2026-12-04", 106.0), "XYZ": ("2026-12-04", 50.5), "OLD": ("2026-12-04", 12.0)}
    out = crossings(seen, closes.get)
    assert [c["text"] for c in out] == ["ABC closed at ₹106.00, above the resistance ₹105.00 you saw "
                                        "(NSE close 2026-12-04)."]
    assert crossings(seen, {"ABC": ("2026-12-03", 106.0)}.get) == []         # that session ended before the look


def test_alert_ignores_a_price_from_another_instrument(tmp_path):
    from marketnotch.alerts import Alerts
    al = Alerts(tmp_path / "a.json")
    a = al.add("NIFTY", 3600.0, 3650.0, now=1e9)            # set on a gold chart that was read as "NIFTY"
    assert a and a["dir"] == "down"
    assert al.check("NIFTY", 24000.0) == [] and al.check("NIFTY", 24000.0) == []   # the real Nifty: up, not past
    al2 = Alerts(tmp_path / "b.json")
    al2.add("NIFTY", 3700.0, 3650.0, now=1e9)                # "up" alert: 24,000 is "past" it, but 550% away
    assert al2.check("NIFTY", 24000.0) == [] and al2.check("NIFTY", 24000.0) == []
    assert al2.check_eod(lambda s: ("2026-12-04", 24000.0)) == []
    assert al2.check("NIFTY", 3710.0) == [] and len(al2.check("NIFTY", 3712.0)) == 1   # the gold chart itself


def test_symbol_doubt_when_nse_close_is_far(monkeypatch):
    from marketnotch.chart import nse, synth
    from marketnotch.chart import pipeline
    r = synth.render(synth.walk(150, 500, 0.0005, 0.01, seed=4), theme="dark", width=1400)
    monkeypatch.setattr(nse, "eod_close", lambda s: ("2026-12-04", 2400.0))
    monkeypatch.setattr(nse, "eod_session", lambda s: None)
    out = pipeline.analyze(r.image, r.ocr, title="RELIANCE 1D", known_symbols={"RELIANCE"})
    assert out["status"] == "ok"
    assert out["nse_check"]["status"] == "symbol_doubt" and "probably not this chart" in out["nse_check"]["text"]
    assert out["meta"]["nse_listed"] is False and out["meta"]["symbol_doubt"]
    monkeypatch.setattr(nse, "eod_close", lambda s: ("2026-12-04", out["last_close"] * 1.01))
    ok = pipeline.analyze(r.image, r.ocr, title="RELIANCE 1D", known_symbols={"RELIANCE"})
    assert ok["meta"]["nse_listed"] and ok["nse_check"]["status"] in ("match", "differs")


def test_split_inside_the_chart_period(tmp_path, monkeypatch):
    from marketnotch.chart import nse
    from marketnotch.chart.pipeline import action_in_view
    from marketnotch.chart.plain import summary
    (tmp_path / "corporate_actions.csv").write_text(
        "symbol,ex_date,factor,observed,kind,confidence\nABC,2026-09-28,2,1.85,split or bonus,high\n"
        "ABC,2025-01-10,5,4.9,split or bonus,high\n")
    monkeypatch.setenv("MARKETNOTCH_NSE_DIR", str(tmp_path))
    acts = nse.actions("abc")
    assert [a["ex_date"] for a in acts] == ["2025-01-10", "2026-09-28"] and nse.actions("XYZ") == []
    assert action_in_view(acts, 1440, 120, "2026-12-04")["ex_date"] == "2026-09-28"   # 120 daily candles: ~6 months
    assert action_in_view(acts, 1440, 30, "2026-12-04") is None                        # only ~6 weeks on screen
    assert action_in_view(acts, 15, 200, "2026-12-04") is None                         # 15m: about 8 sessions
    assert action_in_view(acts, 10080, 120, "2026-12-04")["ex_date"] == "2026-09-28"   # weekly: newest one first
    assert action_in_view(acts, None, 120, "2026-12-04") is None
    r = {"status": "ok", "last_close": 100.0, "structure": {"call": "bullish"}, "breakers": [], "fvgs": [],
         "patterns": [], "inst": [], "obs": [], "corp_action": {"ex_date": "2026-09-28", "factor": 2.0}}
    assert any(l.startswith("Split or bonus (price ÷2) on 28 Sep 2026") for l in summary(r))

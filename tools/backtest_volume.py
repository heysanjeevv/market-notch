"""Do levels hold differently when price reaches them on heavy volume? (touch-day volume vs its 20-day average)

    .venv/bin/python tools/backtest_volume.py      # every candle of every Nifty 500 stock: takes a few minutes
"""
import csv
import sys
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from marketnotch.chart import nse
from marketnotch.chart.indicators import atr
from marketnotch.chart.model import Candle
from marketnotch.chart.structure import events, swing_k, swings
from marketnotch.chart.zones import breakers, major_zones, order_blocks
d = nse.data_dir()
members = {r["symbol"] for r in csv.DictReader(open(d / "index_members.csv")) if r.get("nifty500")}
rows = defaultdict(list)
for r in csv.DictReader(open(d / "nse_eod_prices.csv")):
    if r["symbol"] in members:
        rows[r["symbol"]].append(r)
T = defaultdict(lambda: [0, 0])
def add(k, ok): T[k][0] += 1; T[k][1] += bool(ok)
for s, rs in rows.items():
    rs.sort(key=lambda r: r["trade_date"])
    try:
        cs = [Candle(float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rs]
        vol = [float(r["volume"] or 0) for r in rs]
    except ValueError:
        continue
    if len(cs) < 150 or any(abs(b.close / a.close - 1) > 0.35 for a, b in zip(cs, cs[1:])):
        continue
    for t in range(120, len(cs) - 10):
        c = cs[t - 120:t + 1]          # includes today's candle t (the touch candle)
        hist = c[:-1]
        at = atr(hist, 14)[-1]
        if not at: continue
        lc, prev = c[-1], hist[-1]
        avg = sum(vol[t - 20:t]) / 20
        if not avg: continue
        vr = vol[t] / avg
        mk = swing_k(len(hist)); msw = swings(hist, mk); mev, _ = events(hist, msw, mk, "swing")
        iev, _ = events(hist, swings(hist, 2), 2)
        obs = order_blocks(hist, mev) + order_blocks(hist, iev)
        zones = [z for z in obs + breakers(hist, obs) + major_zones(hist, atr(hist, 14))
                 if z.status in ("fresh", "partial", "mitigated")]
        fut = cs[t + 1:t + 11]
        for z in zones:
            # today's candle touched the level coming from the far side (yesterday was clear of it)
            sup = prev.low > z.top and lc.low <= z.top and lc.close > z.bottom
            res = prev.high < z.bottom and lc.high >= z.bottom and lc.close < z.top
            if not (sup or res): continue
            ok = None
            for x in fut:
                if (x.close < z.bottom) if sup else (x.close > z.top): ok = False; break
                if (x.close > z.top + 0.5 * at) if sup else (x.close < z.bottom - 0.5 * at): ok = True; break
            band = "heavy (1.5x+)" if vr >= 1.5 else "light (<0.7x)" if vr < 0.7 else "normal"
            add(f"{'support' if sup else 'resistance'} touched on {band} volume: holds", ok is True)
            add(f"any level touched on {band} volume: holds", ok is True)
    # baseline: made-up band touched today, same volume split
        for sup in (True, False):
            top = prev.low - 0.2 * at if sup else prev.high + 0.8 * at
            bot = top - 0.6 * at
            hit = (lc.low <= top and lc.close > bot) if sup else (lc.high >= bot and lc.close < top)
            if not hit: continue
            ok = None
            for x in fut:
                if (x.close < bot) if sup else (x.close > top): ok = False; break
                if (x.close > top + 0.5 * at) if sup else (x.close < bot - 0.5 * at): ok = True; break
            band = "heavy (1.5x+)" if vr >= 1.5 else "light (<0.7x)" if vr < 0.7 else "normal"
            add(f"BASELINE made-up band touched on {band} volume: holds", ok is True)
for k in sorted(T):
    n, ok = T[k]; print(f"{k:<58} {100*ok/n:5.1f}%  (n={n})")

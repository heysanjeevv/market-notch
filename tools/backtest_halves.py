"""Is the level edge stable? Hold rates in the first and second half of the NSE history, with the random baseline.

    .venv/bin/python tools/backtest_halves.py
"""
import random
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_smc import load
from marketnotch.chart.indicators import atr
from marketnotch.chart.structure import events, swing_k, swings
from marketnotch.chart.zones import breakers, major_zones, order_blocks, fvgs
data = load(500)
T = defaultdict(lambda: [0, 0])
def held(fut, top, bot, bull, at):
    touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
    if touch is None: return None
    after = fut[touch:]
    broke = any((x.close < bot if bull else x.close > top) for x in after)
    bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
    return bounced and not broke
for sym, allc in data.items():
    n = len(allc)
    for t in range(120, n - 10, 5):
        half = "H1" if t < 120 + (n - 130) // 2 else "H2"
        c = allc[t - 120:t]; fut = allc[t:t + 10]; last = c[-1].close
        at = atr(c, 14)[-1]
        if not at: continue
        mk = swing_k(len(c)); mev, _ = events(c, swings(c, mk), mk, "swing"); iev, _ = events(c, swings(c, 2), 2)
        obs = order_blocks(c, mev) + order_blocks(c, iev)
        groups = [("Inst zone", major_zones(c, atr(c, 14))), ("OB", obs), ("Breaker", breakers(c, obs)), ("FVG", fvgs(c, min_size=0.05 * at))]
        for name, zs in groups:
            for z in zs:
                if z.status not in ("fresh", "partial"): continue
                bull = z.top < last if z.kind == "Zone" else z.direction == "bull"
                if bull and not (z.top < last <= z.top + 3 * at): continue
                if not bull and not (z.bottom - 3 * at <= last < z.bottom): continue
                h = held(fut, z.top, z.bottom, bull, at)
                if h is not None:
                    T[(name, half)][0] += 1; T[(name, half)][1] += h
        rnd = random.Random(hash((sym, t)) & 0xffff)
        for bull in (True, False):
            dist = rnd.uniform(0.3, 3) * at
            top = last - dist if bull else last + dist + 0.6 * at
            h = held(fut, top, top - 0.6 * at, bull, at)
            if h is not None:
                T[("RANDOM", half)][0] += 1; T[("RANDOM", half)][1] += h
for name in ("Inst zone", "OB", "Breaker", "FVG", "RANDOM"):
    print(f"{name:<10}", "  ".join(f"{h}: {100*T[(name,h)][1]/T[(name,h)][0]:5.1f}% (n={T[(name,h)][0]})" for h in ("H1", "H2")))

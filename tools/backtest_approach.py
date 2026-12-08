"""Do levels hold differently by how fast price is coming toward them (last 5 candles, in ATR)? Random baseline per speed.

    .venv/bin/python tools/backtest_approach.py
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
from marketnotch.chart.zones import breakers, major_zones, order_blocks
data = load(500)
T = defaultdict(lambda: [0, 0])
for sym, allc in data.items():
    for t in range(120, len(allc) - 10, 3):
        c = allc[t - 120:t]; fut = allc[t:t + 10]; last = c[-1].close
        at = atr(c, 14)[-1]
        if not at: continue
        m5 = (last - c[-6].close) / at          # + = rising over the last 5 candles
        mk = swing_k(len(c)); mev, _ = events(c, swings(c, mk), mk, "swing"); iev, _ = events(c, swings(c, 2), 2)
        obs = order_blocks(c, mev) + order_blocks(c, iev)
        zs = [(z, "Zone") for z in major_zones(c, atr(c, 14))] + [(z, "OB/Breaker") for z in obs + breakers(c, obs)]
        rnd = random.Random(hash((sym, t)) & 0xffff)
        for bull in (True, False):
            dd = rnd.uniform(0.3, 3)
            top = last - dd * at if bull else last + dd * at + 0.6 * at
            bot = top - 0.6 * at
            touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
            if touch is not None:
                after = fut[touch:]
                broke = any((x.close < bot if bull else x.close > top) for x in after)
                bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
                tw = -m5 if bull else m5               # move toward the band
                b = "fast (2+ ATR toward)" if tw >= 2 else "toward 0.5-2" if tw >= 0.5 else "slow / away"
                T[f"RANDOM {b}"][0] += 1
                T[f"RANDOM {b}"][1] += bounced and not broke
        for z, fam in zs:
            if z.status not in ("fresh", "partial", "mitigated"): continue
            bull = z.top < last
            if bull and not (z.top < last <= z.top + 3 * at): continue
            if not bull and not (z.bottom - 3 * at <= last < z.bottom): continue
            # candles since price last traded in the band (newest candle not counted), like plain.last_touch
            lt = None
            for k, x in enumerate(reversed(c[:-1]), start=1):
                if (x.low <= z.top) if bull else (x.high >= z.bottom):
                    lt = k; break
            dd = (last - z.top) / at if bull else (z.bottom - last) / at
            tw = -m5 if bull else m5
            dist_b = "fast (2+ ATR toward)" if tw >= 2 else "toward 0.5-2" if tw >= 0.5 else "slow / away"
            touch = next((j for j, x in enumerate(fut) if (x.low <= z.top if bull else x.high >= z.bottom)), None)
            if touch is None: continue
            after = fut[touch:]
            broke = any((x.close < z.bottom if bull else x.close > z.top) for x in after)
            bounced = any((x.close > z.top + 0.5 * at if bull else x.close < z.bottom - 0.5 * at) for x in after[1:])
            T[f"{fam} {dist_b}"][0] += 1
            T[f"{fam} {dist_b}"][1] += bounced and not broke
for k in sorted(T):
    n, ok = T[k]; print(f"{k:<44} held {100*ok/n:5.1f}%  (n={n})")

"""Do levels beat random bands of the SAME height and distance from price?

A thick band "holds" more often just by being thick (a random band 1.2 ATR tall holds about 48%, a 0.25 ATR one
about 29%), so a fixed-height random baseline flatters real levels, which are mostly thick. Here random bands get a
height of 0.2-3 ATR and a gap from price of 0-3 ATR. Their hold rate is tabled per (height, gap) cell, and every
real level is compared with the random rate of its own cell (direct standardisation). Same scoring as every other
test: touched within 10 sessions, then a close 0.5 ATR beyond the far side, without a close through it.

    .venv/bin/python tools/backtest_matched.py
"""
import bisect
import random
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_smc import load  # noqa: E402
from marketnotch.chart.indicators import atr  # noqa: E402
from marketnotch.chart.structure import events, swing_k, swings  # noqa: E402
from marketnotch.chart.zones import breakers, fvgs, major_zones, order_blocks  # noqa: E402

H_BINS = [0.2, 0.4, 0.6, 0.9, 1.3, 2.0, 3.0]
D_BINS = [0.0, 0.5, 1.0, 2.0, 3.0]


def cell(h, d):
    if not (H_BINS[0] <= h < H_BINS[-1] and D_BINS[0] <= d < D_BINS[-1]):
        return None
    return bisect.bisect_right(H_BINS, h) - 1, bisect.bisect_right(D_BINS, d) - 1


def held(fut, top, bot, bull, at):
    touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
    if touch is None:
        return None
    after = fut[touch:]
    broke = any((x.close < bot if bull else x.close > top) for x in after)
    bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
    return bounced and not broke


def main(half=None):
    data = load(500)
    R = defaultdict(lambda: [0, 0])                       # cell -> random [n, held]
    Z = defaultdict(list)                                 # family -> [(cell, held)]
    for sym, allc in data.items():
        L = len(allc)
        rnd = random.Random(hash(sym) & 0xffff)
        for t in range(120, L - 10, 3):
            if half is not None and (t < (L + 120) // 2) != (half == 1):
                continue
            c = allc[t - 120:t]
            fut = allc[t:t + 10]
            last = c[-1].close
            a = atr(c, 14)
            at = a[-1]
            if not at:
                continue
            for _ in range(4):
                bull = rnd.random() < 0.5
                h, d = rnd.uniform(0.2, 3.0), rnd.uniform(0.0, 3.0)
                top = last - d * at if bull else last + d * at + h * at
                bot = top - h * at
                ok = held(fut, top, bot, bull, at)
                if ok is not None:
                    R[cell(h, d)][0] += 1
                    R[cell(h, d)][1] += ok
            mk = swing_k(len(c))
            mev, _ = events(c, swings(c, mk), mk, "swing")
            iev, _ = events(c, swings(c, 2), 2)
            obs = order_blocks(c, mev) + order_blocks(c, iev)
            zs = ([(z, "Institutional zone") for z in major_zones(c, a)] + [(z, "Order block") for z in obs]
                  + [(z, "Breaker") for z in breakers(c, obs)] + [(z, "FVG") for z in fvgs(c)])
            for z, fam in zs:
                if z.status not in ("fresh", "partial", "mitigated"):
                    continue
                bull = z.top < last
                if not bull and not z.bottom > last:
                    continue                               # price inside: not a support / resistance ahead
                d = (last - z.top) / at if bull else (z.bottom - last) / at
                k = cell((z.top - z.bottom) / at, d)
                if k is None:
                    continue
                ok = held(fut, z.top, z.bottom, bull, at)
                if ok is not None:
                    Z[fam].append((k, ok))
    print("half:", half or "whole year")
    if half is None:
        tab = {k: round(100 * v[1] / v[0]) for k, v in sorted(R.items()) if k is not None and v[0] >= 30}
        print("CHANCE =", tab)
        print("n per cell min", min(v[0] for k, v in R.items() if k is not None))
    for fam, rows in Z.items():
        n = len(rows)
        got = sum(ok for _, ok in rows) / n
        usable = [(k, ok) for k, ok in rows if R[k][0] >= 30]
        exp = sum(R[k][1] / R[k][0] for k, _ in usable) / len(usable)
        got_u = sum(ok for _, ok in usable) / len(usable)
        print(f"{fam:<20} held {100 * got:5.1f}%  matched random {100 * exp:5.1f}%  (on {len(usable)} of {n} with "
              f"enough random: {100 * got_u:5.1f}%)  edge {100 * (got_u - exp):+.1f} pts")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)

"""Do round-number prices (₹1,300, ₹1,400, ₹250 ...) act as support and resistance on NSE stocks?

For every stock and every 3rd session: the nearest round number below and above the close (step = 1% of the
price's power of ten: ₹100 for ₹1,000-9,999, ₹10 for ₹100-999; "half" steps add the 50s / 5s) within 3 ATR. A band
of 0.6 ATR is centred on it, and the next 10 sessions are scored like every other level (touched, then closed
0.5 ATR away on the far side without closing through it). Baseline: the same band shifted to a non-round price
at the same distance from the close (a third of a step away), so distance cannot explain a difference.

    .venv/bin/python tools/backtest_round.py
"""
import math
import random
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_smc import load
from marketnotch.chart.indicators import atr


def score(fut, top, bot, bull, at):
    touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
    if touch is None:
        return None
    after = fut[touch:]
    broke = any((x.close < bot if bull else x.close > top) for x in after)
    bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
    return bounced and not broke


def main():
    data = load(500)
    T = defaultdict(lambda: [0, 0])
    for sym, allc in data.items():
        rnd = random.Random(hash(sym) & 0xffff)
        for t in range(120, len(allc) - 10, 3):
            c = allc[t - 120:t]
            fut = allc[t:t + 10]
            last = c[-1].close
            at = atr(c, 14)[-1]
            if not at or last <= 0:
                continue
            step = 10 ** (math.floor(math.log10(last)) - 1)
            for kind, s in (("round (100s)", step), ("half (50s)", step / 2)):
                for bull in (True, False):
                    lvl = math.floor(last / s) * s if bull else math.ceil(last / s) * s
                    if kind.startswith("half") and abs(lvl / step - round(lvl / step)) < 1e-9:
                        continue          # a full round number: counted above
                    if lvl == last:
                        continue
                    dd = abs(last - lvl) / at
                    if dd > 3 or dd < 0.3:
                        continue
                    b = "0.3-1" if dd <= 1 else "1-3"
                    for name, centre in ((kind, lvl), ("shifted " + kind, None)):
                        if centre is None:
                            # same distance from the close, but not on a round price: move the level by a third
                            # of a step further away or nearer (whichever keeps it on the same side)
                            off = s / 3 * (1 if rnd.random() < 0.5 else -1)
                            centre = lvl + off
                            if (bull and centre >= last) or (not bull and centre <= last):
                                centre = lvl - off
                        top, bot = centre + 0.3 * at, centre - 0.3 * at
                        if (bull and top >= last) or (not bull and bot <= last):
                            continue
                        ok = score(fut, top, bot, bull, at)
                        if ok is None:
                            continue
                        T[f"{name:<22} {b} ATR"][0] += 1
                        T[f"{name:<22} {b} ATR"][1] += ok
    for k in sorted(T):
        n, ok = T[k]
        print(f"{k:<36} held {100 * ok / n:5.1f}%  (n={n})")


if __name__ == "__main__":
    main()

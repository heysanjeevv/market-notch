"""Test the SMC rules on real NSE history: which ones actually tell you something?

    .venv/bin/python tools/backtest_smc.py [--symbols 500] [--window 120] [--ahead 10]

For every Nifty 500 stock (official NSE end-of-day prices, from MARKETNOTCH_NSE_DIR or Portfolio Intelligence AI's
data folder), a chart of `window` candles is "shown" at many points in time, read with exactly the rules Market
Notch uses, and compared with what happened over the next `ahead` candles. Stocks with a one-day move over 35%
(almost always an unadjusted split or bonus) are skipped. Every rule is compared with a baseline, so "60%" only
counts if the baseline is clearly lower. Results are a description of the past, not a forecast.
"""
import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from marketnotch.chart import nse                                     # noqa: E402
from marketnotch.chart.indicators import atr                          # noqa: E402
from marketnotch.chart.model import Candle                            # noqa: E402
from marketnotch.chart.patterns import candle_patterns              # noqa: E402
from marketnotch.chart.structure import events, swing_k, swings       # noqa: E402
from marketnotch.chart.zones import breakers, fvgs, leg_range, liquidity, major_zones, order_blocks  # noqa: E402


def load(limit):
    d = nse.data_dir()
    members = [r["symbol"] for r in csv.DictReader(open(d / "index_members.csv")) if r.get("nifty500")]
    rows = defaultdict(list)
    want = set(members[:limit])
    for r in csv.DictReader(open(d / "nse_eod_prices.csv")):
        if r["symbol"] in want:
            rows[r["symbol"]].append(r)
    out = {}
    for s, rs in rows.items():
        rs.sort(key=lambda r: r["trade_date"])
        cs = [Candle(float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rs]
        if len(cs) < 150 or any(abs(b.close / a.close - 1) > 0.35 for a, b in zip(cs, cs[1:])):
            continue
        out[s] = cs
    return out


class Tally:
    def __init__(self):
        self.n = defaultdict(int)
        self.k = defaultdict(int)

    def add(self, key, ok):
        self.n[key] += 1
        self.k[key] += bool(ok)

    def rate(self, key):
        return (100 * self.k[key] / self.n[key]) if self.n[key] else float("nan")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--symbols", type=int, default=500)
    p.add_argument("--window", type=int, default=120)
    p.add_argument("--ahead", type=int, default=10)
    p.add_argument("--step", type=int, default=5)
    a = p.parse_args()
    data = load(a.symbols)
    T = Tally()
    W, F = a.window, a.ahead
    for sym, allc in data.items():
        for t in range(W, len(allc) - F, a.step):
            c = allc[t - W:t]
            fut = allc[t:t + F]
            last = c[-1].close
            at = atr(c, 14)[-1]
            if not at:
                continue
            ret = fut[-1].close - last
            thr = 0.25 * at
            up, down = ret > thr, ret < -thr
            T.add("base: up", up)
            T.add("base: down", down)
            # ---- structure calls
            sw = swings(c, 2)
            iev, itr = events(c, sw, 2)
            mk = swing_k(len(c))
            msw = swings(c, mk)
            mev, mtr = events(c, msw, mk, "swing")
            for name, tr in (("main", mtr), ("minor", itr)):
                if tr == "bull":
                    T.add(f"{name} bullish -> up", up)
                elif tr == "bear":
                    T.add(f"{name} bearish -> down", down)
            if mtr and itr and mtr != itr:
                T.add("main vs minor disagree: main wins", up if mtr == "bull" else down)
                T.add("main vs minor disagree: minor wins", up if itr == "bull" else down)
            # fresh break: the last main break within 5 candles
            if mev and len(c) - 1 - mev[-1].index <= 5:
                T.add(f"fresh main {mev[-1].kind} -> continues", up if mev[-1].direction == "bull" else down)
            # ---- premium / discount within the main trend
            dr = leg_range(c, mev[-1] if mev else None)
            if dr and mtr in ("bull", "bear"):
                disc = last < dr["eq"]
                side = up if mtr == "bull" else down
                T.add(f"main {mtr}: in {'discount' if disc else 'premium'} -> trend move", side)
            # ---- zones: does price respect a fresh zone when it gets there?
            obs_all = order_blocks(c, mev) + order_blocks(c, iev)
            all_fvg = fvgs(c, min_size=0.05 * at)
            inst_z = major_zones(c, atr(c, 14))
            zones = obs_all + all_fvg + inst_z + breakers(c, obs_all)
            for z in zones:
                if z.status not in ("fresh", "partial", "mitigated"):
                    continue
                bull = z.bottom < last and z.direction != "bear" if z.kind == "Zone" else z.direction == "bull"
                if bull and not (z.top < last <= z.top + 3 * at):
                    continue
                if not bull and not (z.bottom - 3 * at <= last < z.bottom):
                    continue
                touch = next((j for j, x in enumerate(fut) if (x.low <= z.top if bull else x.high >= z.bottom)),
                             None)
                if touch is None:
                    continue
                after = fut[touch:]
                broke = any((x.close < z.bottom if bull else x.close > z.top) for x in after)
                bounced = any((x.close > z.top + 0.5 * at if bull else x.close < z.bottom - 0.5 * at)
                              for x in after[1:])
                key = f"{z.kind}{'' if z.kind != 'OB' else ' ' + ('main' if z.scope == 'swing' else 'minor')}"
                ok = bounced and not broke
                if z.status == "mitigated":              # touched before: does a second visit still hold?
                    T.add(f"retested level held: {key}", ok)
                    continue
                T.add(f"zone held: {key}", ok)
                if mtr in ("bull", "bear"):
                    with_trend = (bull and mtr == "bull") or (not bull and mtr == "bear")
                    T.add(f"level held: {'support' if bull else 'resistance'} in main {mtr}trend "
                          f"({'with' if with_trend else 'against'} trend)", ok)
                if z.kind == "OB":
                    # SMC "valid OB": the move away from it left a fair value gap within 3 candles
                    fv_near = any(f.direction == z.direction and z.index <= f.index <= z.index + 3 for f in all_fvg)
                    T.add(f"zone held: OB {'with' if fv_near else 'without'} FVG after it", ok)
                    # confluence: overlaps an institutional zone
                    conf = any(iz.bottom <= z.top and iz.top >= z.bottom for iz in inst_z)
                    T.add(f"zone held: OB {'inside' if conf else 'outside'} an institutional zone", ok)
                if z.kind == "Zone":
                    conf = any(o.bottom <= z.top and o.top >= z.bottom and o.status == "fresh" for o in obs_all)
                    T.add(f"zone held: Inst zone {'with' if conf else 'without'} a fresh OB inside", ok)
                    big = (z.move_atr or 0) >= 6
                    T.add(f"zone held: Inst zone move {'6+ ATR' if big else 'under 6 ATR'}", ok)
                if z.kind == "Zone":
                    T.add(f"zone held: Zone x{'5+' if z.reactions >= 5 else '2-4' if z.reactions >= 2 else '1'}",
                          bounced and not broke)
            # ---- room to move: the nearest active level below and above (as the plain summary picks them).
            # Is the side with more room the side price goes to? Which level is reached first?
            act = [z for z in zones if z.kind != "FVG" and z.status in ("fresh", "partial", "mitigated")]
            below = [z for z in act if z.top < last]
            above = [z for z in act if z.bottom > last]
            inside = [z for z in act if z.bottom <= last <= z.top]
            if below and above and not inside:
                sup = max(z.top for z in below)
                res = min(z.bottom for z in above)
                upr, dnr = res / last - 1, 1 - sup / last
                ratio = upr / dnr if dnr > 0 else None
                if ratio:
                    tag = "more room up" if ratio >= 1.5 else "more room down" if ratio <= 1 / 1.5 else "midway"
                    T.add(f"room: {tag} -> up", up)
                    T.add(f"room: {tag} -> down", down)
                first = None
                for x in fut:
                    hs, hr = x.low <= sup, x.high >= res
                    if hs or hr:
                        first = "both" if hs and hr else "support" if hs else "resistance"
                        break
                if first and first != "both":
                    T.add("room: nearer level reached first", first == ("support" if dnr < upr else "resistance"))
                    # baseline: the nearer of two random distances drawn the same way
                T.add("room: neither level reached in horizon", first is None)
            if inside:
                z = inside[0]
                T.add("inside a level: closes out of it within horizon",
                      any(x.close > z.top or x.close < z.bottom for x in fut))
                T.add("inside a level: leaves through top (vs bottom)",
                      next(((x.close > z.top) for x in fut if x.close > z.top or x.close < z.bottom), None) is True)
            # ---- price at a level now, with or without a reversal candle on the last candle
            cp = candle_patterns(c)
            pdir = cp[0]["direction"] if cp else None
            lc = c[-1]
            for z in act:
                at_sup = lc.low <= z.top and lc.close > z.bottom and lc.close <= z.top + 0.5 * at and z.top < c[-2].low
                at_res = lc.high >= z.bottom and lc.close < z.top and lc.close >= z.bottom - 0.5 * at and z.bottom > c[-2].high
                if not (at_sup or at_res):
                    continue
                res_ok = None
                for x in fut:
                    if (x.close < z.bottom) if at_sup else (x.close > z.top):
                        res_ok = False
                        break
                    if (x.close > z.top + 0.5 * at) if at_sup else (x.close < z.bottom - 0.5 * at):
                        res_ok = True
                        break
                side = "support" if at_sup else "resistance"
                want = "bull" if at_sup else "bear"
                kind = ("reversal candle" if pdir == want else "candle against" if pdir in ("bull", "bear")
                        else "doji" if pdir == "neutral" else "no pattern")
                T.add(f"at {side} now, {kind}: holds", res_ok is True)
                T.add(f"at any level now, {'reversal candle' if pdir == want else 'no reversal candle'}: holds",
                      res_ok is True)
            # baseline for the above: the same candle at a made-up band just under its low (above its high)
            for sup_side in (True, False):
                if sup_side:
                    top, bot = lc.low + 0.3 * at, lc.low - 0.3 * at
                else:
                    bot, top = lc.high - 0.3 * at, lc.high + 0.3 * at
                res_ok = None
                for x in fut:
                    if (x.close < bot) if sup_side else (x.close > top):
                        res_ok = False
                        break
                    if (x.close > top + 0.5 * at) if sup_side else (x.close < bot - 0.5 * at):
                        res_ok = True
                        break
                want = "bull" if sup_side else "bear"
                T.add(f"BASELINE made-up band, {'reversal candle' if pdir == want else 'no reversal candle'}: holds",
                      res_ok is True)
            # random-level baseline: a band 0.6 ATR tall, 1-3 ATR from price, same test
            import random
            rnd = random.Random(hash((sym, t)) & 0xffff)
            for bull in (True, False):
                dist = rnd.uniform(0.3, 3) * at
                h = 0.6 * at
                top = last - dist if bull else last + dist + h
                bot = top - h
                touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
                if touch is None:
                    continue
                after = fut[touch:]
                broke = any((x.close < bot if bull else x.close > top) for x in after)
                bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
                T.add("zone held: RANDOM BAND (baseline)", bounced and not broke)
            # ---- FVG as a magnet: does price come back to fill an open gap within the horizon?
            for z in fvgs(c, min_size=0.05 * at):
                if z.status != "fresh" or z.index < len(c) - 30:
                    continue
                gap_dist = (last - z.top) if z.direction == "bull" else (z.bottom - last)
                if not (0 < gap_dist <= 3 * at):
                    continue
                filled = any((x.low <= z.bottom if z.direction == "bull" else x.high >= z.top) for x in fut)
                reached = any((x.low <= z.top if z.direction == "bull" else x.high >= z.bottom) for x in fut)
                T.add("FVG reached (price came back to it)", reached)
                T.add("FVG filled completely", filled)
                # baseline: a level at the same distance
                lvl = last - gap_dist if z.direction == "bull" else last + gap_dist
                T.add("RANDOM level at same distance reached (baseline)",
                      any((x.low <= lvl if z.direction == "bull" else x.high >= lvl) for x in fut))
            # ---- combinations: main + minor agree, and price on the trend side of its 50-candle average
            closes = [x.close for x in c]
            ma50 = sum(closes[-50:]) / 50
            if mtr == itr == "bull" and last > ma50:
                T.add("all agree bullish (main, minor, above 50 avg) -> up", up)
            if mtr == itr == "bear" and last < ma50:
                T.add("all agree bearish (main, minor, below 50 avg) -> down", down)
            hi20 = max(x.high for x in c[-21:-1])
            lo20 = min(x.low for x in c[-21:-1])
            if last > hi20:
                T.add("close above 20-candle high -> up", up)
            if last < lo20:
                T.add("close below 20-candle low -> down", down)
            # ---- liquidity sweep in trend direction
            liq = liquidity(c, sw, tol=0.15 * at)
            swept = [q for q in liq if q["status"] == "swept" and q["at"] is not None and q["at"] >= len(c) - 5]
            for q in swept:
                if q["kind"] == "EQL":
                    T.add(f"EQL swept (sell-side grab) -> up{' in main bull' if mtr == 'bull' else ''}", up)
                else:
                    T.add(f"EQH swept (buy-side grab) -> down{' in main bear' if mtr == 'bear' else ''}", down)
    print(f"{len(data)} stocks · window {W} candles · outcome {F} candles later · move must beat 0.25 ATR\n")
    keys = sorted(k for k in T.n if "placeholder" not in k and T.n[k] and "baseline (same size" not in k)
    for k in keys:
        print(f"{k:<58} {T.rate(k):5.1f}%   (n={T.n[k]})")


if __name__ == "__main__":
    main()

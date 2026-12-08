"""Do last week's / last month's high and low act as levels? Same "held" rule as backtest_smc.py.

    .venv/bin/python tools/backtest_periods.py

For each day, the previous calendar week's (Mon-Fri) and previous month's high and low are bands 0.6 ATR tall
(centred on the level, like the random baseline). When price is 0.3-3 ATR away on the right side, a band "held" if
price came to it within 10 candles and then closed 0.5 ATR back away without closing through it.
"""
import csv
import random
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from marketnotch.chart import nse                     # noqa: E402
from marketnotch.chart.indicators import atr          # noqa: E402
from marketnotch.chart.model import Candle            # noqa: E402


def held(fut, top, bot, bull, at):
    touch = next((j for j, x in enumerate(fut) if (x.low <= top if bull else x.high >= bot)), None)
    if touch is None:
        return None
    after = fut[touch:]
    broke = any((x.close < bot if bull else x.close > top) for x in after)
    bounced = any((x.close > top + 0.5 * at if bull else x.close < bot - 0.5 * at) for x in after[1:])
    return bounced and not broke


def main():
    d = nse.data_dir()
    members = {r["symbol"] for r in csv.DictReader(open(d / "index_members.csv")) if r.get("nifty500")}
    rows = defaultdict(list)
    for r in csv.DictReader(open(d / "nse_eod_prices.csv")):
        if r["symbol"] in members:
            rows[r["symbol"]].append(r)
    T = defaultdict(lambda: [0, 0])
    for sym, rs in rows.items():
        rs.sort(key=lambda r: r["trade_date"])
        try:
            cs = [Candle(float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rs]
        except ValueError:
            continue
        ds = [date.fromisoformat(r["trade_date"]) for r in rs]
        if len(cs) < 150 or any(abs(b.close / a.close - 1) > 0.35 for a, b in zip(cs, cs[1:])):
            continue
        av = atr(cs, 14)
        rnd = random.Random(hash(sym) & 0xffff)
        for t in range(30, len(cs) - 10):
            at = av[t]
            if not at:
                continue
            last = cs[t].close
            fut = cs[t + 1:t + 11]
            wk = ds[t].isocalendar()[:2]
            prev_wk = [i for i in range(t) if ds[i].isocalendar()[:2] < wk]
            if prev_wk:
                pw = ds[prev_wk[-1]].isocalendar()[:2]
                idx = [i for i in prev_wk if ds[i].isocalendar()[:2] == pw]
                levels = {"prev week high": max(cs[i].high for i in idx), "prev week low": min(cs[i].low for i in idx)}
            else:
                levels = {}
            m = (ds[t].year, ds[t].month)
            prev_m = [i for i in range(t) if (ds[i].year, ds[i].month) < m]
            if prev_m:
                pm = (ds[prev_m[-1]].year, ds[prev_m[-1]].month)
                idx = [i for i in prev_m if (ds[i].year, ds[i].month) == pm]
                levels["prev month high"] = max(cs[i].high for i in idx)
                levels["prev month low"] = min(cs[i].low for i in idx)
            for name, lvl in levels.items():
                top, bot = lvl + 0.3 * at, lvl - 0.3 * at
                bull = lvl < last
                dist = (last - top) if bull else (bot - last)
                if not (0 < dist <= 3 * at):
                    continue
                h = held(fut, top, bot, bull, at)
                if h is not None:
                    T[f"{name} ({'support' if bull else 'resistance'})"][0] += 1
                    T[f"{name} ({'support' if bull else 'resistance'})"][1] += h
            for bull in (True, False):                                  # random band, same rules
                dist = rnd.uniform(0.3, 3) * at
                top = last - dist if bull else last + dist + 0.6 * at
                h = held(fut, top, top - 0.6 * at, bull, at)
                if h is not None:
                    T["RANDOM BAND (baseline)"][0] += 1
                    T["RANDOM BAND (baseline)"][1] += h
    for k in sorted(T):
        n, ok = T[k]
        print(f"{k:<34} held {100 * ok / n:5.1f}%  (n={n})")


if __name__ == "__main__":
    main()

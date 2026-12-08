"""Is the likely range (chart/cone.py) still honest after a quiet stretch or a wild one?

Traders say a squeeze (narrow candles) comes before a bigger move. If so, the 70% cone, which is measured over the
last 120 candles, would hold less than 70% right after a squeeze. Measured per state of the last candles:
  NR7      the last candle's high-low range is the narrowest of the last 7
  quiet    ATR(5) / ATR(60) in the lowest fifth of all dates
  wild     ATR(5) / ATR(60) in the highest fifth
Also the size of the next 10-candle move in ATR(60), by state.

    .venv/bin/python tools/backtest_squeeze.py
"""
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_smc import load  # noqa: E402
from marketnotch.chart.cone import cone  # noqa: E402


def tr(c, p):
    return max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close))


def main():
    data = load(500)
    rows = []
    for sym, cs in data.items():
        for t in range(120, len(cs) - 10, 3):
            win = cs[t - 120:t]
            cn = cone([c.close for c in win], 10, 0.7)
            if not cn:
                continue
            trs = [tr(win[i], win[i - 1]) for i in range(1, len(win))]
            a5, a60 = sum(trs[-5:]) / 5, sum(trs[-60:]) / 60
            if not a60:
                continue
            rng = [c.high - c.low for c in win[-7:]]
            nr7 = rng[-1] == min(rng)
            last = win[-1].close
            ins = {h: cn[h - 1]["lo"] <= cs[t + h - 1].close <= cn[h - 1]["hi"] for h in (5, 10)}
            move = abs(cs[t + 9].close - last) / a60
            rows.append((a5 / a60, nr7, ins, move))
    ratios = sorted(r[0] for r in rows)
    q20, q80 = ratios[len(ratios) // 5], ratios[4 * len(ratios) // 5]
    T = defaultdict(lambda: [0, 0, 0, 0.0])
    for ratio, nr7, ins, move in rows:
        keys = ["all"]
        if nr7:
            keys.append("NR7 (narrowest of 7)")
        keys.append("quiet (ATR5/ATR60 low fifth)" if ratio <= q20 else
                    "wild (ATR5/ATR60 top fifth)" if ratio >= q80 else "normal (middle three fifths)")
        for k in keys:
            T[k][0] += 1
            T[k][1] += ins[5]
            T[k][2] += ins[10]
            T[k][3] += move
    print(f"quiet <= {q20:.2f}, wild >= {q80:.2f}")
    for k, (n, i5, i10, mv) in T.items():
        print(f"{k:<32} inside 70% range: after 5 {100 * i5 / n:5.1f}%  after 10 {100 * i10 / n:5.1f}%  "
              f"avg 10-candle move {mv / n:.2f} ATR60  (n={n})")


if __name__ == "__main__":
    main()

"""How often does an opening gap get filled (price trades back to the previous close)?

    .venv/bin/python tools/backtest_gaps.py

Every Nifty 500 stock, official NSE daily prices (same data and split filter as backtest_smc.py). A gap up of g% is
an open g% above the previous close; it is "filled" when a later low (same day, or within 5 sessions) reaches the
previous close. Gap downs are the mirror. Results by gap size.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backtest_smc import load  # noqa: E402

BANDS = [(0.3, 0.7), (0.7, 1.5), (1.5, 3.0), (3.0, 100.0)]


def main():
    data = load(500)
    T = defaultdict(lambda: [0, 0, 0])
    for cs in data.values():
        for i in range(1, len(cs) - 5):
            p, c = cs[i - 1], cs[i]
            g = (c.open / p.close - 1) * 100
            for lo, hi in BANDS:
                if lo <= abs(g) < hi:
                    up = g > 0
                    same = c.low <= p.close if up else c.high >= p.close
                    week = same or any((x.low <= p.close if up else x.high >= p.close) for x in cs[i + 1:i + 6])
                    k = f"gap {'up' if up else 'down'} {lo}-{hi}%"
                    T[k][0] += 1
                    T[k][1] += same
                    T[k][2] += week
    for k in sorted(T, key=lambda k: (k.split()[1], float(k.split()[2].split('-')[0]))):
        n, s, w = T[k]
        later = 100 * (w - s) / (n - s) if n > s else float("nan")
        print(f"{k:<22} filled same day {100 * s / n:5.1f}%   within 5 sessions {100 * w / n:5.1f}%   "
              f"if not the same day, in the next 5: {later:5.1f}%   (n={n})")


if __name__ == "__main__":
    main()

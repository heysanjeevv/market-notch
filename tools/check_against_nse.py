"""Measure how exactly a real daily chart screenshot was read, against official NSE end-of-day data.

    .venv/bin/python tools/check_against_nse.py SCREENSHOT.png SYMBOL [--last 245]

Candles are matched to NSE sessions by dynamic programming on high/low, so a candle the chart has and NSE does not
(for example a Muhurat session) or the reverse is skipped instead of shifting every later comparison.
Prints the high/low error in pixels and rupees.
"""
import argparse
import statistics as st
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from marketnotch.app import ocr                       # noqa: E402
from marketnotch.chart.pipeline import analyze        # noqa: E402
from marketnotch.market import NSEStore               # noqa: E402


def align(C, D, gap):
    n, m = len(C), len(D)
    INF = float("inf")
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0
    bk = {}
    for i in range(n + 1):
        for j in range(m + 1):
            v = dp[i][j]
            if v == INF:
                continue
            if i < n and j < m:
                e = max(abs(C[i][0] - D[j][0]), abs(C[i][1] - D[j][1]))
                if v + e < dp[i + 1][j + 1]:
                    dp[i + 1][j + 1], bk[(i + 1, j + 1)] = v + e, (i, j, e)
            if i < n and v + gap < dp[i + 1][j]:
                dp[i + 1][j], bk[(i + 1, j)] = v + gap, (i, j, None)
            if j < m and v + gap < dp[i][j + 1]:
                dp[i][j + 1], bk[(i, j + 1)] = v + gap, (i, j, None)
    i, j, errs, skips = n, m, [], 0
    while (i, j) != (0, 0):
        pi, pj, e = bk[(i, j)]
        skips += e is None
        if e is not None:
            errs.append(e)
        i, j = pi, pj
    return errs, skips


def main():
    p = argparse.ArgumentParser()
    p.add_argument("image")
    p.add_argument("symbol")
    p.add_argument("--last", type=int, default=245)
    a = p.parse_args()
    img = np.asarray(Image.open(a.image).convert("RGB"))
    r = analyze(img, ocr.recognize(ocr.from_array(img)))
    if r["status"] != "ok":
        sys.exit(f"not read: {r.get('message')}")
    pp = r["calibration"]["per_px"]
    d = NSEStore().daily(a.symbol)
    if not d:
        sys.exit("no NSE data for that symbol")
    C = [(x["high"], x["low"]) for x in r["candles"]][::-1][:a.last]
    D = [(x["h"], x["l"]) for x in d][::-1][:a.last]
    errs, skips = align(C, D, 40 * pp)
    e = sorted(x / pp for x in errs)
    print(f"{r['meta'].get('symbol')} {r['meta'].get('timeframe')}: {r['n_candles']} candles, {pp:.2f}/px, "
          f"bodies visible {r['bodies_seen']:.0%}")
    print(f"matched {len(e)} sessions, skipped {skips} · high/low error px: median {st.median(e):.2f}, "
          f"p90 {e[int(.9 * len(e))]:.2f}, p99 {e[int(.99 * len(e))]:.2f}, max {e[-1]:.2f} "
          f"(median ₹{st.median(e) * pp:.1f})")


if __name__ == "__main__":
    main()

"""Measure reading accuracy on a demo chart window against its ground truth.

    .venv/bin/python tools/check_demo.py demo/RELIANCE-truth.json --window "demo chart" [--annotate out.png]
"""
from __future__ import annotations

import argparse
import json
import statistics as st

from marketnotch.app import capture, ocr
from marketnotch.chart import nse
from marketnotch.chart.draw import annotate
from marketnotch.chart.pipeline import analyze


def main():
    p = argparse.ArgumentParser()
    p.add_argument("truth")
    p.add_argument("--window", default="demo chart")
    p.add_argument("--annotate")
    a = p.parse_args()
    truth = json.load(open(a.truth))
    w = next(w for w in capture.list_windows() if a.window.lower() in w.label.lower())
    cg = capture.capture(w.wid)
    arr = capture.to_array(cg)
    r = analyze(arr, ocr.recognize(cg), title=w.title, known_symbols=nse.symbols())
    print(r["status"], r.get("message"))
    if r["status"] != "ok":
        return
    got = r["candles"]
    print(f"candles found {len(got)} / true {len(truth)}")
    n = min(len(got), len(truth))
    got, tru = got[-n:], truth[-n:]          # align from the right (latest candle)
    per_px = r["calibration"]["per_px"]
    errs = {k: [abs(g[f] - t[k]) for g, t in zip(got, tru)] for k, f in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"))}
    allv = [e for v in errs.values() for e in v]
    print(f"₹/px {per_px:.4f}  axis labels {r['calibration']['labels']}  fit residual {r['calibration']['residual_px']} px")
    for k, v in errs.items():
        print(f"  {k}: median ₹{st.median(v):.2f}  p95 ₹{sorted(v)[int(.95 * len(v)) - 1]:.2f}  max ₹{max(v):.2f}"
              f"  ({max(v) / per_px:.1f} px)")
    within = sum(e <= 1.5 * per_px for e in allv) / len(allv)
    print(f"  {within * 100:.1f}% of OHLC values within 1.5 px; median {st.median(allv) / per_px:.2f} px")
    print(f"  last close: chart ₹{got[-1]['close']:.2f} vs NSE ₹{tru[-1]['c']:.2f}")
    print("  NSE check:", r["nse_check"]["text"])
    print("  reading:", r["message"])
    if a.annotate:
        annotate(arr, r).save(a.annotate)


if __name__ == "__main__":
    main()

"""Market Notch command line.

    python -m marketnotch                  # start the notch app (auto-finds your chart)
    python -m marketnotch windows          # list windows it can read
    python -m marketnotch read [--window Safari] [--json] [--annotate out.png]
    python -m marketnotch image shot.png [--annotate out.png] [--json]
    python -m marketnotch accuracy
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _print(r: dict, as_json: bool) -> None:
    from .chart.pipeline import summary_line
    if as_json:
        slim = {k: v for k, v in r.items() if k not in ("candles", "bars", "candle_px", "ema20_px", "ema50_px")}
        print(json.dumps(slim, indent=1, default=str))
        return
    print(summary_line(r))
    if r.get("status") == "ok":
        c = r["calibration"]
        print(f"  candles {r['n_candles']} · axis labels {c['labels']} · fit {c['residual_px']} px · "
              f"₹{c['per_px']}/px · ±₹{c['error_rs']} · {r['ms']} ms")
        for l in r["levels"]:
            print(f"  {l['kind']:<10} ₹{l['price']:,.2f}  touches {l['touches']}")
        for e in r["events"][-3:]:
            print(f"  {e['kind']:<5} {e['direction']} at ₹{e['level']:,.2f}")
        for z in [z for z in r["obs"] + r["fvgs"] if z["status"] in ("fresh", "partial")][-6:]:
            print(f"  {z['label']:<9} ₹{z['bottom']:,.2f}–₹{z['top']:,.2f}  {z['status']}")
        print(f"  NSE: {r['nse_check']['text']}")


def cmd_windows(a):
    from .app import capture
    for w in capture.list_windows():
        print(f"{w.wid:>7}  {w.w:>5.0f}×{w.h:<5.0f} {w.label}")


def cmd_read(a):
    from .app import capture, ocr
    from .app.engine import Engine
    from .app.system import DATA_DIR
    from .chart.pipeline import analyze
    from .chart import nse
    if a.window:
        w = next((w for w in capture.list_windows() if a.window.lower() in w.label.lower()), None)
        if not w:
            sys.exit(f"No window matching {a.window!r}. Try: python -m marketnotch windows")
        cg = capture.capture(w.wid)
        arr = capture.to_array(cg)
        r = analyze(arr, ocr.recognize_array(arr, cg), title=w.title, known_symbols=nse.symbols())
    else:
        e = Engine(DATA_DIR)
        hit = e.scan()
        if not hit:
            print("No chart on screen.")
            return
        w, r = hit
        arr = capture.to_array(capture.capture(w.wid))
    _print(r, a.json)
    if a.annotate:
        from .chart.draw import annotate
        annotate(arr, r, candles=a.boxes).save(a.annotate)
        print(f"annotated image: {a.annotate}")


def cmd_image(a):
    import numpy as np
    from PIL import Image
    from .app import ocr
    from .chart.pipeline import analyze
    from .chart import nse
    arr = np.asarray(Image.open(a.file).convert("RGB"))
    r = analyze(arr, ocr.recognize_array(arr), known_symbols=nse.symbols())
    _print(r, a.json)
    if a.annotate:
        from .chart.draw import annotate
        annotate(arr, r, candles=a.boxes).save(a.annotate)
        print(f"annotated image: {a.annotate}")


def cmd_accuracy(a):
    from .app.system import DATA_DIR
    from .chart.tracker import Tracker
    s = Tracker(DATA_DIR / "readings.db").summary(a.symbol)
    print(json.dumps(s, indent=1) if a.json else s["text"] + f" (logged {s['logged']}, flat {s['flat']})")


def main(argv=None):
    p = argparse.ArgumentParser(prog="marketnotch", description="Rule-based chart reader at the notch. Not advice.")
    sub = p.add_subparsers(dest="cmd")
    p.add_argument("--open", action="store_true", help="keep the notch pill expanded (demos, screenshots)")
    sub.add_parser("app").set_defaults(fn=None)
    sub.add_parser("windows").set_defaults(fn=cmd_windows)
    r = sub.add_parser("read")
    r.add_argument("--window")
    r.add_argument("--json", action="store_true")
    r.add_argument("--annotate")
    r.add_argument("--boxes", action="store_true", help="also outline each detected candle")
    r.set_defaults(fn=cmd_read)
    i = sub.add_parser("image")
    i.add_argument("file")
    i.add_argument("--json", action="store_true")
    i.add_argument("--annotate")
    i.add_argument("--boxes", action="store_true")
    i.set_defaults(fn=cmd_image)
    c = sub.add_parser("accuracy")
    c.add_argument("--symbol")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_accuracy)
    a = p.parse_args(argv)
    if getattr(a, "fn", None):
        a.fn(a)
    else:
        from .app.ui import run
        run(keep_open=a.open)


if __name__ == "__main__":
    main()

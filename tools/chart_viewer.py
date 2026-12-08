"""A plain native window that shows a chart image, for testing Market Notch without a browser.

    .venv/bin/python tools/chart_viewer.py RELIANCE [--theme dark] [--n 120]

It renders real NSE end-of-day candles (from MARKETNOTCH_NSE_DIR) with the synthetic renderer and keeps the window
drawn even when other windows cover it, so captures are stable. Ground truth is written next to it as JSON.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from AppKit import (NSApplication, NSApp, NSBackingStoreBuffered, NSImage, NSImageView, NSMakeRect, NSWindow,
                    NSWindowStyleMaskClosable, NSWindowStyleMaskResizable, NSWindowStyleMaskTitled,
                    NSApplicationActivationPolicyRegular, NSImageScaleAxesIndependently)
from Foundation import NSData
from PyObjCTools import AppHelper

from marketnotch.chart import nse, synth
from marketnotch.chart.model import Candle


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("--theme", default="dark")
    p.add_argument("--n", type=int, default=120)
    p.add_argument("--tf", default="1D")
    p.add_argument("--script", action="store_true",
                   help="resize the window after 15 s and zoom the chart after 30 s (tests live re-reading)")
    p.add_argument("--fullscreen", action="store_true", help="open the chart as a full-screen window (own Space)")
    p.add_argument("--switch", metavar="SYMBOL", help="after 20 s show this symbol instead (tests chart switching)")
    a = p.parse_args()

    def load(sym):
        rows = [r for r in csv.DictReader(open(nse.data_dir() / "nse_eod_prices.csv")) if r["symbol"] == sym]
        rows = sorted(rows, key=lambda r: r["trade_date"])[-a.n:]
        return [Candle(float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rows]
    cs = load(a.symbol)
    W, H = 1100, 680
    out = Path("demo")
    out.mkdir(exist_ok=True)

    def image_for(candles, w, h):
        from PIL import Image
        r = synth.render(candles, width=w, height=h, theme=a.theme, symbol=a.symbol, tf=a.tf, scale=2)
        png = out / f"viewer-{a.symbol}.png"
        Image.fromarray(r.image).save(png)
        (out / f"viewer-{a.symbol}-truth.json").write_text(
            json.dumps([{"o": c.open, "h": c.high, "l": c.low, "c": c.close} for c in candles]))
        im = NSImage.alloc().initWithData_(NSData.dataWithContentsOfFile_(str(png)))
        im.setSize_((w, h))
        return im

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(120, 140, W, H), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable, NSBackingStoreBuffered, False)
    win.setTitle_(f"{a.symbol} · {a.tf} · NSE — chart viewer")
    v = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
    v.setImageScaling_(NSImageScaleAxesIndependently)
    v.setImage_(image_for(cs, W, H))
    win.setContentView_(v)
    win.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)

    if a.fullscreen:
        win.setCollectionBehavior_(1 << 7)                     # NSWindowCollectionBehaviorFullScreenPrimary

        def go_full():
            win.toggleFullScreen_(None)

        def fit():                                             # re-render at the full-screen size
            f = win.contentView().frame()
            v.setImage_(image_for(cs, int(f.size.width), int(f.size.height)))
            print("full screen", int(f.size.width), int(f.size.height), flush=True)
        AppHelper.callLater(1, go_full)
        AppHelper.callLater(3, fit)

    if a.switch:
        def switch():
            nonlocal cs
            cs = load(a.switch)
            a.symbol = a.switch
            f = win.contentView().frame()
            win.setTitle_(f"{a.symbol} · {a.tf} · NSE — chart viewer")
            v.setImage_(image_for(cs, int(f.size.width), int(f.size.height)))
            print("switched to", a.symbol, flush=True)
        AppHelper.callLater(20, switch)

    if a.script:
        def resize():
            w2, h2 = 1240, 760
            f = win.frame()
            win.setFrame_display_(NSMakeRect(f.origin.x, f.origin.y - (h2 - H), w2, h2 + (f.size.height - H)), True)
            v.setFrame_(NSMakeRect(0, 0, w2, h2))
            v.setImage_(image_for(cs, w2, h2))
            print("resized to", w2, h2, flush=True)

        def zoom():
            w2, h2 = 1240, 760
            v.setImage_(image_for(cs[-60:], w2, h2))
            print("zoomed to last 60 candles", flush=True)

        AppHelper.callLater(15, resize)
        AppHelper.callLater(30, zoom)
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()

"""Market Notch UI: notch pill, chart overlay, menu-bar menu. Thin shell around `engine.Engine`.

Runs as an accessory app (no Dock icon). All numbers come from `marketnotch.chart`; this file only draws them.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import date
from typing import Optional

import objc
from AppKit import (NSAlert, NSAlertFirstButtonReturn, NSApp, NSApplication, NSApplicationActivationPolicyAccessory,
                    NSBackingStoreBuffered, NSBezierPath, NSColor, NSFont, NSFontAttributeName,
                    NSForegroundColorAttributeName, NSMakeRect, NSMenu, NSMenuItem, NSPanel, NSScreen,
                    NSStatusBar, NSTrackingActiveAlways, NSTrackingArea, NSTrackingInVisibleRect,
                    NSTrackingMouseEnteredAndExited, NSView, NSWindow, NSWindowCollectionBehaviorCanJoinAllSpaces,
                    NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorIgnoresCycle,
                    NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless,
                    NSWindowStyleMaskNonactivatingPanel, NSAttributedString, NSStringDrawingUsesLineFragmentOrigin,
                    NSParagraphStyleAttributeName, NSMutableParagraphStyle, NSLineBreakByWordWrapping,
                    NSAnimationContext)
from AppKit import NSImage, NSImageView, NSImageScaleProportionallyUpOrDown
from Foundation import NSData, NSObject, NSTimer
from PyObjCTools import AppHelper

from ..chart import draw
from ..chart.bias import rs, set_unit
from ..chart.explain import explain
from ..chart.snapshot import Snapshot
from ..market import NSEStore
from ..overview import Overview
from ..strength import Strength
from ..alerts import Alerts
from . import capture, system
from .engine import Engine
from .steady import BIG_CHANGE, Steady, changed_share, small_frame

NOTIFY_KINDS = {"bias_flip", "zone_enter", "near_level", "alert_hit", "alert_eod", "crossed"}
NOTIFY_COOLDOWN_S = 300
PILL_LEVEL = 27          # above the menu bar (24) and status items (25)
OVERLAY_LEVEL = 3        # floating; hidden whenever another window covers the chart

BIAS_COL = {"bullish": (0.15, 0.80, 0.51), "bearish": (0.96, 0.29, 0.33), "neutral": (0.75, 0.75, 0.78)}


def log(msg: str) -> None:
    """One line per state change to stdout (no frames, no prices beyond what the pill shows)."""
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def rgba(c, a=1.0):
    if len(c) == 3 and max(c) > 1:
        c = tuple(x / 255 for x in c)
    return NSColor.colorWithSRGBRed_green_blue_alpha_(c[0], c[1], c[2], a)


def text(s, size=12, col=(1, 1, 1), a=1.0, weight=0.0, mono=False, wrap_w=None):
    f = (NSFont.monospacedDigitSystemFontOfSize_weight_(size, weight) if mono
         else NSFont.systemFontOfSize_weight_(size, weight))
    attrs = {NSFontAttributeName: f, NSForegroundColorAttributeName: rgba(col, a)}
    if wrap_w:
        ps = NSMutableParagraphStyle.alloc().init()
        ps.setLineBreakMode_(NSLineBreakByWordWrapping)
        attrs[NSParagraphStyleAttributeName] = ps
    return NSAttributedString.alloc().initWithString_attributes_(str(s), attrs)


def text_h(att, w):
    return att.boundingRectWithSize_options_((w, 10000), NSStringDrawingUsesLineFragmentOrigin).size.height


# ====================================================================== overlay
class OverlayView(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(OverlayView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.reading = None
        self.scale = 2.0
        self.layers = None
        return self

    def isFlipped(self):
        return True

    def drawRect_(self, rect):
        try:
            self._draw(rect)
        except Exception:                        # a drawing error must never take the app down: log it
            import traceback
            log("draw error: " + traceback.format_exc(limit=6).replace("\n", " | ")[-900:])

    @objc.python_method
    def _draw(self, rect):
        r = self.reading
        if not r or r.get("status") != "ok":
            return
        set_unit(r.get("unit", "₹"))
        k = 1.0 / self.scale
        measure = lambda t, sz: text(t, sz, (1, 1, 1), 1, 0.5).size().width
        for s in draw.shapes(r, ppt=self.scale, measure=measure, layers=self.layers):
            col = s["color"]
            a = s.get("alpha", 1)
            if s["kind"] == "rect":
                p = NSBezierPath.bezierPathWithRect_(NSMakeRect(s["x0"] * k, s["y0"] * k, (s["x1"] - s["x0"]) * k,
                                                                (s["y1"] - s["y0"]) * k))
                rgba(col, a).setFill()
                p.fill()
                rgba(col, s.get("border", 0.6)).setStroke()
                p.setLineWidth_(1.0)
                if s.get("dashed"):
                    p.setLineDash_count_phase_([4.0, 3.0], 2, 0)
                p.stroke()
            elif s["kind"] == "line":
                p = NSBezierPath.bezierPath()
                p.moveToPoint_((s["x0"] * k, s["y0"] * k))
                p.lineToPoint_((s["x1"] * k, s["y1"] * k))
                p.setLineWidth_(s.get("width", 1))
                if s.get("dashed"):
                    p.setLineDash_count_phase_([6.0, 4.0], 2, 0)
                rgba(col, a).setStroke()
                p.stroke()
            elif s["kind"] == "poly":
                p = NSBezierPath.bezierPath()
                pts = s["points"]
                p.moveToPoint_((pts[0][0] * k, pts[0][1] * k))
                for x, y in pts[1:]:
                    p.lineToPoint_((x * k, y * k))
                p.closePath()
                rgba(col, a).setFill()
                p.fill()
            elif s["kind"] == "polyline":
                p = NSBezierPath.bezierPath()
                pts = s["points"]
                p.moveToPoint_((pts[0][0] * k, pts[0][1] * k))
                for x, y in pts[1:]:
                    p.lineToPoint_((x * k, y * k))
                p.setLineWidth_(s.get("width", 1))
                rgba(col, a).setStroke()
                p.stroke()
            elif s["kind"] == "text":
                if s.get("bg"):
                    b = s["bg"]
                    bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                        NSMakeRect(b[0] * k, b[1] * k, (b[2] - b[0]) * k, (b[3] - b[1]) * k), 3, 3)
                    rgba(col, 0.92 * a).setFill()
                    bg.fill()
                text(s["text"], s.get("size", 10.5), (1, 1, 1), min(1.0, a + 0.3), 0.5).drawAtPoint_((s["x"] * k, s["y"] * k))
        self._badge(r, k)

    @objc.python_method
    def _badge(self, r, k):
        call = (r.get("structure") or {}).get("call") or r["bias"]["bias"]
        col = BIAS_COL[call]
        label = f"Market Notch · {call.capitalize()} structure"
        att = text(label, 11.5, col, 1, 0.5)
        w = att.size().width + 20
        x = (r["plot"][0] + r["plot"][2]) / 2 * k - w / 2
        y = r["plot"][1] * k + 6
        bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, 22), 11, 11)
        rgba((0.06, 0.07, 0.09), 0.85).setFill()
        bg.fill()
        rgba(col, 0.9).setStroke()
        bg.setLineWidth_(1)
        bg.stroke()
        att.drawAtPoint_((x + 10, y + 3.5))


def make_overlay():
    w = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 100, 100),
                                                                     NSWindowStyleMaskBorderless,
                                                                     NSBackingStoreBuffered, False)
    w.setOpaque_(False)
    w.setBackgroundColor_(NSColor.clearColor())
    w.setIgnoresMouseEvents_(True)          # click-through
    w.setHasShadow_(False)
    w.setLevel_(OVERLAY_LEVEL)
    w.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary
                             | NSWindowCollectionBehaviorIgnoresCycle | NSWindowCollectionBehaviorFullScreenAuxiliary)
    v = OverlayView.alloc().initWithFrame_(NSMakeRect(0, 0, 100, 100))
    w.setContentView_(v)
    return w, v


# ====================================================================== pill
class NotchPanel(NSPanel):
    """Borderless panel that may sit over the menu bar / notch (macOS would otherwise push it below)."""

    def constrainFrameRect_toScreen_(self, rect, screen):
        return rect

    def canBecomeKeyWindow(self):
        return False


class LargeImageView(NSImageView):
    """Full-size view of the notch snapshot; any click closes it."""
    def acceptsFirstMouse_(self, e):
        return True

    def mouseDown_(self, e):
        self.window().orderOut_(None)


class PillView(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(PillView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.app = None
        self.expanded = False
        self.buttons = []
        self.flash_until = 0.0
        ta = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect, self, None)
        self.addTrackingArea_(ta)
        return self

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, e):
        return True

    def mouseEntered_(self, e):
        self.app.hover(True)

    def mouseExited_(self, e):
        self.app.hover(False)

    def mouseDown_(self, e):
        p = self.convertPoint_fromView_(e.locationInWindow(), None)
        for (x, y, w, h), action in self.buttons:
            if x <= p.x <= x + w and y <= p.y <= y + h:
                self.app.button(action)
                return
        if not self.expanded:
            self.app.hover(True)

    # ---------------------------------------------------------------- drawing
    def drawRect_(self, rect):
        try:
            self._draw(rect)
        except Exception:                        # a drawing error must never take the app down: log it
            import traceback
            log("draw error: " + traceback.format_exc(limit=6).replace("\n", " | ")[-900:])

    @objc.python_method
    def _draw(self, rect):
        set_unit(((self.app.reading or {}) if getattr(self, "app", None) else {}).get("unit", "₹"))
        b = self.bounds()
        W, H = b.size.width, b.size.height
        rad = 14 if self.expanded else H / 2
        p = NSBezierPath.bezierPath()
        p.moveToPoint_((0, 0))
        p.lineToPoint_((W, 0))
        p.lineToPoint_((W, H - rad))
        p.appendBezierPathWithArcFromPoint_toPoint_radius_((W, H), (W - rad, H), rad)
        p.lineToPoint_((rad, H))
        p.appendBezierPathWithArcFromPoint_toPoint_radius_((0, H), (0, H - rad), rad)
        p.closePath()
        rgba((0, 0, 0), 1.0).setFill()
        p.fill()
        if time.time() < self.flash_until:
            r = self.app.reading or {}
            col = BIAS_COL.get((r.get("bias") or {}).get("bias", "neutral"), (1, 1, 1))
            rgba(col, 0.9).setStroke()
            p.setLineWidth_(2)
            p.stroke()
        self.buttons = []
        if self.expanded:
            self._expanded(W, H)
        else:
            self._collapsed(W, H)

    @objc.python_method
    def _status(self):
        r = self.app.reading or {}
        st = r.get("status")
        m = r.get("meta") or {}
        head = " ".join(x for x in (m.get("symbol"), m.get("timeframe")) if x)
        if self.app.settings.get("paused"):
            return (0.6, 0.6, 0.6), "Paused", ""
        if st == "ok":
            call = (r.get("structure") or {}).get("call") or r["bias"]["bias"]
            return BIAS_COL[call], call.capitalize(), head or "Chart"
        if st == "no_axis":
            return (1, 0.75, 0.2), "Price axis not visible", head or "Chart found"
        if st == "no_permission":
            return (1, 0.75, 0.2), "Needs Screen Recording", ""
        if st == "starting":
            return (0.6, 0.6, 0.6), "Looking for a chart…", ""
        return (0.55, 0.55, 0.58), "No chart on screen", ""

    @objc.python_method
    def _collapsed(self, W, H):
        col, main, head = self._status()
        cy = H / 2
        d = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(14, cy - 4, 8, 8))
        rgba(col).setFill()
        d.fill()
        a1 = text(head, 12, (0.85, 0.85, 0.88), 1, 0.4) if head else None
        a2 = text(main, 12, col, 1, 0.6, mono=True)
        x = 28
        if a1:
            a1.drawAtPoint_((x, cy - a1.size().height / 2))
            x += a1.size().width + 8
        a2.drawAtPoint_((x, cy - a2.size().height / 2))
        r = self.app.reading or {}
        if r.get("status") != "ok" and not self.app.settings.get("paused"):
            from ..clock import clock
            from ..market import ist_now
            c = clock(ist_now().replace(tzinfo=None))
            x += a2.size().width + 10
            a3 = text(c["short"], 11.5,
                      (0.45, 0.8, 0.55) if c["state"] == "open" else (0.72, 0.74, 0.8), 1, 0.4)
            if x + a3.size().width < W - 12:
                a3.drawAtPoint_((x, cy - a3.size().height / 2))
        if r.get("status") == "ok" and not self.app.settings.get("paused"):
            from ..chart.plain import glance
            g = glance(r)
            x += a2.size().width + 10
            if g and x < W - 20:
                a3 = text(g, 11.5, (0.72, 0.74, 0.8), 1, 0.4, mono=True)
                a3.drawAtPoint_((x, cy - a3.size().height / 2))

    @objc.python_method
    def _price_map(self, r, x, y, wrap):
        """The price map (chart/gauge.py): where price is between support and resistance, the likely range and
        the trend-change price, on one bar."""
        from ..chart.gauge import layout
        g = layout(r)
        if not g:
            return y
        bar_y, bar_h = y + 16, 14
        bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, bar_y, wrap, bar_h), 4, 4)
        rgba((0.16, 0.16, 0.19), 1).setFill()
        bg.fill()
        cols = {"range": (0.55, 0.6, 1.0), "support": (0.18, 0.63, 0.43), "resistance": (0.82, 0.27, 0.31),
                "inside": (1.0, 0.75, 0.25)}
        labels_below, labels_top = [], []
        for it in g["items"]:
            xa, xb = x + it["a"] * wrap, x + it["b"] * wrap
            k = it["kind"]
            if k == "range":
                rr = NSBezierPath.bezierPathWithRect_(NSMakeRect(xa, bar_y + 4, max(2, xb - xa), bar_h - 8))
                rgba(cols[k], 0.45).setFill()
                rr.fill()
                labels_below.append((xa, f"likely {rs(it['lo'])}–{rs(it['hi'])}", cols[k], "left"))
            elif k in ("support", "resistance", "inside"):
                rr = NSBezierPath.bezierPathWithRect_(NSMakeRect(xa, bar_y, max(3, xb - xa), bar_h))
                rgba(cols[k], 0.85).setFill()
                rr.fill()
                word = {"support": "support", "resistance": "resistance", "inside": "in a level"}[k]
                labels_top.append((k, f"{word} {rs(it['price'])}", cols[k], (xa + xb) / 2))
            elif k == "inv":
                ln = NSBezierPath.bezierPath()
                ln.moveToPoint_((xa, bar_y - 3))
                ln.lineToPoint_((xa, bar_y + bar_h + 3))
                ln.setLineWidth_(1.5)
                ln.setLineDash_count_phase_([2.0, 2.0], 2, 0)
                rgba((0.75, 0.75, 0.8), 1).setStroke()
                ln.stroke()
                labels_below.append((xa, f"trend changes {rs(it['price'])}", (0.7, 0.7, 0.75), "left"))
            elif k == "price":
                tri = NSBezierPath.bezierPath()
                tri.moveToPoint_((xa - 5, bar_y - 6))
                tri.lineToPoint_((xa + 5, bar_y - 6))
                tri.lineToPoint_((xa, bar_y + 1))
                tri.closePath()
                rgba((1, 1, 1), 1).setFill()
                tri.fill()
                ln = NSBezierPath.bezierPath()
                ln.moveToPoint_((xa, bar_y))
                ln.lineToPoint_((xa, bar_y + bar_h))
                ln.setLineWidth_(2)
                rgba((1, 1, 1), 1).setStroke()
                ln.stroke()
                labels_top.insert(0, ("price", f"now {rs(it['price'])}", (1, 1, 1), xa))
        # labels under the bar, left to right, without overlapping
        ly = bar_y + bar_h + 3
        next_free = x
        for lx, txt, col, _ in sorted(labels_below):
            a = text(txt, 9.5, col, 1, 0.45)
            w = a.size().width
            px = min(max(lx - w / 2, next_free), x + wrap - w)
            if px < next_free - 1:
                continue
            a.drawAtPoint_((px, ly))
            next_free = px + w + 8
        # labels above the bar: price over its marker first, support at the left edge, resistance at the right
        # edge, a level price is inside centred; a label that would overlap one already placed is left out
        taken = []
        for k, txt, col, cx in labels_top:
            a = text(txt, 9.5, col, 1, 0.55 if k == "price" else 0.45)
            w = a.size().width
            px = x if k == "support" else x + wrap - w if k == "resistance" else cx - w / 2
            px = min(max(px, x), x + wrap - w)
            if any(px < b and px + w > a0 for a0, b in taken):
                continue
            taken.append((px - 6, px + w + 6))
            a.drawAtPoint_((px, y))
        return ly + 18

    @objc.python_method
    def _glossary(self, x, y, wrap):
        """A button that opens plain definitions of the words used above."""
        app = self.app
        open_ = getattr(app, "glossary_open", False)
        self._btn(x, y, "Hide the word list" if open_ else "What do these words mean?", "glossary", on=open_ or None)
        y += 28
        if open_:
            from ..glossary import terms
            for word, meaning in terms():
                a = text(f"{word}: {meaning}", 11, (0.85, 0.85, 0.9), wrap_w=wrap)
                h = text_h(a, wrap)
                a.drawInRect_(NSMakeRect(x, y, wrap, h))
                y += h + 3
            y += 6
        return y

    @objc.python_method
    def _alert_row(self, r, x, y, wrap):
        """Bell buttons for the nearest support / resistance, and the alerts set on this symbol (tap to remove)."""
        from ..chart.plain import levels_near
        app = self.app
        sym = (r.get("meta") or {}).get("symbol")
        if not sym or not r.get("last_close"):
            return y
        _, bel, abv = levels_near(r)
        mine = app.alerts.of(sym)
        if not (bel or abv or mine):
            return y
        text("Alerts", 10.5, (0.6, 0.6, 0.65)).drawAtPoint_((x, y + 4))
        bx = x + 44
        if bel:
            bx = self._btn(bx, y, f"🔔 at support {rs(bel['top'])}", "alert:sup", on=None)
        if abv:
            bx = self._btn(bx, y, f"🔔 at resistance {rs(abv['bottom'])}", "alert:res", on=None)
        y += 28
        if mine:
            bx = x + 44
            for al in mine[:4]:
                lbl = f"{'▼' if al['dir'] == 'down' else '▲'} {rs(al['price'])}  ✕"
                w = text(lbl, 11, (1, 1, 1), 1, 0.45).size().width + 18
                if bx + w > x + wrap:
                    break
                bx = self._btn(bx, y, lbl, f"unalert:{al['id']}", on=True)
            y += 28
        return y + 4

    @objc.python_method
    def _watch_lines(self):
        import json
        from ..chart import nse
        from ..chart.plain import watch_lines
        app = self.app
        seen = getattr(app, "seen", None)
        if seen is None:
            try:
                seen = json.loads((system.DATA_DIR / "seen.json").read_text())
            except (OSError, ValueError):
                seen = {}
        ov = app.overview.data or {}
        idx = {"NIFTY": "Nifty 50", "BANKNIFTY": "Nifty Bank"}

        def close_of(sym):
            ref = nse.eod_close(sym)
            if ref:
                return ref
            name = idx.get(sym)
            for h in ov.get("indices") or []:
                if name and h["name"] == name:
                    return ov.get("date"), h["close"]
            return None
        try:
            return watch_lines(seen, close_of)
        except Exception:
            return []

    @objc.python_method
    def _btn(self, x, y, label, action, on=None, w=None):
        att = text(label, 11, (1, 1, 1) if on is not False else (0.75, 0.75, 0.78), 1, 0.45)
        bw = w or att.size().width + 18
        rr = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, bw, 22), 7, 7)
        rgba((0.22, 0.55, 0.95) if on else (0.18, 0.18, 0.2), 1).setFill()
        rr.fill()
        att.drawAtPoint_((x + (bw - att.size().width) / 2, y + 4))
        self.buttons.append(((x, y, bw, 22), action))
        return x + bw + 6

    @objc.python_method
    def _board(self, x, y, wrap, rows):
        """Index board: one tile per index (overview.board), 3 per row. Tinted green / red by the day's change;
        ▲ / ▼ are the index's own members that closed up / down, with a thin bar of the split."""
        green, red, grey = (0.15, 0.80, 0.51), (0.96, 0.29, 0.33), (0.6, 0.6, 0.65)
        cols, gap, th = 3, 6, 42
        cw = (wrap - gap * (cols - 1)) / cols
        for i, rw in enumerate(rows):
            cx = x + (i % cols) * (cw + gap)
            cy = y + (i // cols) * (th + gap)
            pct = rw.get("pct")
            vix = rw["name"] == "India VIX"
            col = grey if pct is None or pct == 0 else (green if pct > 0 else red)
            tint = grey if vix or col is grey else col
            box = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(cx, cy, cw, th), 7, 7)
            rgba(tint, 0.14).setFill()
            box.fill()
            text(rw["short"], 11, (0.95, 0.95, 0.97), 1, 0.5).drawAtPoint_((cx + 7, cy + 4))
            pt = text("n/a" if pct is None else f"{pct:+.2f}%", 11, col, 1, 0.6, mono=True)
            pt.drawAtPoint_((cx + cw - 7 - pt.size().width, cy + 4))
            text(f"{rw['close']:,.2f}", 10, grey, mono=True).drawAtPoint_((cx + 7, cy + 20))
            if rw.get("n"):
                dn = text(f"▼{rw['down']}", 10, red, mono=True)
                dn.drawAtPoint_((cx + cw - 7 - dn.size().width, cy + 20))
                up = text(f"▲{rw['up']}", 10, green, mono=True)
                up.drawAtPoint_((cx + cw - 11 - dn.size().width - up.size().width, cy + 20))
                bw = cw - 14
                fu = rw["up"] / rw["n"]
                fd = rw["down"] / rw["n"]
                rgba(green, 0.85).setFill()
                NSBezierPath.fillRect_(NSMakeRect(cx + 7, cy + 35, bw * fu, 3))
                rgba(red, 0.85).setFill()
                NSBezierPath.fillRect_(NSMakeRect(cx + 7 + bw * (1 - fd), cy + 35, bw * fd, 3))
            elif vix:
                text("fear gauge", 9.5, grey).drawAtPoint_((cx + cw - 58, cy + 21))
        n_rows = (len(rows) + cols - 1) // cols
        y += n_rows * (th + gap)
        text("▲ / ▼ = the index's own stocks that closed up / down (NSE constituent lists and bhavcopy)", 9.5,
             grey).drawAtPoint_((x, y))
        return y + 18

    @objc.python_method
    def _expanded(self, W, H):
        app = self.app
        r = app.reading or {}
        col, main, head = self._status()
        x, y = 18, 12 + app.top_inset
        wrap = W - 36
        d = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x, y + 7, 10, 10))
        rgba(col).setFill()
        d.fill()
        t = text(main, 19, col, 1, 0.7, mono=True)
        t.drawAtPoint_((x + 18, y))
        if head:
            text(head, 13, (0.85, 0.85, 0.88), 1, 0.5).drawAtPoint_((x + 26 + t.size().width, y + 5))
        y += 30
        snap = app.snap_img if app.settings.get("display") == "notch" else None
        if snap is not None and r.get("status") == "ok":
            iw, ih = app.snap.size
            h = min(wrap * ih / max(iw, 1), 380)
            w = h * iw / max(ih, 1)
            ix = x + (wrap - w) / 2
            snap.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                NSMakeRect(ix, y, w, h), NSMakeRect(0, 0, 0, 0), 2, 1.0, True, None)
            self.buttons.append(((ix, y, w, h), "view"))
            age = int(time.time() - app.snap.taken)
            text(f"Analysed screenshot · {age}s ago · click to view large · only the latest is kept, "
                 f"in memory", 9.5, (0.55, 0.55, 0.6)).drawAtPoint_((x, y + h + 3))
            y += h + 20
        if r.get("status") == "ok":
            st = r.get("structure") or {}
            plain = list(r.get("plain") or [])
            if getattr(app, "since_line", None):
                plain.append(app.since_line)
            meta = r.get("meta") or {}
            if meta.get("nse_listed"):
                rel = app.strength.of(meta.get("symbol"))          # official NSE closes, see strength.py
                if rel and rel.get("text"):
                    plain.append(rel["text"])
                from ..overview import mood_line
                ml = mood_line(app.overview.data)
                if ml:
                    plain.append(ml)
            details = bool(getattr(app, "details_open", False))
            if plain:
                # the chart in plain words (computed, see chart/plain.py), first, for anyone. By default only the
                # essentials: the trend, the nearest support / resistance and the price that changes the trend.
                text("In simple words", 11, (1.0, 0.85, 0.4), weight=0.5).drawAtPoint_((x, y))
                y += 17
                y = self._price_map(r, x, y, wrap)
                key, rest = essentials(plain)
                for ln in key + (rest if details else []):
                    a = text("• " + ln, 12.5 if not details else 12, (0.95, 0.95, 0.97), wrap_w=wrap)
                    h = text_h(a, wrap)
                    a.drawInRect_(NSMakeRect(x, y, wrap, h))
                    y += h + 3
                if details:
                    a = text("Tested on NSE 2026: a level's chance comes from its size and distance, not its type; "
                             "trend calls did not predict the next candles. A description, not advice.", 9.5,
                             (0.55, 0.55, 0.6), wrap_w=wrap)
                    h = text_h(a, wrap)
                    a.drawInRect_(NSMakeRect(x, y, wrap, h))
                    y += h + 8
                else:
                    y += 4
            y = self._alert_row(r, x, y, wrap)
            self._btn(x, y, "Less details ▴" if details else "More details ▾", "details", on=None)
            y += 30
        if r.get("status") == "ok" and getattr(app, "details_open", False):
            st = r.get("structure") or {}
            y = self._glossary(x, y, wrap)
            a = text("Market structure: " + st.get("why", ""), 12, (0.93, 0.93, 0.95), wrap_w=wrap)
            h = text_h(a, wrap)
            a.drawInRect_(NSMakeRect(x, y, wrap, h))
            y += h + 4
            ra = (r.get("read_as") or {}).get("text")
            if ra:
                text(ra, 10.5, (0.6, 0.75, 0.95)).drawAtPoint_((x, y))
                y += 16
            for note in r["bias"].get("notes") or []:
                if "zoom" in note:
                    a = text("⚠︎ " + note, 11, (1, 0.75, 0.3), wrap_w=wrap)
                    h = text_h(a, wrap)
                    a.drawInRect_(NSMakeRect(x, y, wrap, h))
                    y += h + 2
            lay = app.settings["layers"]
            if "smc" in lay:
                smc = r.get("smc") or {}
                text("Smart Money Concept", 11, (0.6, 0.75, 0.95), weight=0.5).drawAtPoint_((x, y))
                text(smc.get("text", ""), 11, (0.85, 0.85, 0.9)).drawAtPoint_((x + 150, y))
                y += 17
                for k, (name, ok) in enumerate(smc.get("items") or []):
                    cx = x + (k % 2) * (wrap / 2)
                    text(("✓ " if ok else "✗ ") + name, 11.5, (0.35, 0.85, 0.55) if ok else (0.6, 0.6, 0.65)
                         ).drawAtPoint_((cx, y))
                    if k % 2:
                        y += 17
                if len(smc.get("items") or []) % 2:
                    y += 17
                no = sum(z["status"] == "fresh" for z in r["obs"])
                nf = sum(z["status"] in ("fresh", "partial") for z in r["fvgs"])
                nb = sum(z["status"] in ("fresh", "mitigated") for z in r.get("breakers", []))
                rest = [q for q in r.get("liquidity", []) if q["status"] == "resting"]
                liq = " · ".join(f"{q['kind']} {rs(q['price'])}" for q in rest[-2:]) or "none resting"
                text(f"{no} fresh OB · {nf} open FVG · {nb} breaker · liquidity: {liq}", 11, (0.75, 0.75, 0.8)
                     ).drawAtPoint_((x, y))
                y += 17
                dr = r.get("dealing_range")
                if dr:
                    text(f"Price is in {dr['zone']} (50% of range at {rs(dr['eq'])})", 11, (0.75, 0.75, 0.8)
                         ).drawAtPoint_((x, y))
                    y += 17
                y += 4
            if "msw" in lay:
                last = r["last_close"]
                iz = r.get("inst", [])
                above = min((z for z in iz if z["bottom"] > last), key=lambda z: z["bottom"], default=None)
                below = max((z for z in iz if z["top"] < last), key=lambda z: z["top"], default=None)
                inside = next((z for z in iz if z["bottom"] <= last <= z["top"]), None)
                text("Institutional Zone", 11, (0.45, 0.6, 1.0), weight=0.5).drawAtPoint_((x, y))
                text(f"{len(iz)} zones on screen", 11, (0.85, 0.85, 0.9)).drawAtPoint_((x + 150, y))
                y += 17
                bits = []
                if inside:
                    bits.append(f"inside {rs(inside['bottom'])}–{rs(inside['top'])}")
                if above:
                    bits.append(f"above {rs(above['bottom'])}–{rs(above['top'])}")
                if below:
                    bits.append(f"below {rs(below['bottom'])}–{rs(below['top'])}")
                text(" · ".join(bits) or "none near price", 11.5, (0.8, 0.85, 1.0)).drawAtPoint_((x, y))
                y += 21
            if "pat" in lay:
                pats = r.get("patterns") or []
                cp = r.get("candle_pattern")
                bits = [f"{p['name']} ({p['status']})" for p in pats] + ([f"last candle: {cp['name']}"] if cp else [])
                text("Patterns", 11, (0.7, 0.55, 1.0), weight=0.5).drawAtPoint_((x, y))
                a = text(" · ".join(bits) or "none on screen right now", 11.5, (0.85, 0.85, 0.9), wrap_w=wrap - 150)
                h = text_h(a, wrap - 150)
                a.drawInRect_(NSMakeRect(x + 150, y, wrap - 150, h))
                y += max(17, h) + 4
            if r.get("in_zone"):
                text(f"Price is inside {r['in_zone']}", 11.5, (1, 0.8, 0.3), weight=0.5).drawAtPoint_((x, y))
                y += 17
            c = r["calibration"]
            dq = f"{r['n_candles']} candles · last {rs(r['last_close'])} · ±{rs(c['error_rs'])} per reading ({rs(c['per_px'])}/px)"
            text(dq, 10.5, (0.6, 0.6, 0.65)).drawAtPoint_((x, y))
            y += 15
            nc = r.get("nse_check") or {}
            if nc.get("status") in ("match", "differs", "symbol_doubt"):
                doubt = nc["status"] == "symbol_doubt"
                a = text("NSE EOD: " + nc["text"], 10.5, (1, 0.75, 0.35) if doubt else (0.6, 0.6, 0.65), wrap_w=wrap)
                h = text_h(a, wrap)
                a.drawInRect_(NSMakeRect(x, y, wrap, h))
                y += h + 1
            if app.accuracy_text and not app.accuracy_text.startswith("Not measured"):
                text(app.accuracy_text, 10.5, (0.6, 0.75, 0.95)).drawAtPoint_((x, y))
                y += 18
        elif r.get("status") != "ok":
            msg = r.get("message") or ""
            if msg and msg != "No chart on screen":           # the headline already says that
                a = text(msg, 12, (0.85, 0.85, 0.88), wrap_w=wrap)
                h = text_h(a, wrap)
                a.drawInRect_(NSMakeRect(x, y, wrap, h))
                y += h + 6
            ov = app.overview.data
            if ov and ov.get("ok"):
                # today's market overview, from the official NSE end-of-day files (no chart on screen)
                try:
                    dd = date.fromisoformat(ov["date"]).strftime("%a %d %b")
                except (ValueError, TypeError):
                    dd = ov["date"]
                text(f"Market overview · NSE close {dd}", 11, (0.6, 0.75, 0.95), weight=0.5).drawAtPoint_((x, y))
                y += 17
                from ..clock import clock
                from ..market import ist_now
                text(clock(ist_now().replace(tzinfo=None))["text"], 11, (0.7, 0.72, 0.78)).drawAtPoint_((x, y))
                y += 17
                if ov.get("board"):
                    y = self._board(x, y, wrap, ov["board"])
                for ln in ov["lines"]:
                    a = text(ln, 11.5, (0.88, 0.88, 0.92), wrap_w=wrap)
                    h = text_h(a, wrap)
                    a.drawInRect_(NSMakeRect(x, y, wrap, h))
                    y += h + 3
                y += 4
            wl = self._watch_lines()
            if wl:
                # charts the user looked at, against the latest official close (computed, chart/plain.py)
                text("Charts you looked at · latest NSE close", 11, (0.6, 0.75, 0.95), weight=0.5
                     ).drawAtPoint_((x, y))
                y += 17
                for ln in wl:
                    a = text(ln, 11.5, (0.88, 0.88, 0.92), wrap_w=wrap)
                    h = text_h(a, wrap)
                    a.drawInRect_(NSMakeRect(x, y, wrap, h))
                    y += h + 3
                y += 4
            hint = ("Open a candlestick or line chart (TradingView, broker terminal, browser). Market Notch finds it "
                    "automatically, or pin a window from the menu bar icon.")
            a = text(hint, 11, (0.6, 0.6, 0.65), wrap_w=wrap)
            h = text_h(a, wrap)
            a.drawInRect_(NSMakeRect(x, y, wrap, h))
            y += h + 10
        # what to draw: one switch per layer (applies to the chart overlay and to the notch snapshot)
        if r.get("status") == "ok" and not getattr(app, "details_open", False):
            y = self._buttons_row(x, y)
            app.wanted_height = y + 8
            return
        text("Show", 10.5, (0.6, 0.6, 0.65)).drawAtPoint_((x, y + 4))
        cx = x + 38
        for key, name in draw.LAYERS.items():
            on = key in app.settings["layers"]
            att = text(name, 10.5, (1, 1, 1) if on else (0.6, 0.6, 0.65), 1, 0.45)
            cw = att.size().width + 14
            if cx + cw > x + wrap:
                cx, y = x + 38, y + 24
            rr = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(cx, y, cw, 20), 10, 10)
            rgba((0.16, 0.42, 0.75) if on else (0.16, 0.16, 0.18), 1).setFill()
            rr.fill()
            att.drawAtPoint_((cx + 7, y + 3))
            self.buttons.append(((cx, y, cw, 20), "layer:" + key))
            cx += cw + 5
        y += 30
        y = self._buttons_row(x, y)
        app.wanted_height = y + 8

    def _buttons_row(self, x, y):
        app = self.app
        bx = x
        mode = app.settings.get("display", "chart")
        ov = mode == "chart" and app.settings.get("overlay_on")
        bx = self._btn(bx, y, "On chart ⌃⌥O", "overlay", on=bool(ov))
        bx = self._btn(bx, y, "In notch", "notch", on=mode == "notch")
        if mode == "notch" and app.snap.png:
            bx = self._btn(bx, y, "Saved ✓" if app.snap.saved_path else "Save", "save", on=None)
        bx = self._btn(bx, y, "Explaining…" if app.explaining else "Explain", "explain", on=None)
        bx = self._btn(bx, y, "Resume" if app.settings.get("paused") else "Pause", "pause", on=None)
        pin = app.settings.get("pinned")
        bx = self._btn(bx, y, "Pinned" if pin else "Auto-find", "pin", on=bool(pin))
        y += 30
        if app.explanation:
            text("AI-written explanation of the numbers above (Claude). It does not change them:", 9.5,
                 (0.55, 0.55, 0.6)).drawAtPoint_((x, y))
            y += 14
            a = text(app.explanation, 11.5, (0.9, 0.9, 0.95), wrap_w=wrap)
            h = text_h(a, wrap)
            a.drawInRect_(NSMakeRect(x, y, wrap, h))
            y += h + 6
        text("Rule-based reading of what is on screen. Not advice. Nothing is ever traded.", 9.5,
             (0.45, 0.45, 0.5)).drawAtPoint_((x, y))
        y += 16
        return y


def essentials(plain: list[str]) -> tuple[list[str], list[str]]:
    """Split the plain-words lines into the few a trader needs at a glance (trend, inside a level, nearest support
    and resistance, where the trend changes) and the rest (shown under More details). Level lines are cut to their
    first two parts here; the full line stays in the details."""
    key, rest = [], []
    for i, ln in enumerate(plain):
        if i == 0 or ln.startswith(("Price ", "The uptrend changes", "The downtrend changes")):
            key.append(ln)
        elif ln.startswith(("Support below", "Resistance above")):
            key.append(" · ".join(ln.split(" · ")[:2]).rstrip(".") + ".")
            rest.append(ln)
        else:
            rest.append(ln)
    return key, rest


# ====================================================================== app
class App(NSObject):
    def init(self):
        self = objc.super(App, self).init()
        if self is None:
            return None
        self.settings = system.load_settings()
        self.engine = Engine(system.DATA_DIR, pinned=self.settings.get("pinned"), on_event=self.on_event)
        self.reading = self.engine.reading
        self.busy = False
        self.explaining = False
        self.explanation = ""
        self.accuracy_text = ""
        self.wanted_height = 300
        self.hovering = False
        self.collapse_at = 0.0
        self.last_tick = 0.0
        self.top_inset = 0
        self.watch_fp = None
        self.keep_open = False
        self.snap = Snapshot()
        from ..chart import nse as _nse
        self.store = _nse.store()           # shared with the chart reader, so a sync is seen at once
        self.last_sync_try = 0.0
        self.overview = Overview(system.DATA_DIR / "overview")
        self.strength = Strength()
        self.alerts = Alerts(system.DATA_DIR / "alerts.json")
        self.steady = Steady()            # which reading the overlay draws (see steady.py)
        self.watch_small = None
        self.big_move = False
        self.snap_img = None
        self.snap_shown = 0.0
        self.large = None
        return self

    # ---------------------------------------------------------------- setup
    def applicationDidFinishLaunching_(self, n):
        NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        scr = NSScreen.screens()[0]
        f = scr.frame()
        inset = scr.safeAreaInsets().top if hasattr(scr, "safeAreaInsets") else 0
        self.has_notch = inset > 0
        menu_h = f.origin.y + f.size.height - (scr.visibleFrame().origin.y + scr.visibleFrame().size.height)
        self.bar_h = inset if self.has_notch else (menu_h if 18 <= menu_h <= 44 else 24)
        self.screen_frame = f
        self.top_inset = self.bar_h if self.has_notch else 0
        self.collapsed_w = 340 if not self.has_notch else max(340, self._notch_width(scr) + 260)
        self.expanded_w = 520
        self.panel = NotchPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            self._pill_rect(False), NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, False)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setFloatingPanel_(True)        # (this resets the level, so set the level after it)
        self.panel.setLevel_(PILL_LEVEL)
        self.panel.setHasShadow_(True)
        self.panel.setHidesOnDeactivate_(False)
        self.panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary
                                          | NSWindowCollectionBehaviorIgnoresCycle
                                          | NSWindowCollectionBehaviorFullScreenAuxiliary)
        self.view = PillView.alloc().initWithFrame_(self.panel.contentView().bounds())
        self.view.app = self
        self.view.setAutoresizingMask_(18)
        self.panel.setContentView_(self.view)
        self.panel.orderFrontRegardless()

        self.overlay, self.ov_view = make_overlay()
        saved = self.settings.get("layers")
        valid = [k for k in (saved or []) if k in draw.LAYERS]
        if valid and "pat" not in valid and not self.settings.get("pat_added"):
            valid.append("pat")                       # the Patterns switch is new: turn it on once
        self.settings["pat_added"] = True
        if valid and "range" not in valid and not self.settings.get("range_added"):
            valid.append("range")                     # the Likely range switch is new: turn it on once
        self.settings["range_added"] = True
        if saved is None or (not valid and saved):        # first run, or switches from an older version
            valid = list(draw.DEFAULT_LAYERS)
        self.settings["layers"] = valid
        self.ov_view.layers = list(self.settings["layers"])
        self._status_item()
        ok = system.register_hotkeys({1: (system.KEY_O, system.CONTROL | system.OPTION, self.toggle_overlay_main),
                                      2: (system.KEY_E, system.CONTROL | system.OPTION,
                                          lambda: AppHelper.callAfter(self.button, "explain"))})
        log(f"Market Notch started · hotkeys {'⌃⌥O overlay, ⌃⌥E explain' if ok else 'unavailable'} · "
            f"screen recording {'allowed' if capture.has_permission() else 'NOT allowed'}")
        if not capture.has_permission():
            capture.request_permission()
        if self.settings.get("overlay_consent") is None:
            AppHelper.callLater(1.0, self.ask_consent)
        # switching desktops (Spaces) or into a full-screen app: look again at once
        from AppKit import NSWorkspace
        nc = NSWorkspace.sharedWorkspace().notificationCenter()
        nc.addObserver_selector_name_object_(self, "spaceChanged:", "NSWorkspaceActiveSpaceDidChangeNotification", None)
        nc.addObserver_selector_name_object_(self, "spaceChanged:", "NSWorkspaceDidActivateApplicationNotification", None)
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.5, self, "loop:", None, True)
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.1, self, "follow:", None, True)
        self.kick(force=True)
        self._start_sync()
        if self.keep_open or os.getenv("MARKETNOTCH_OPEN_ONCE"):
            AppHelper.callLater(0.3, self.hover, True)

    @objc.python_method
    def _notch_width(self, scr):
        try:
            l, r = scr.auxiliaryTopLeftArea(), scr.auxiliaryTopRightArea()
            return scr.frame().size.width - l.size.width - r.size.width
        except Exception:
            return 200

    @objc.python_method
    def _pill_rect(self, expanded):
        f = NSScreen.screens()[0].frame()
        notch = self.settings.get("display") == "notch" and self.snap_img is not None
        w = (680 if notch else self.expanded_w) if expanded else self.collapsed_w
        h = max(self.wanted_height, 120) if expanded else self.bar_h
        return NSMakeRect(f.origin.x + f.size.width / 2 - w / 2, f.origin.y + f.size.height - h, w, h)

    @objc.python_method
    def _status_item(self):
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)
        self.item.button().setTitle_("◐")
        self.menu = NSMenu.alloc().init()
        self.menu.setDelegate_(self)
        self.item.setMenu_(self.menu)

    def menuNeedsUpdate_(self, menu):
        menu.removeAllItems()

        def add(title, sel, rep=None, state=None, key=""):
            it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, key)
            it.setTarget_(self)
            if rep is not None:
                it.setRepresentedObject_(rep)
            if state is not None:
                it.setState_(1 if state else 0)
            menu.addItem_(it)
            return it

        r = self.reading or {}
        add(self.view._status()[1] if r else "Market Notch", None)
        menu.addItem_(NSMenuItem.separatorItem())
        add("Auto-find chart window", "pickAuto:", state=not self.settings.get("pinned"))
        sub = NSMenu.alloc().init()
        for w in capture.list_windows():
            it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(w.label, "pickWindow:", "")
            it.setTarget_(self)
            it.setRepresentedObject_({"owner": w.owner, "title": w.title, "wid": w.wid})
            pin = self.settings.get("pinned") or {}
            it.setState_(1 if pin.get("wid") == w.wid else 0)
            sub.addItem_(it)
        pick = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Pin a chart window", None, "")
        pick.setSubmenu_(sub)
        menu.addItem_(pick)
        menu.addItem_(NSMenuItem.separatorItem())
        mode = self.settings.get("display", "chart")
        add("Show analysis on the chart (⌃⌥O)", "toggleOverlay:",
            state=mode == "chart" and bool(self.settings.get("overlay_on")))
        add("Show analysis in the notch (screenshot)", "pickNotch:", state=mode == "notch")
        if mode == "notch":
            add("Save current snapshot", "saveSnap:")
        sub2 = NSMenu.alloc().init()
        for key, name in draw.LAYERS.items():
            it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(name, "toggleLayer:", "")
            it.setTarget_(self)
            it.setRepresentedObject_(key)
            it.setState_(1 if key in self.settings["layers"] else 0)
            sub2.addItem_(it)
        show = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("What to draw", None, "")
        show.setSubmenu_(sub2)
        menu.addItem_(show)
        add("Notifications", "toggleNotify:", state=bool(self.settings.get("notify")))
        add("Pause", "togglePause:", state=bool(self.settings.get("paused")))
        add("Explain with Claude (⌃⌥E)", "explain:")
        add("Read now", "readNow:")
        menu.addItem_(NSMenuItem.separatorItem())
        add(self.accuracy_text or "Accuracy: not measured yet", None)
        add("Quit Market Notch", "quit:", key="q")

    # ---------------------------------------------------------------- menu actions
    def pickAuto_(self, s):
        self.settings["pinned"] = None
        self._apply_pin()

    def pickWindow_(self, s):
        self.settings["pinned"] = dict(s.representedObject())
        self._apply_pin()

    @objc.python_method
    def _apply_pin(self):
        system.save_settings(self.settings)
        self.engine.pinned = self.settings["pinned"]
        self.engine.target = None
        self.kick(force=True)

    def toggleOverlay_(self, s):
        self.toggle_overlay_main()

    def pickNotch_(self, s):
        self.set_display("chart" if self.settings.get("display") == "notch" else "notch")

    def saveSnap_(self, s):
        self.button("save")

    def toggleLayer_(self, s):
        self.toggle_layer(str(s.representedObject()))

    @objc.python_method
    def toggle_layer(self, key):
        lay = self.settings["layers"]
        if key in lay:
            lay.remove(key)
        else:
            lay.append(key)
        system.save_settings(self.settings)
        self.ov_view.layers = list(lay)
        self.ov_view.setNeedsDisplay_(True)
        log(f"layers: {', '.join(lay) or 'none'}")
        if self.settings.get("display") == "notch":      # redraw the snapshot from the frame already in memory
            frame, r, layers = getattr(self.engine, "frame", None), self.reading, list(lay)

            def work():
                self.snap.update(frame, r, layers)
                AppHelper.callAfter(self._snap_ready)
            threading.Thread(target=work, daemon=True).start()
        self.refresh()

    @objc.python_method
    def _snap_ready(self):
        if self.snap.png and self.snap.taken != self.snap_shown:
            self.snap_shown = self.snap.taken
            png = self.snap.png
            self.snap_img = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
            if self.large is not None and self.large.isVisible():
                self.large.contentView().setImage_(self.snap_img)
        self.refresh()

    def toggleNotify_(self, s):
        self.settings["notify"] = not self.settings.get("notify")
        system.save_settings(self.settings)

    def togglePause_(self, s):
        self.button("pause")

    def explain_(self, s):
        self.button("explain")

    def readNow_(self, s):
        self.kick(force=True)

    def quit_(self, s):
        NSApp.terminate_(None)

    # ---------------------------------------------------------------- consent and toggles
    @objc.python_method
    def ask_consent(self):
        NSApp.activateIgnoringOtherApps_(True)
        a = NSAlert.alloc().init()
        a.setMessageText_("Draw on your chart?")
        a.setInformativeText_("Market Notch can draw support and resistance, order blocks, fair value gaps, BOS and "
                              "CHoCH on a see-through layer exactly over the chart it finds. The layer is click-through: "
                              "it never clicks, types or places orders. Screen frames stay on this Mac and are not saved."
                              "\n\nYou can turn it off any time with ⌃⌥O or from the menu bar.")
        a.addButtonWithTitle_("Allow drawing")
        a.addButtonWithTitle_("Not now")
        ok = a.runModal() == NSAlertFirstButtonReturn
        self.settings["overlay_consent"] = bool(ok)
        self.settings["overlay_on"] = bool(ok)
        system.save_settings(self.settings)
        self.refresh()
        return ok

    @objc.python_method
    def toggle_overlay_main(self):
        AppHelper.callAfter(self._toggle_overlay)

    @objc.python_method
    def _toggle_overlay(self):
        log(f"overlay toggle (was {'on' if self.settings.get('overlay_on') else 'off'})")
        if self.settings.get("display") == "notch":           # from notch mode: switch to drawing on the chart
            self.settings["display"] = "chart"
            if self.settings.get("overlay_on"):
                system.save_settings(self.settings)
                self.refresh()
                return
        if not self.settings.get("overlay_on") and not self.settings.get("overlay_consent"):
            if not self.ask_consent():
                return
        else:
            self.settings["overlay_on"] = not self.settings.get("overlay_on")
            system.save_settings(self.settings)
        self.refresh()

    @objc.python_method
    def button(self, action):
        if action == "overlay":
            self.toggle_overlay_main()
        elif action == "pause":
            self.settings["paused"] = not self.settings.get("paused")
            system.save_settings(self.settings)
            if not self.settings["paused"]:
                self.kick(force=True)
            self.refresh()
        elif action == "pin":
            if self.settings.get("pinned"):
                self.settings["pinned"] = None
            elif (self.reading or {}).get("window"):
                w = self.reading["window"]
                self.settings["pinned"] = {"owner": w["owner"], "title": w["title"], "wid": w["wid"]}
            self._apply_pin()
        elif action == "explain":
            self.start_explain()
        elif action.startswith("layer:"):
            self.toggle_layer(action.split(":", 1)[1])
        elif action == "notch":
            self.set_display("notch")
        elif action == "save":
            p = self.snap.save()
            log(f"snapshot saved: {p}" if p else "nothing to save")
            self.refresh()
        elif action == "view":
            self.show_large()
        elif action == "details":
            self.details_open = not getattr(self, "details_open", False)
            self.refresh()
        elif action == "glossary":
            self.glossary_open = not getattr(self, "glossary_open", False)
            self.refresh()
        elif action.startswith("alert:"):
            self.add_alert(action.split(":", 1)[1])
        elif action.startswith("unalert:"):
            self.alerts.remove(int(action.split(":", 1)[1]))
            self.refresh()

    @objc.python_method
    def add_alert(self, side):
        """One tap: an alert at the near edge of the nearest support ("sup") or resistance ("res")."""
        from ..chart.plain import levels_near
        r = self.reading or {}
        sym = (r.get("meta") or {}).get("symbol")
        if r.get("status") != "ok" or not sym:
            return
        _, bel, abv = levels_near(r)
        z = bel if side == "sup" else abv
        if not z:
            return
        price = z["top"] if side == "sup" else z["bottom"]
        set_unit(r.get("unit", "₹"))
        a = self.alerts.add(sym, price, r["last_close"], label=f"{'Support' if side == 'sup' else 'Resistance'} "
                                                                f"{rs(z['bottom'])}–{rs(z['top'])}")
        log(f"alert set: {sym} {a['dir']} to {price:.4f}" if a else "alert not set (same as an existing one)")
        self.refresh()

    @objc.python_method
    def set_display(self, mode):
        self.settings["display"] = mode
        system.save_settings(self.settings)
        log(f"display: {mode}")
        if mode == "notch":
            self.kick(force=True)             # take the first snapshot now
        else:
            self.snap.clear()
            self.snap_img = None
        self.refresh()

    @objc.python_method
    def show_large(self):
        if self.snap_img is None:
            return
        scr = NSScreen.mainScreen().visibleFrame()
        iw, ih = self.snap.size
        k = min(scr.size.width * 0.9 / iw, scr.size.height * 0.9 / ih, 1.0 if iw > 1200 else 2.0)
        w, h = iw * k, ih * k
        rect = NSMakeRect(scr.origin.x + (scr.size.width - w) / 2, scr.origin.y + (scr.size.height - h) / 2, w, h)
        if self.large is None:
            self.large = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                rect, NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
            self.large.setFloatingPanel_(True)
            self.large.setLevel_(PILL_LEVEL - 1)
            self.large.setHasShadow_(True)
            self.large.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                              | NSWindowCollectionBehaviorFullScreenAuxiliary)
            v = LargeImageView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
            v.setImageScaling_(NSImageScaleProportionallyUpOrDown)
            self.large.setContentView_(v)
        self.large.setFrame_display_(rect, True)
        self.large.contentView().setImage_(self.snap_img)
        self.large.orderFrontRegardless()

    @objc.python_method
    def start_explain(self):
        r = self.reading
        if self.explaining or not r or r.get("status") != "ok":
            if not r or r.get("status") != "ok":
                self.explanation = "Nothing to explain yet: no chart reading."
                self.refresh()
            return
        self.explaining = True
        self.explanation = ""
        self.refresh()

        def work():
            try:
                txt = explain(r)
            except Exception as e:      # shown as plain text, never executed
                txt = f"Explain failed: {e}"
            AppHelper.callAfter(self._explained, txt)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def _explained(self, txt):
        self.explaining = False
        self.explanation = txt[:900]
        self.hover(True)
        self.refresh()

    # ---------------------------------------------------------------- hover
    @objc.python_method
    def hover(self, inside):
        self.hovering = inside
        if inside:
            self.collapse_at = 0
            if not self.view.expanded:
                self.view.expanded = True
                self._resize(True)
        elif not self.keep_open and not os.getenv("MARKETNOTCH_KEEP_OPEN"):    # (test hook)
            self.collapse_at = time.time() + 0.5

    @objc.python_method
    def _tell_crossings(self, close_of):
        """Once per chart and session: a looked-at chart closed past the support / resistance seen then."""
        import json
        from ..chart.plain import crossings
        if not hasattr(self, "seen"):
            try:
                self.seen = json.loads((system.DATA_DIR / "seen.json").read_text())
            except (OSError, ValueError):
                self.seen = {}
        told = crossings(self.seen, close_of)
        done = set()
        for c in told:
            self.seen[c["key"]]["told"] = c["day"]
            if c["symbol"] in done:                  # one notification per symbol (it may be seen on 2 timeframes)
                continue
            done.add(c["symbol"])
            self._event("crossed", {"meta": {"symbol": c["symbol"]}, "text": c["text"]})
        if told:
            try:
                (system.DATA_DIR / "seen.json").write_text(json.dumps(self.seen))
            except OSError:
                pass

    @objc.python_method
    def _remember(self, opening):
        """'Since you last looked': on opening, compare with what the chart showed when the notch last closed on
        it; on closing, remember the chart now. Kept in seen.json (symbol, timeframe, prices; no images)."""
        import json
        from ..chart.plain import chart_key, since_text, snapshot_for_later
        r = self.reading or {}
        if not hasattr(self, "seen"):
            try:
                self.seen = json.loads((system.DATA_DIR / "seen.json").read_text())
            except (OSError, ValueError):
                self.seen = {}
        if r.get("status") != "ok":
            self.since_line = None
            return
        key = chart_key(r)
        if opening:
            set_unit(r.get("unit", "₹"))
            self.since_line = since_text(self.seen.get(key), r, time.time())
        else:
            self.seen[key] = snapshot_for_later(r, time.time())
            if len(self.seen) > 60:                      # keep the 60 most recent charts
                self.seen = dict(sorted(self.seen.items(), key=lambda kv: -(kv[1].get("t") or 0))[:60])
            try:
                system.DATA_DIR.mkdir(parents=True, exist_ok=True)
                (system.DATA_DIR / "seen.json").write_text(json.dumps(self.seen))
            except OSError:
                pass

    @objc.python_method
    def _start_sync(self):
        self.last_sync_try = time.time()
        threading.Thread(target=self._sync_nse, daemon=True).start()

    @objc.python_method
    def _sync_nse(self):
        """Fetch any newer official NSE end-of-day files (public archive; nothing about the user is sent)."""
        try:
            st = self.store.sync()
            log(f"NSE data: {st.get('text') or st.get('state')}")
        except Exception as e:
            log(f"NSE sync failed: {e!r}")

    @objc.python_method
    def _check_mouse(self):
        """Close the expanded notch as soon as the mouse is no longer over it (macOS can miss 'mouse exited' while
        the panel animates). The large snapshot view counts as part of the notch while it is open."""
        if not self.view.expanded or self.keep_open or os.getenv("MARKETNOTCH_KEEP_OPEN"):   # (test hook)
            return
        from AppKit import NSEvent, NSPointInRect
        pt = NSEvent.mouseLocation()
        inside = NSPointInRect(pt, self.panel.frame())
        if self.large is not None and self.large.isVisible():
            inside = inside or NSPointInRect(pt, self.large.frame())
        if inside:
            self.collapse_at = 0
        elif not self.collapse_at:
            self.collapse_at = time.time() + 0.35
        elif time.time() >= self.collapse_at:
            self.collapse_at = 0
            self.hovering = False
            self._resize(False)

    @objc.python_method
    def _resize(self, expanded):
        self.view.expanded = expanded
        self._remember(expanded)
        if expanded:                       # measure: draw once offscreen to get wanted_height
            self.panel.setFrame_display_(self._pill_rect(True), False)
            self.view.display()
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0.16)
        self.panel.animator().setFrame_display_(self._pill_rect(expanded), True)
        NSAnimationContext.endGrouping()
        self.view.setNeedsDisplay_(True)

    @objc.python_method
    def refresh(self):
        if self.view.expanded:
            want = self._pill_rect(True)
            if abs(want.size.height - self.panel.frame().size.height) > 2:
                self.panel.setFrame_display_(want, True)
        self.view.setNeedsDisplay_(True)
        d = self.steady.drawn
        if d and d.get("status") == "ok":
            mine = self.alerts.of((d.get("meta") or {}).get("symbol"))
            d = {**d, "alerts": mine} if mine else d
        self.ov_view.reading = d
        self.ov_view.setNeedsDisplay_(True)
        self.item.button().setTitle_({"bullish": "▲", "bearish": "▼", "neutral": "◆"}.get(
            ((self.reading or {}).get("bias") or {}).get("bias"), "◐"))

    # ---------------------------------------------------------------- timers
    def loop_(self, t):
        if self.collapse_at and time.time() >= self.collapse_at and self.view.expanded:
            self.collapse_at = 0
            self._resize(False)
        if self.view.flash_until and time.time() > self.view.flash_until:
            self.view.flash_until = 0
            self.view.setNeedsDisplay_(True)
        if time.time() - self.last_sync_try > 1800:            # newer official NSE files (after 18:30 IST)
            self._start_sync()
        if self.settings.get("paused"):
            return
        searching = (self.reading or {}).get("status") != "ok"
        every = 2.0 if searching else float(self.settings.get("interval_s", 5))   # find a chart quickly
        due = time.time() - self.last_tick >= every
        if due or self._chart_moved():
            self.kick()
        elif not self.busy and not searching and self.engine.front_changed():
            log("another window came to the front: checking whether it is a chart")
            self.kick(force=True)

    def spaceChanged_(self, n):
        if "Space" in str(n.name()):
            self.changing = True             # drawings belong to the old desktop until the new reading
            self.big_move = True             # (switching apps on the same desktop does not move the chart)
        self.engine.front = ()
        log(f"{'desktop' if 'Space' in str(n.name()) else 'app'} switched: reading the screen again")
        if self.busy:
            self.pending_force = True
        else:
            self.kick(force=True)

    @objc.python_method
    def _chart_moved(self) -> bool:
        """Between ticks, re-check the chart (cheap capture + hash) so scrolling or zooming redraws within 1 s."""
        r = self.reading or {}
        if r.get("status") != "ok" or self.busy or time.time() - self.last_tick < 1.0:
            return False
        try:
            cg = capture.capture(r["window"]["wid"])
            if cg is None:
                return True
            cur = small_frame(capture.to_array(cg), r["plot"])
        except Exception:
            return False
        if self.watch_small is None:
            self.watch_small = cur
            return False
        share = changed_share(self.watch_small, cur)
        self.watch_small = cur
        if share > BIG_CHANGE:
            # scrolled or zoomed: read again at once; the drawing stays on the chart until the new one is ready
            self.big_move = True
            return True
        return False                      # a ticking price, the crosshair, a tooltip: keep the drawing as it is

    @objc.python_method
    def kick(self, force=False):
        if self.busy:
            return
        self.busy = True
        self.last_tick = time.time()

        def work():
            try:
                demo = os.getenv("MARKETNOTCH_DEMO_IMAGE")      # test hook: read a saved image, not the screen
                r = self._demo_reading(demo) if demo else self.engine.tick(force=force)
                if (self.settings.get("display") == "notch" and r.get("status") == "ok"
                        and (not r.get("skipped") or self.snap.png is None)):
                    self.snap.update(getattr(self.engine, "frame", None), r, list(self.settings["layers"]))
                acc = self.engine.tracker.summary()["text"]
            except Exception as e:
                r = {"status": "error", "meta": {}, "message": f"Reading failed: {e}"}
                acc = self.accuracy_text
            AppHelper.callAfter(self._ticked, r, acc)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def _demo_reading(self, path):
        import numpy as np
        from PIL import Image
        from ..chart import nse
        from ..chart.pipeline import analyze
        from . import ocr
        arr = np.asarray(Image.open(path).convert("RGB"))
        r = analyze(arr, ocr.recognize_array(arr), known_symbols=nse.symbols())
        r["window"] = {"wid": 0, "w": arr.shape[1], "h": arr.shape[0], "label": "demo image"}
        return r

    @objc.python_method
    def _ticked(self, r, acc):
        if r.get("status") != (self.reading or {}).get("status") or (r.get("bias") or {}).get("bias") != \
                ((self.reading or {}).get("bias") or {}).get("bias"):
            log(f"reading {r.get('status')}: {r.get('message', '')[:120]}")
        self.busy = False
        self.reading = r
        self.accuracy_text = acc
        if time.time() - getattr(self, "_eod_checked", 0) > 600:      # alerts against the official NSE close
            self._eod_checked = time.time()
            from ..chart import nse
            for al, day, close in self.alerts.check_eod(nse.eod_close):
                self._event("alert_eod", {"meta": {"symbol": al["symbol"]}, "alert": al, "day": day, "close": close})
            self._tell_crossings(nse.eod_close)
        if r.get("status") == "ok" and not r.get("skipped"):          # only fresh readings count for alerts
            for al in self.alerts.check((r.get("meta") or {}).get("symbol"), r.get("last_close")):
                self._event("alert_hit", {**r, "alert": al})
        if r.get("status") == "ok" and (r.get("meta") or {}).get("nse_listed"):
            self.strength.load_async(done=lambda: AppHelper.callAfter(self.refresh))   # once, in the background
            self.overview.refresh_async(done=lambda: AppHelper.callAfter(self.refresh))   # at most every 30 min
        if r.get("status") != "ok":                   # no chart: keep today's market overview fresh for the notch
            self.overview.refresh_async(done=lambda: AppHelper.callAfter(self.refresh))
        self.watch_fp = None
        self.watch_small = None
        self.steady.offer(r, moved=self.big_move or getattr(self, "changing", False))
        self.big_move = False
        self.changing = False
        self._snap_ready()                        # (a failed reading keeps the last good picture, shown with its age)
        if getattr(self, "pending_force", False):
            self.pending_force = False
            self.kick(force=True)

    def follow_(self, t):
        """Keep the overlay exactly on the chart window; hide it when it should not be visible."""
        try:
            self._check_mouse()
        except Exception as e:                  # never let a UI helper fail silently again
            if str(e) != getattr(self, "_last_err", None):
                self._last_err = str(e)
                log(f"mouse check failed: {e!r}")
        r = self.steady.drawn or self.reading or {}
        why = ""
        show = bool(self.settings.get("overlay_on")) and r.get("status") == "ok" and not self.settings.get("paused") \
            and self.settings.get("display", "chart") == "chart"
        if not show:
            why = "in-notch mode" if self.settings.get("display") == "notch" else \
                "off" if not self.settings.get("overlay_on") else "no reading" if r.get("status") != "ok" else "paused"
        win = None
        if show:
            win = capture.window(r["window"]["wid"])
            show = bool(win and win.on_screen)
            why = "" if show else "chart window not on screen"
        if show and (abs(win.w - r["window"]["w"]) > 1 or abs(win.h - r["window"]["h"]) > 1) and not self.busy:
            # resized: the drawing stays on the chart (following the window) while it is read again at once
            self.kick(force=True)
        if show and self._covered(win):
            show, why = False, "another window covers the chart"
        state = "shown" if show else f"hidden ({why})"
        if state != getattr(self, "ov_state", None):
            self.ov_state = state
            log(f"overlay {state}")
        if not show:
            if self.overlay.isVisible():
                self.overlay.orderOut_(None)
            return
        H = capture.main_screen_height()
        frame = NSMakeRect(win.x, H - win.y - win.h, win.w, win.h)
        if self.overlay.frame() != frame:
            self.overlay.setFrame_display_(frame, False)
        self.ov_view.scale = r.get("scale", 2.0)
        if not self.overlay.isVisible():
            self.overlay.orderFrontRegardless()

    @objc.python_method
    def _covered(self, win) -> bool:
        """True if another normal window in front overlaps the chart window noticeably."""
        for w in capture.list_windows(min_w=40, min_h=40):
            if w.wid == win.wid:
                return False
            if w.pid == win.pid and not w.title.strip():
                continue    # the same app's own toolbars, tab strip and bubbles (full-screen browsers draw these
                            # as separate windows over the page): not another window covering the chart
            ix = max(0, min(w.x + w.w, win.x + win.w) - max(w.x, win.x))
            iy = max(0, min(w.y + w.h, win.y + win.h) - max(w.y, win.y))
            if ix * iy > 0.02 * win.w * win.h:
                return True
        return False

    # ---------------------------------------------------------------- events -> notifications
    @objc.python_method
    def on_event(self, kind, r):
        AppHelper.callAfter(self._event, kind, r)

    @objc.python_method
    def _event(self, kind, r):
        set_unit(r.get("unit", "₹"))
        m = r.get("meta") or {}
        head = " ".join(x for x in (m.get("symbol"), m.get("timeframe")) if x) or "Chart"
        title, body = None, None
        if kind == "chart_found":
            title = f"Chart found: {head}"
            body = (f"{r['structure']['call'].capitalize()} structure: {r['structure']['why']}"
                    if r.get("status") == "ok" else r.get("message", ""))
        elif kind == "chart_changed":
            title = f"Now reading {head}"
            body = f"Switched from {r.get('changed_from')}. {r['structure']['call'].capitalize()} structure"
        elif kind == "chart_lost":
            title, body = "Chart not running", "No candlestick chart on screen. Market Notch keeps looking."
        elif kind == "bias_flip":
            title = f"{head}: structure {r['from']} → {r['structure']['call']}"
            body = r["structure"]["why"].capitalize()
        elif kind == "near_level":
            n = r["near"]
            title, body = f"{head}: price is near a {n['grade'].lower()} {n['side']}", n["text"]
        elif kind == "alert_hit":
            al = r["alert"]
            title = f"{head}: price reached your alert {rs(al['price'])}"
            body = (f"{al.get('label') or 'Alert'} · last {rs(r.get('last_close'))} (read from the chart). "
                    f"The alert is now removed.")
        elif kind == "crossed":
            title, body = f"{head}: closed past a level you saw", r["text"]
        elif kind == "alert_eod":
            al = r["alert"]
            title = f"{head}: NSE closed past your alert {rs(al['price'])}"
            body = (f"{al.get('label') or 'Alert'} · official close {rs(r['close'])} on {r['day']}. "
                    f"The alert is now removed.")
        elif kind == "zone_enter":
            title, body = f"{head}: price entered a zone", f"{r['in_zone']} · last {rs(r.get('last_close'))}"
        log(f"event {kind}: {title} | {body}")
        if title:
            self.view.flash_until = time.time() + 4
            self.view.setNeedsDisplay_(True)
            # macOS notifications only for what matters to a trade idea; found / lost / switched show in the notch
            if self.settings.get("notify") and kind in NOTIFY_KINDS and (kind in ("alert_hit", "alert_eod") or
                                                                          self._notify_ok(kind, head, body)):
                system.notify(title, body or "")

    @objc.python_method
    def _notify_ok(self, kind, head, body) -> bool:
        """At most one notification per kind and chart every NOTIFY_COOLDOWN_S seconds (no repeats)."""
        key = (kind, head)
        now = time.time()
        sent = getattr(self, "_sent", {})
        if now - sent.get(key, 0) < NOTIFY_COOLDOWN_S:
            log(f"notification held back (sent {int(now - sent[key])}s ago): {kind} {head}")
            return False
        sent[key] = now
        self._sent = sent
        return True


def run(keep_open: bool = False):
    app = NSApplication.sharedApplication()
    delegate = App.alloc().init()
    delegate.keep_open = keep_open
    app.setDelegate_(delegate)
    AppHelper.runEventLoop()

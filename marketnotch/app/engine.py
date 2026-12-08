"""The 5-second loop without UI: find the chart window, capture, OCR, analyse, raise events.

Frames are processed in memory and dropped. Nothing is uploaded or saved unless `save_dir` is set for debugging.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ..chart import nse
from ..chart.extract import Colours, chart_likeness, find_candles
from ..chart.pipeline import analyze
from ..chart.tracker import Tracker
from . import capture, ocr

QUICK_MIN = 0.5           # colour-only likeness needed before paying for OCR
SCAN_S = 2.0              # while no chart is locked, look again this often (rejected windows are cached)


def same_zone(a: Optional[dict], b: Optional[dict]) -> bool:
    """The same zone across readings: same kind and direction, price ranges overlapping by more than half.
    (Edges move by a few rupees when the chart is resized or rescaled.)"""
    if not a or not b or a["kind"] != b["kind"] or a["direction"] != b["direction"]:
        return False
    ov = min(a["top"], b["top"]) - max(a["bottom"], b["bottom"])
    return ov > 0.5 * min(a["top"] - a["bottom"], b["top"] - b["bottom"])


@dataclass
class Target:
    win: capture.WindowInfo
    since: float = field(default_factory=time.time)


class Engine:
    def __init__(self, data_dir: Path, *, pinned: Optional[dict] = None, colours: Colours = Colours(),
                 on_event: Optional[Callable[[str, dict], None]] = None, save_dir: Optional[Path] = None):
        self.pinned = pinned            # {"owner": ..., "title": ...} or None for auto-detect
        self.colours = colours
        self.on_event = on_event or (lambda kind, data: None)
        self.save_dir = save_dir
        self.target: Optional[Target] = None
        self.reading: dict = {"status": "starting", "message": "Looking for a chart…", "meta": {}}
        self.last_fp: Optional[str] = None
        self.last_scan = 0.0
        self.pending_bias: Optional[tuple[str, int]] = None
        self.shown_bias: Optional[str] = None
        self.last_zone: Optional[str] = None
        self.lock = threading.Lock()
        self.tracker = Tracker(Path(data_dir) / "readings.db")
        self.known = nse.symbols()
        self.ever_found = False
        self.scale = 2.0
        self.misses = 0
        self.rejected: dict[int, str] = {}      # window id -> fingerprint of content judged "not a chart"
        self.window_set: tuple = ()
        self.front: tuple = ()                  # windows in front of the locked chart at the last check

    # ------------------------------------------------------------------ window choice
    def _pinned_window(self) -> Optional[capture.WindowInfo]:
        p = self.pinned or {}
        if p.get("wid"):
            w = capture.window(int(p["wid"]))
            if w and w.on_screen:
                return w
        for w in capture.list_windows():
            if w.owner == p.get("owner") and (not p.get("title") or p["title"][:20] in w.title):
                return w
        return None

    def _analyze(self, w: capture.WindowInfo, cg, a: np.ndarray) -> dict:
        items = ocr.recognize_array(a, cg)
        if len(self.known) < 100 and time.time() - getattr(self, "known_at", 0) > 60:
            self.known, self.known_at = nse.symbols(), time.time()     # a first NSE sync may have finished
        r = analyze(a, items, title=w.title, known_symbols=self.known, colours=self.colours)
        r["window"] = {"wid": w.wid, "owner": w.owner, "title": w.title[:80], "x": w.x, "y": w.y, "w": w.w, "h": w.h}
        self.scale = a.shape[1] / max(w.w, 1)
        r["scale"] = self.scale
        self.candidate = a
        return r

    def scan(self, stop_at: Optional[int] = None) -> Optional[tuple[capture.WindowInfo, dict]]:
        """Front-to-back over visible windows; the first one that reads as a chart wins.
        With `stop_at`, only the windows in front of that window are looked at."""
        self.last_scan = time.time()
        seen = {}
        wins = capture.list_windows()[:8]
        if stop_at is not None:
            ids = [w.wid for w in wins]
            wins = wins[:ids.index(stop_at)] if stop_at in ids else wins
        for w in wins:
            cg = capture.capture(w.wid)
            if cg is None:
                continue
            a = capture.to_array(cg)
            fp = capture.fingerprint(a)
            seen[w.wid] = fp
            if self.rejected.get(w.wid) == fp:      # same content already judged "not a chart"
                continue
            small = a[::2, ::2] if a.shape[1] > 1600 else a
            if chart_likeness(find_candles(small, colours=self.colours), None) < QUICK_MIN:
                self.rejected[w.wid] = fp
                continue
            r = self._analyze(w, cg, a)
            if r["status"] != "ok":
                self.rejected[w.wid] = fp
            # auto-find accepts a window only when its price axis was read too: a real chart always shows one,
            # while colourful pictures (wallpapers, photos) can look like candles
            if r["status"] == "ok":
                self.last_fp = fp
                return w, r
        if stop_at is None:
            self.rejected = {k: v for k, v in self.rejected.items() if k in seen}
        return None

    def windows_in_front(self) -> tuple:
        """Ids of normal windows in front of the locked chart window (auto mode)."""
        if self.pinned or not self.target:
            return ()
        ids = [w.wid for w in capture.list_windows()]
        t = self.target.win.wid
        return tuple(ids[:ids.index(t)]) if t in ids else tuple(ids)

    def front_changed(self) -> bool:
        """True when the user brought another window in front of the chart (it may be another chart)."""
        f = self.windows_in_front()
        changed = bool(f) and f != self.front
        self.front = f
        return changed

    # ------------------------------------------------------------------ tick
    def tick(self, force: bool = False) -> dict:
        with self.lock:
            return self._tick(force)

    def _tick(self, force: bool) -> dict:
        if not capture.has_permission():
            return self._set({"status": "no_permission", "meta": {},
                              "message": "Allow Screen Recording for this app in System Settings › Privacy & Security"})
        w = None
        if self.pinned:
            w = self._pinned_window()
            if w is None:
                return self._lost("Pinned chart window is not on screen")
        elif self.target:
            # another chart brought to the front wins: the user switched charts
            f = self.windows_in_front()
            if f and (force or f != self.front):
                self.front = f
                hit = self.scan(stop_at=self.target.win.wid)
                if hit:
                    self.target = Target(hit[0])
                    self.misses = 0
                    return self._found(hit[1])
            w = capture.window(self.target.win.wid)
            if w is None or not w.on_screen:
                w = None
        if w is not None:
            cg = capture.capture(w.wid)
            if cg is None:
                return self._lost("Chart window could not be captured")
            a = capture.to_array(cg)
            fp = capture.fingerprint(a)
            if fp != self.last_fp:
                # the chart changed: wait for it to settle (zoom/scroll animations, redraws) so a half-drawn
                # frame is never read. Two identical captures ~0.3 s apart, at most ~1.5 s.
                for _ in range(5):
                    time.sleep(0.3)
                    cg2 = capture.capture(w.wid)
                    if cg2 is None:
                        break
                    a2 = capture.to_array(cg2)
                    fp2 = capture.fingerprint(a2)
                    cg, a = cg2, a2
                    if fp2 == fp:
                        break
                    fp = fp2
            if not force and fp == self.last_fp and self.reading.get("status") == "ok":
                self.reading["window"].update({"x": w.x, "y": w.y, "w": w.w, "h": w.h})
                self.reading["skipped"] = True
                return self.reading
            self.last_fp = fp
            r = self._analyze(w, cg, a)
            if r["status"] != "ok" and not self.pinned:
                # one bad frame (a redraw, a popup, an OCR miss) is not enough to say the chart is gone
                self.misses += 1
                if self.misses < 2 and self.reading.get("status") == "ok":
                    self.reading["stale"] = True
                    return self.reading
                self.target = None          # this window no longer shows a chart: look elsewhere next tick
                return self._lost("Chart closed or hidden")
            self.misses = 0
            if self.save_dir:
                self._save(a, r)
            self.target = self.target if (self.target and self.target.win.wid == w.wid) else Target(w)
            return self._found(r)
        wins = tuple(w.wid for w in capture.list_windows())
        new_window = wins != self.window_set
        self.window_set = wins
        if self.pinned is None and (force or new_window or time.time() - self.last_scan >= SCAN_S):
            hit = self.scan()
            if hit:
                self.target = Target(hit[0])
                return self._found(hit[1])
        return self._lost("No chart on screen")

    # ------------------------------------------------------------------ events
    def _set(self, r: dict) -> dict:
        r.setdefault("time", time.time())
        self.reading = r
        return r

    def _lost(self, why: str) -> dict:
        was = self.reading.get("status") in ("ok", "no_axis") and not self.reading.get("stale_lost")
        self.target = None if not self.pinned else self.target
        r = self._set({"status": "no_chart", "meta": {}, "message": why})
        if was:
            self.on_event("chart_lost", r)
        self.shown_bias = None
        self.last_zone = None
        return r

    @staticmethod
    def chart_key(r: dict) -> tuple:
        """What identifies the chart being read: window, symbol and timeframe."""
        m = r.get("meta") or {}
        return ((r.get("window") or {}).get("wid"), m.get("symbol"), m.get("timeframe"))

    @classmethod
    def switched(cls, a: dict, b: dict) -> bool:
        """Another chart: other window, or symbol/timeframe read in both readings and different.
        (One frame where the header was not read is not a switch.)"""
        ka, kb = cls.chart_key(a), cls.chart_key(b)
        return ka[0] != kb[0] or any(x and y and x != y for x, y in zip(ka[1:], kb[1:]))

    def _found(self, r: dict) -> dict:
        prev = self.reading
        was = prev.get("status") in ("ok", "no_axis")
        if was and prev.get("status") == "ok" and r.get("status") == "ok" and self.switched(prev, r):
            # the user switched symbol, timeframe or chart window: start fresh, this is not a bias flip
            self.shown_bias = self.pending_bias = self.last_zone = None
            r["changed_from"] = " ".join(x for x in self.chart_key(prev)[1:] if x) or "previous chart"
            self._set(r)
            self.on_event("chart_changed", r)
            was = False
        else:
            self._set(r)
            if not was and r.get("status") in ("ok", "no_axis"):
                self.ever_found = True
                self.on_event("chart_found", r)
        if r["status"] != "ok":
            return r
        self.frame = getattr(self, "candidate", None)     # latest analysed frame, in memory only (replaced each time)
        b = (r.get("structure") or {}).get("call") or r["bias"]["bias"]     # the call the notch shows
        # a flip must hold for two readings in a row before it is announced
        if self.shown_bias is None:
            self.shown_bias = b
        elif b != self.shown_bias:
            if self.pending_bias and self.pending_bias[0] == b:
                old, self.shown_bias, self.pending_bias = self.shown_bias, b, None
                self.on_event("bias_flip", {**r, "from": old})
            else:
                self.pending_bias = (b, 1)
        else:
            self.pending_bias = None
        z = r.get("in_zone_zone")
        # notify only for levels that beat random in the NSE test (not FVGs: evidence.py)
        if z and was and not same_zone(z, self.last_zone) and z.get("kind") != "FVG":
            self.on_event("zone_enter", r)
        self.last_zone = z
        from ..chart.plain import approaching
        near = approaching(r)
        if near and self._near_is_new(r, near):
            self.on_event("near_level", {**r, "near": near})
        try:
            self.tracker.observe(r)
            self.tracker.log(r)
        except Exception:
            pass
        return r

    def _near_is_new(self, r: dict, near: dict) -> bool:
        """One "near a level" notice per level, per chart, every 2 hours. The edge read from the screen moves by a
        few pixels between readings, so levels within 0.3% (or half a typical candle) count as the same level."""
        m = r.get("meta") or {}
        chart = (m.get("symbol"), m.get("timeframe"))
        edge = near["edge"]
        tol = max(abs(edge) * 0.003, 0.5 * (r.get("atr_candle") or r.get("atr") or 0))
        now = time.time()
        seen = getattr(self, "near_seen", {})
        keep = [(sd, e, t) for sd, e, t in seen.get(chart, []) if now - t < 7200]
        if any(sd == near["side"] and abs(e - edge) <= tol for sd, e, t in keep):
            seen[chart] = keep
            self.near_seen = seen
            return False
        seen[chart] = keep + [(near["side"], edge, now)]
        self.near_seen = seen
        return True

    def _save(self, a: np.ndarray, r: dict) -> None:
        import json
        from PIL import Image
        self.save_dir.mkdir(parents=True, exist_ok=True)
        stem = self.save_dir / time.strftime("%Y%m%d-%H%M%S")
        Image.fromarray(a).save(f"{stem}.png")
        Path(f"{stem}.json").write_text(json.dumps(r, default=str))

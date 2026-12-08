"""Window listing and capture with Quartz (macOS Screen Recording permission). Frames stay in memory only."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Optional

import numpy as np
import Quartz

OWN_PID = os.getpid()
SKIP_OWNERS = {"Window Server", "Dock", "Control Centre", "Control Center", "Notification Centre",
               "Notification Center", "SystemUIServer", "Spotlight", "Wallpaper", "Screenshot", "loginwindow"}


@dataclass
class WindowInfo:
    wid: int
    owner: str
    title: str
    pid: int
    x: float
    y: float          # top-left origin, points
    w: float
    h: float
    on_screen: bool = True

    @property
    def label(self) -> str:
        t = (self.title or "").strip()
        return f"{self.owner} — {t[:60]}" if t else self.owner


def has_permission() -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def request_permission() -> bool:
    return bool(Quartz.CGRequestScreenCaptureAccess())


def _info(w) -> WindowInfo:
    b = w.get("kCGWindowBounds") or {}
    return WindowInfo(int(w.get("kCGWindowNumber", 0)), str(w.get("kCGWindowOwnerName") or ""),
                      str(w.get("kCGWindowName") or ""), int(w.get("kCGWindowOwnerPID") or 0),
                      float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)), float(b.get("Height", 0)),
                      bool(w.get("kCGWindowIsOnscreen", False)))   # macOS omits the key for windows on other Spaces


def list_windows(min_w: int = 320, min_h: int = 220) -> list[WindowInfo]:
    """Normal app windows on screen, front to back, excluding this app."""
    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        if w.get("kCGWindowLayer", 1) != 0 or int(w.get("kCGWindowOwnerPID") or 0) == OWN_PID:
            continue
        i = _info(w)
        if i.owner in SKIP_OWNERS or i.w < min_w or i.h < min_h or w.get("kCGWindowAlpha", 1) == 0:
            continue
        out.append(i)
    return out


def window(wid: int) -> Optional[WindowInfo]:
    arr = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, wid) or []
    for w in arr:
        if int(w.get("kCGWindowNumber", 0)) == wid:
            return _info(w)
    return None


def capture(wid: int):
    """CGImage of one window at full (Retina) resolution, or None."""
    return Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, wid,
                                          Quartz.kCGWindowImageBoundsIgnoreFraming)


def to_array(cg) -> np.ndarray:
    """CGImage -> RGB uint8 array (H, W, 3)."""
    w, h = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
    bpr = Quartz.CGImageGetBytesPerRow(cg)
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg))
    a = np.frombuffer(bytes(data), dtype=np.uint8).reshape(h, bpr)[:, : w * 4].reshape(h, w, 4)
    info = Quartz.CGImageGetBitmapInfo(cg)
    little = (info & Quartz.kCGBitmapByteOrderMask) == Quartz.kCGBitmapByteOrder32Little
    return np.ascontiguousarray(a[..., [2, 1, 0]] if little else a[..., [1, 2, 3]])


def fingerprint(a: np.ndarray) -> str:
    """Cheap hash of a downsampled frame, to skip unchanged frames."""
    return hashlib.blake2b(np.ascontiguousarray(a[::8, ::8]).tobytes(), digest_size=12).hexdigest()


def main_screen_height() -> float:
    return float(Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size.height)

"""Small macOS helpers: settings file, notifications, global hotkey (Carbon, no Accessibility permission needed)."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable

DATA_DIR = Path(os.getenv("MARKETNOTCH_DATA", str(Path.home() / "Library/Application Support/MarketNotch")))
SETTINGS = DATA_DIR / "settings.json"
DEFAULTS = {"overlay_consent": None, "overlay_on": False, "pinned": None, "interval_s": 5, "notify": True,
            "paused": False, "show_emas": False,
            "display": "chart",
            "layers": ["smc", "msw", "pat", "range"]}   # what is drawn      # "chart": draw on the chart window · "notch": analysed screenshot in the notch


def load_settings() -> dict:
    try:
        return {**DEFAULTS, **json.loads(SETTINGS.read_text())}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(s: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1))


def _clean(s: str, n: int = 180) -> str:
    """Notification text may contain OCR'd symbols: keep printable characters only, short."""
    return re.sub(r"[^\w\s₹.,:;%+\-–()/·×|]", "", str(s))[:n]


def notify(title: str, body: str) -> None:
    """Banner notification through osascript. Values go in as argv, never into the script text."""
    try:
        subprocess.Popen(["osascript", "-e", "on run argv", "-e",
                          "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run",
                          _clean(title, 60), _clean(body)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ------------------------------------------------------------------ global hotkey via Carbon
_carbon = None
_handlers: list = []          # keep ctypes callbacks alive
CONTROL, OPTION, CMD, SHIFT = 4096, 2048, 256, 512
KEY_O, KEY_E = 31, 14


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def _fourcc(s: str) -> int:
    return int.from_bytes(s.encode(), "big")


def register_hotkeys(bindings: dict[int, tuple[int, int, Callable[[], None]]]) -> bool:
    """bindings: id -> (keycode, modifiers, callback). Returns False if Carbon is unavailable."""
    global _carbon
    try:
        _carbon = _carbon or ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        c = _carbon
        c.GetApplicationEventTarget.restype = ctypes.c_void_p
        c.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                        ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        c.InstallEventHandler.argtypes = [ctypes.c_void_p, _HANDLER, ctypes.c_uint32, ctypes.POINTER(_EventTypeSpec),
                                          ctypes.c_void_p, ctypes.c_void_p]
        c.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, ctypes.c_void_p,
                                          ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        target = c.GetApplicationEventTarget()

        def handler(_next, event, _data):
            hk = _HotKeyID()
            c.GetEventParameter(event, _fourcc("----"), _fourcc("hkid"), None, ctypes.sizeof(hk), None,
                                ctypes.byref(hk))
            b = bindings.get(hk.id)
            if b:
                try:
                    b[2]()
                except Exception:
                    pass
            return 0

        cb = _HANDLER(handler)
        _handlers.append(cb)
        spec = _EventTypeSpec(_fourcc("keyb"), 5)       # kEventClassKeyboard, kEventHotKeyPressed
        c.InstallEventHandler(target, cb, 1, ctypes.byref(spec), None, None)
        for hid, (key, mods, _) in bindings.items():
            ref = ctypes.c_void_p()
            c.RegisterEventHotKey(key, mods, _HotKeyID(_fourcc("MNch"), hid), target, 0, ctypes.byref(ref))
        return True
    except (OSError, AttributeError):
        return False

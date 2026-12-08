"""The analysed screenshot shown inside the notch: only the latest one, kept in memory.

Each new reading replaces the previous picture, so old screenshots never pile up. Nothing touches the disk
unless the user presses Save, which writes that one picture to ~/Pictures/Market Notch.
"""
from __future__ import annotations

import io
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from . import draw

SAVE_DIR = Path(os.getenv("MARKETNOTCH_SAVE_DIR", str(Path.home() / "Pictures" / "Market Notch")))
MAX_W = 1600                    # enough for the notch and the large view; keeps memory small


def safe_name(text: str) -> str:
    """Symbol/timeframe come from OCR (untrusted): keep letters, digits, '-' and '_' only."""
    return re.sub(r"[^A-Za-z0-9_-]+", "", text or "")[:24] or "chart"


class Snapshot:
    def __init__(self):
        self.lock = threading.Lock()
        self.png: Optional[bytes] = None
        self.size = (0, 0)
        self.meta: dict = {}
        self.taken = 0.0
        self.saved_path: Optional[Path] = None

    def update(self, img: np.ndarray, reading: dict, layers=None) -> None:
        """Replace the picture with this frame and its drawings (the previous one is dropped)."""
        if reading.get("status") != "ok" or img is None:
            return
        im = draw.annotate(img, reading, layers=layers).convert("RGB")
        if im.width > MAX_W:
            im = im.resize((MAX_W, round(im.height * MAX_W / im.width)))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=False)
        with self.lock:
            self.png, self.size = buf.getvalue(), im.size
            self.meta = dict(reading.get("meta") or {})
            self.taken = time.time()
            self.saved_path = None

    def clear(self) -> None:
        with self.lock:
            self.png, self.size, self.meta, self.saved_path = None, (0, 0), {}, None

    def filename(self) -> str:
        m = self.meta
        stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(self.taken or time.time()))
        return f"{safe_name(m.get('symbol'))} {safe_name(m.get('timeframe'))} {stamp}.png".replace("  ", " ")

    def save(self, folder: Path = None) -> Optional[Path]:
        """Write the current picture (only when the user asks). Returns the file, or None if there is none."""
        with self.lock:
            if not self.png:
                return None
            folder = Path(folder or SAVE_DIR)
            folder.mkdir(parents=True, exist_ok=True)
            p = folder / self.filename()
            p.write_bytes(self.png)
            self.saved_path = p
            return p

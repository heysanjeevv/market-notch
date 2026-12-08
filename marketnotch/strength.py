"""Relative strength: is the stock on screen leading or lagging the market and its sector?

Only official NSE end-of-day closes are used (nse_eod_prices.csv, nse_indices.csv and index_members.csv in the NSE
data folder, see chart/nse.py). Returns over 20 and 60 sessions are compared with Nifty 50 and the stock's sector
index, and the 60-session return is ranked among Nifty 500 stocks.

Tested (one year, 473 stocks): the strongest fifth over 60 sessions beat Nifty over the next 20 sessions 53% of the
time vs 50% for the weakest fifth (34 dates): a description of the past, not a signal.
"""
from __future__ import annotations

import csv
import threading
from collections import defaultdict
from pathlib import Path
from typing import Optional

from .chart import nse

KEEP = 130          # sessions kept per symbol

SECTOR_INDEX = {
    "Financial Services": "Nifty Financial Services", "Capital Goods": "Nifty Capital Goods",
    "Healthcare": "Nifty Healthcare Index", "Automobile and Auto Components": "Nifty Auto",
    "Fast Moving Consumer Goods": "Nifty FMCG", "Chemicals": "Nifty Chemicals",
    "Information Technology": "Nifty IT", "Consumer Services": "Nifty Consumer Services",
    "Metals & Mining": "Nifty Metal", "Power": "Nifty Power", "Oil Gas & Consumable Fuels": "Nifty Oil & Gas",
    "Consumer Durables": "Nifty Consumer Durables", "Realty": "Nifty Realty", "Construction": "Nifty Construction",
    "Telecommunication": "Nifty Telecommunications", "Construction Materials": "Nifty Cement",
    "Media Entertainment & Publication": "Nifty Media", "Services": "Nifty Services Sector",
}
EDGE_NOTE = ("In the test, strength over 60 sessions barely carried on (53% vs 50% beat Nifty over the next 20): "
             "it describes the past.")


def _ret(xs: list[float], n: int) -> Optional[float]:
    if len(xs) <= n or not xs[-1 - n]:
        return None
    return (xs[-1] / xs[-1 - n] - 1) * 100


class Strength:
    """Loads the files once (in the background) and answers per symbol from memory."""

    def __init__(self, folder: Optional[Path] = None):
        self.folder = folder
        self.closes: dict[str, list[float]] = {}
        self.dates: dict[str, str] = {}
        self.index: dict[str, list[float]] = {}
        self.industry: dict[str, str] = {}
        self.n500: set[str] = set()
        self.loaded = False
        self.loaded_mtime = 0.0
        self._busy = False
        self._cache: dict[str, Optional[dict]] = {}

    def load(self) -> None:
        d = self.folder or nse.data_dir()
        mt = self._mtime()
        rows: dict[str, list[tuple[str, float]]] = defaultdict(list)
        try:
            with open(d / "nse_eod_prices.csv", newline="") as f:
                for r in csv.DictReader(f):
                    try:
                        rows[r["symbol"].upper()].append((r["trade_date"], float(r["close"])))
                    except (KeyError, ValueError, AttributeError):
                        continue
        except OSError:
            pass
        closes, dates = {}, {}
        for s, v in rows.items():
            v.sort()
            v = v[-KEEP:]
            # a one-day jump over 35% is almost always an unadjusted split or bonus: use only what follows it
            for i in range(len(v) - 1, 0, -1):
                if abs(v[i][1] / v[i - 1][1] - 1) > 0.35:
                    v = v[i:]
                    break
            closes[s] = [c for _, c in v]
            dates[s] = v[-1][0]
        ix: dict[str, list[tuple[str, float]]] = defaultdict(list)
        try:
            with open(d / "nse_indices.csv", newline="") as f:
                for r in csv.DictReader(f):
                    try:
                        ix[r["index"].strip().lower()].append((r["trade_date"], float(r["close"])))
                    except (KeyError, ValueError, AttributeError):
                        continue
        except OSError:
            pass
        index = {k: [c for _, c in sorted(v)[-KEEP:]] for k, v in ix.items()}
        industry, n500 = {}, set()
        try:
            with open(d / "index_members.csv", newline="") as f:
                for r in csv.DictReader(f):
                    s = (r.get("symbol") or "").upper()
                    industry[s] = r.get("industry") or ""
                    if r.get("nifty500"):
                        n500.add(s)
        except OSError:
            pass
        self.closes, self.dates, self.index, self.industry, self.n500 = closes, dates, index, industry, n500
        self._cache = {}
        self.loaded_mtime = mt
        self.loaded = True

    def _mtime(self) -> float:
        try:
            return ((self.folder or nse.data_dir()) / "nse_eod_prices.csv").stat().st_mtime
        except OSError:
            return 0.0

    def load_async(self, done=None) -> None:
        """Load once, and again when the NSE file changed (a new session was synced)."""
        if self._busy or (self.loaded and self._mtime() == self.loaded_mtime):
            return
        self._busy = True

        def run():
            try:
                self.load()
            finally:
                self._busy = False
                if done:
                    done()
        threading.Thread(target=run, daemon=True).start()

    def of(self, symbol: Optional[str]) -> Optional[dict]:
        """Numbers and one plain line for an NSE stock, or None (not loaded, unknown, too little history)."""
        if not self.loaded or not symbol:
            return None
        s = symbol.upper()
        if s not in self._cache:
            self._cache[s] = self._of(s)
        return self._cache[s]

    def _of(self, s: str) -> Optional[dict]:
        xs = self.closes.get(s)
        if not xs or len(xs) < 61:
            return None
        nifty = self.index.get("nifty 50") or []
        sec_name = SECTOR_INDEX.get(self.industry.get(s, ""))
        sec = self.index.get(sec_name.lower()) if sec_name else None
        out = {"symbol": s, "date": self.dates.get(s), "r20": _ret(xs, 20), "r60": _ret(xs, 60),
               "nifty20": _ret(nifty, 20), "nifty60": _ret(nifty, 60), "sector": sec_name,
               "sec20": _ret(sec, 20) if sec else None, "sec60": _ret(sec, 60) if sec else None}
        peers = [_ret(v, 60) for k, v in self.closes.items() if k in self.n500 and len(v) >= 61]
        peers = [p for p in peers if p is not None]
        if out["r60"] is not None and len(peers) >= 100:
            out["rank60"] = round(100 * sum(p < out["r60"] for p in peers) / len(peers))
        out["text"] = line(out)
        return out


def line(st: dict) -> Optional[str]:
    """'Vs the market (NSE closes to 2026-12-04): +3.1% in 20 sessions vs Nifty +1.2% and Oil & Gas +0.5%: stronger
    than both. Over 60 sessions: better than 72% of Nifty 500 stocks.'"""
    r20, n20 = st.get("r20"), st.get("nifty20")
    if r20 is None or n20 is None:
        return None
    from datetime import date
    try:
        d = date.fromisoformat(st.get("date") or "").strftime("%d %b")
    except ValueError:
        d = str(st.get("date"))
    parts = [f"Vs the market (20 sessions to {d}): {r20:+.1f}% vs Nifty {n20:+.1f}%"]
    s20 = st.get("sec20")
    sec = (st.get("sector") or "").replace("Nifty ", "").replace(" Index", "")
    if s20 is not None:
        parts[0] += f" and {sec} {s20:+.1f}%"
    beats = [r20 > n20] + ([r20 > s20] if s20 is not None else [])
    word = ("stronger than both" if all(beats) and len(beats) == 2 else "weaker than both" if not any(beats) and
            len(beats) == 2 else "stronger than Nifty" if beats == [True] else "weaker than Nifty" if beats == [False]
            else "stronger than Nifty, weaker than its sector" if beats[0] else
            "weaker than Nifty, stronger than its sector")
    txt = parts[0] + f": {word}."
    if st.get("rank60") is not None:
        txt += f" 60 sessions: better than {st['rank60']}% of Nifty 500."
    return txt

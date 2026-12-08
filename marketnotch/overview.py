"""Today's market overview, shown in the notch when no chart is on screen.

Only official NSE end-of-day files are used (the same archives as market.py): the index closing file
(ind_close_all_DDMMYYYY.csv) and the equity bhavcopy. Every number below is read from those files or computed from
them in Python. Nothing comes from AI and nothing is guessed: a missing file leaves its part out.

- Indices: close and % change of the headline indices, from the index file ("Change(%)", or computed from
  "Points Change" when that is blank).
- Sectors: the best and worst of NSE's sector indices by % change.
- Breadth: equity-series stocks that closed above / below / at their previous close (bhavcopy ClsPric vs
  PrvsClsgPric).
- Index board: every index in BOARD with its close, % change and its own advances / declines (members from NSE's
  official constituent lists, ind_*list.csv, counted against the bhavcopy).
- Movers: of the 100 stocks with the highest traded value that day, the 3 biggest gainers and losers by % change.

The files appear on NSE in the evening (around 6 pm IST), so during market hours this is the last session.
"""
from __future__ import annotations

import csv
import io
import threading
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional

from .market import BHAV_URL, EQUITY_SERIES, INDEX_URL, http_get, ist_now

HEADLINE = ["Nifty 50", "Nifty Bank", "Nifty Midcap 100", "Nifty Smallcap 100", "India VIX"]
SHORT = {"Nifty 50": "Nifty", "Nifty Bank": "Bank Nifty", "Nifty Midcap 100": "Midcap 100",
         "Nifty Smallcap 100": "Smallcap 100", "India VIX": "VIX"}
# the index board: (name in NSE's index closing file, short label, constituent list on nsearchives)
BOARD = [
    ("Nifty 50", "Nifty 50", "ind_nifty50list.csv"),
    ("Nifty Next 50", "Next 50", "ind_niftynext50list.csv"),
    ("Nifty Midcap 100", "Midcap 100", "ind_niftymidcap100list.csv"),
    ("Nifty Smallcap 100", "Smallcap 100", "ind_niftysmallcap100list.csv"),
    ("Nifty 500", "Nifty 500", "ind_nifty500list.csv"),
    ("Nifty Bank", "Bank", "ind_niftybanklist.csv"),
    ("Nifty Financial Services", "Fin Services", "ind_niftyfinancelist.csv"),
    ("Nifty PSU Bank", "PSU Bank", "ind_niftypsubanklist.csv"),
    ("Nifty IT", "IT", "ind_niftyitlist.csv"),
    ("Nifty Auto", "Auto", "ind_niftyautolist.csv"),
    ("Nifty FMCG", "FMCG", "ind_niftyfmcglist.csv"),
    ("Nifty Pharma", "Pharma", "ind_niftypharmalist.csv"),
    ("Nifty Healthcare Index", "Healthcare", "ind_niftyhealthcarelist.csv"),
    ("Nifty Metal", "Metal", "ind_niftymetallist.csv"),
    ("Nifty Energy", "Energy", "ind_niftyenergylist.csv"),
    ("Nifty Oil & Gas", "Oil & Gas", "ind_niftyoilgaslist.csv"),
    ("Nifty Realty", "Realty", "ind_niftyrealtylist.csv"),
    ("Nifty Infrastructure", "Infra", "ind_niftyinfralist.csv"),
    ("Nifty Commodities", "Commodities", "ind_niftycommoditieslist.csv"),
    ("Nifty Consumer Durables", "Cons. Durables", "ind_niftyconsumerdurableslist.csv"),
    ("Nifty Media", "Media", "ind_niftymedialist.csv"),
    ("India VIX", "VIX", None),
]
LIST_URL = "https://nsearchives.nseindia.com/content/indices/{name}"
LISTS_EVERY_S = 7 * 86400          # constituent lists change twice a year: fetched again after a week


def parse_members(raw: bytes) -> list[str]:
    """Symbols from an NSE constituent list (columns Company Name, Industry, Symbol, Series, ISIN Code)."""
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        s = (r.get("Symbol") or "").strip().upper()
        if s:
            out.append(s)
    return out


def board(ix: dict, stocks: list[dict], members: dict[str, list[str]]) -> list[dict]:
    """[{name, short, close, pct, up, down, flat, n}] in BOARD order. up/down/flat count the index's members that
    closed above / below / at their previous close in the bhavcopy; None when the list or bhavcopy is missing."""
    lk = {k.lower(): v for k, v in ix.items()}
    by = {s["symbol"]: s for s in stocks}
    out = []
    for name, short, lst in BOARD:
        h = lk.get(name.lower())
        if not h:
            continue
        row = {"name": name, "short": short, "close": h["close"], "pct": h["pct"], "up": None, "down": None,
               "flat": None, "n": None}
        mem = [by[m] for m in members.get(lst or "", []) if m in by]
        if mem:
            row.update(up=sum(m["close"] > m["prev"] for m in mem), down=sum(m["close"] < m["prev"] for m in mem),
                       flat=sum(m["close"] == m["prev"] for m in mem), n=len(mem))
        out.append(row)
    return out


SECTORS = ["Nifty Auto", "Nifty Bank", "Nifty Financial Services", "Nifty FMCG", "Nifty IT", "Nifty Media",
           "Nifty Metal", "Nifty Pharma", "Nifty PSU Bank", "Nifty Private Bank", "Nifty Realty",
           "Nifty Healthcare Index", "Nifty Consumer Durables", "Nifty Oil & Gas", "Nifty Energy",
           "Nifty Infrastructure", "Nifty Commodities", "Nifty Chemicals"]


def _f(x) -> Optional[float]:
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return None


def parse_indices(raw: bytes) -> dict[str, dict]:
    out = {}
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        name = (r.get("Index Name") or "").strip()
        close, pts, pct = _f(r.get("Closing Index Value")), _f(r.get("Points Change")), _f(r.get("Change(%)"))
        if not name or close is None:
            continue
        if pct is None and pts is not None and close - pts:
            pct = pts / (close - pts) * 100
        out[name] = {"name": name, "close": close, "change": pts, "pct": pct, "date": r.get("Index Date")}
    return out


def parse_stocks(raw: bytes) -> list[dict]:
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        if r.get("SctySrs") not in EQUITY_SERIES or not r.get("TckrSymb"):
            continue
        c, p, v = _f(r.get("ClsPric")), _f(r.get("PrvsClsgPric")), _f(r.get("TtlTrfVal"))
        if c is None or not p:
            continue
        out.append({"symbol": r["TckrSymb"].upper(), "close": c, "prev": p, "pct": (c - p) / p * 100,
                    "value": v or 0.0})
    return out


def build(index_raw: Optional[bytes], bhav_raw: Optional[bytes], day: date,
          members: Optional[dict[str, list[str]]] = None) -> dict:
    """The overview as numbers plus short lines of text for the notch. members: list file -> symbols."""
    ix = parse_indices(index_raw) if index_raw else {}
    st = parse_stocks(bhav_raw) if bhav_raw else []
    lk = {k.lower(): v for k, v in ix.items()}               # NSE writes "NIFTY Midcap 100" and "Nifty Bank"
    heads = [{**lk[n.lower()], "name": n} for n in HEADLINE if n.lower() in lk]
    secs = sorted(({**lk[n.lower()], "name": n} for n in SECTORS if n.lower() in lk and lk[n.lower()]["pct"] is not None),
                  key=lambda x: -x["pct"])
    breadth = None
    if st:
        breadth = {"up": sum(s["close"] > s["prev"] for s in st), "down": sum(s["close"] < s["prev"] for s in st),
                   "flat": sum(s["close"] == s["prev"] for s in st)}
    top = sorted(st, key=lambda s: -s["value"])[:100]
    gainers = sorted(top, key=lambda s: -s["pct"])[:3]
    losers = sorted(top, key=lambda s: s["pct"])[:3]

    def pc(x):
        return f"{x:+.2f}%" if x is not None else "n/a"

    lines = []
    brd = board(ix, st, members or {})
    if heads and not brd:                               # the board shows them, with more detail
        lines.append(" · ".join(f"{SHORT.get(h['name'], h['name'])} {h['close']:,.2f} {pc(h['pct'])}" for h in heads))
    if breadth:
        tone = ("more stocks rose than fell" if breadth["up"] > breadth["down"] * 1.2 else
                "more stocks fell than rose" if breadth["down"] > breadth["up"] * 1.2 else "rises and falls were even")
        lines.append(f"Breadth: {breadth['up']:,} up · {breadth['down']:,} down · {breadth['flat']:,} unchanged "
                     f"({tone})")
    if len(secs) >= 2:
        lines.append("Sectors: strongest " + ", ".join(f"{s['name'].replace('Nifty ', '')} {pc(s['pct'])}"
                                                       for s in secs[:2])
                     + " · weakest " + ", ".join(f"{s['name'].replace('Nifty ', '')} {pc(s['pct'])}"
                                                 for s in secs[-2:][::-1]))
    if gainers:
        lines.append("Most-traded movers: " + ", ".join(f"{s['symbol']} {pc(s['pct'])}" for s in gainers)
                     + " · " + ", ".join(f"{s['symbol']} {pc(s['pct'])}" for s in losers))
    return {"date": day.isoformat(), "board": brd, "indices": heads, "sectors": secs, "breadth": breadth, "gainers": gainers,
            "losers": losers, "lines": lines, "ok": bool(lines)}


def mood_line(ov: Optional[dict]) -> Optional[str]:
    """'Market last session (04 Dec): Nifty +0.21%, 1,234 stocks up / 987 down.' for a stock's card."""
    if not ov or not ov.get("ok"):
        return None
    n = next((h for h in ov.get("indices") or [] if h["name"] == "Nifty 50"), None)
    b = ov.get("breadth")
    if not n and not b:
        return None
    try:
        d = date.fromisoformat(ov["date"]).strftime("%d %b")
    except (ValueError, TypeError, KeyError):
        d = str(ov.get("date"))
    bits = []
    if n and n.get("pct") is not None:
        bits.append(f"Nifty {n['pct']:+.2f}%")
    if b:
        bits.append(f"{b['up']:,} stocks up / {b['down']:,} down")
    return f"Market last session ({d}): " + ", ".join(bits) + "." if bits else None


class Overview:
    """Fetches the latest NSE session's files in the background (at most every 30 minutes) and keeps the result.
    Raw files are cached in `cache` for the latest session only."""

    def __init__(self, cache: Path, fetch: Callable[[str], Optional[bytes]] = http_get):
        self.cache = cache
        self.fetch = fetch
        self.data: Optional[dict] = None
        self.checked = 0.0
        self._busy = False

    def _get(self, url: str, path: Path) -> Optional[bytes]:
        if path.exists():
            return path.read_bytes()
        try:
            raw = self.fetch(url)
        except Exception:
            return None
        if raw:
            self.cache.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        return raw

    def members(self) -> dict[str, list[str]]:
        """Constituent lists of the board's indices, cached in a folder next to the session files and fetched
        again after a week. A list that cannot be fetched keeps its old copy, or is left out."""
        d = self.cache.parent / "index_lists"
        out = {}
        for _, _, lst in BOARD:
            if not lst:
                continue
            p = d / lst
            fresh = p.exists() and time.time() - p.stat().st_mtime < LISTS_EVERY_S
            if not fresh:
                try:
                    raw = self.fetch(LIST_URL.format(name=lst))
                except Exception:
                    raw = None
                if raw and parse_members(raw):
                    d.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(raw)
            if p.exists():
                out[lst] = parse_members(p.read_bytes())
        return out

    def refresh(self, today: Optional[date] = None) -> Optional[dict]:
        today = today or ist_now().date()
        for back in range(0, 8):
            d = today - timedelta(days=back)
            if d.weekday() >= 5:
                continue
            ix = self._get(INDEX_URL.format(dmy=d.strftime("%d%m%Y")), self.cache / f"{d:%Y%m%d}_index.csv")
            if not ix:
                continue
            bh = self._get(BHAV_URL.format(ymd=d.strftime("%Y%m%d")), self.cache / f"{d:%Y%m%d}_bhav.zip")
            self.data = build(ix, bh, d, self.members())
            for p in self.cache.glob("*_*"):                 # keep only this session's files
                if not p.name.startswith(f"{d:%Y%m%d}_"):
                    p.unlink(missing_ok=True)
            break
        self.checked = time.time()
        return self.data

    def refresh_async(self, done: Optional[Callable[[], None]] = None, every_s: float = 1800) -> None:
        if self._busy or (self.data and time.time() - self.checked < every_s):
            return
        self._busy = True

        def run():
            try:
                self.refresh()
            finally:
                self._busy = False
                if done:
                    done()
        threading.Thread(target=run, daemon=True).start()

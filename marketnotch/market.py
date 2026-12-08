"""NSE end-of-day data for higher-timeframe analysis: official NSE Bhavcopy and index files from the internet.

- Seed: an existing Portfolio Intelligence AI market folder (MARKETNOTCH_NSE_DIR, default
  ~/PortfolioIntelligenceAI/data/market) is read per symbol when present, so nothing is downloaded twice.
- Sync (on by default): every session newer than what is on disk is downloaded from nsearchives.nseindia.com
  into ~/Library/Application Support/MarketNotch/nse. With no seed, about a year of sessions is backfilled once.
- Only public files are requested, with a generic User-Agent; nothing about the user is sent.
- Weekly and monthly candles are built from daily candles in Python.

AI is never used for these prices. Missing data stays missing: the higher-timeframe panel then says so.
"""
from __future__ import annotations

import csv
import io
import os
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from .chart import nse
from .chart.model import Candle

ROOT = Path(os.getenv("MARKETNOTCH_DATA", str(Path.home() / "Library/Application Support/MarketNotch"))) / "nse"
BHAV_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
INDEX_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv"
UA = "MarketNotch/0.1 (personal chart reader)"
EQUITY_SERIES = {"EQ", "BE", "BZ", "SM", "ST"}
INDEX_ALIASES = {
    "NIFTY": "Nifty 50", "NIFTY50": "Nifty 50", "NIFTY_50": "Nifty 50", "CNXNIFTY": "Nifty 50",
    "BANKNIFTY": "Nifty Bank", "NIFTYBANK": "Nifty Bank", "CNXBANK": "Nifty Bank",
    "FINNIFTY": "Nifty Financial Services", "CNXFINANCE": "Nifty Financial Services",
    "MIDCPNIFTY": "Nifty Midcap Select", "NIFTYMIDCAP": "Nifty Midcap 100", "CNXIT": "Nifty IT",
    "NIFTYIT": "Nifty IT", "CNXAUTO": "Nifty Auto", "NIFTYAUTO": "Nifty Auto", "CNXPHARMA": "Nifty Pharma",
    "NIFTYPHARMA": "Nifty Pharma", "CNXFMCG": "Nifty FMCG", "NIFTYFMCG": "Nifty FMCG", "CNXMETAL": "Nifty Metal",
    "NIFTYMETAL": "Nifty Metal", "NIFTYNEXT50": "Nifty Next 50", "INDIAVIX": "India VIX",
}

Fetcher = Callable[[str], Optional[bytes]]


def http_get(url: str, timeout: float = 25) -> Optional[bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise


def _f(x) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_bhav(raw: bytes) -> list[tuple]:
    """UDiFF CM bhavcopy (zip or csv) -> [(symbol, date, o, h, l, c, volume)] for equity series."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        if r.get("SctySrs") not in EQUITY_SERIES or not r.get("TckrSymb"):
            continue
        o, h, l, c = (_f(r.get(k)) for k in ("OpnPric", "HghPric", "LwPric", "ClsPric"))
        if None in (o, h, l, c):
            continue
        out.append((r["TckrSymb"].upper(), r["TradDt"], o, h, l, c, _f(r.get("TtlTradgVol")) or 0))
    return out


def parse_index(raw: bytes) -> list[tuple]:
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        try:
            d = datetime.strptime(r["Index Date"], "%d-%m-%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        o, h, l, c = (_f(r.get(k)) for k in ("Open Index Value", "High Index Value", "Low Index Value",
                                              "Closing Index Value"))
        if None in (o, h, l, c):
            continue
        out.append((r["Index Name"].strip(), d, o, h, l, c, 0.0))
    return out


def ist_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=5, minutes=30)))


def resample(daily: list[dict], unit: str) -> list[dict]:
    """Daily rows {date,o,h,l,c} -> weekly ('W', ISO week) or monthly ('M') candles."""
    out: list[dict] = []
    key = None
    for r in daily:
        d = date.fromisoformat(r["date"])
        k = d.isocalendar()[:2] if unit == "W" else (d.year, d.month)
        if k != key:
            out.append(dict(r))
            key = k
        else:
            b = out[-1]
            b["h"], b["l"], b["c"], b["date_end"] = max(b["h"], r["h"]), min(b["l"], r["l"]), r["c"], r["date"]
    return out


def to_candles(rows: list[dict]) -> list[Candle]:
    return [Candle(r["o"], r["h"], r["l"], r["c"]) for r in rows]


class NSEStore:
    def __init__(self, root: Path = ROOT, seed: Optional[Path] = None, fetch: Fetcher = http_get):
        self.root = Path(root)
        self.seed = Path(seed) if seed else nse.data_dir()
        self.fetch = fetch
        self.lock = threading.Lock()
        self._cache: dict[str, list[dict]] = {}
        self.status = {"state": "idle", "text": "", "last_session": None}

    # ------------------------------------------------------------------ reading
    def index_name(self, symbol: str) -> Optional[str]:
        s = symbol.upper().replace(" ", "")
        return INDEX_ALIASES.get(s)

    def daily(self, symbol: str) -> list[dict]:
        """Daily candles for an NSE symbol or index alias, oldest first. Empty if unknown."""
        if not symbol:
            return []
        key = symbol.upper()
        with self.lock:
            if key in self._cache:
                return self._cache[key]
        idx = self.index_name(key)
        rows: dict[str, dict] = {}
        if idx:
            self._seed_rows(self.seed / "nse_indices.csv", idx, rows, index=True)
            self._own_rows("idx", idx, rows)
        else:
            self._seed_rows(self.seed / "nse_eod_prices.csv", key, rows, index=False)
            self._own_rows("eq", key, rows)
        out = [rows[d] for d in sorted(rows)]
        with self.lock:
            self._cache[key] = out
        return out

    def _seed_rows(self, path: Path, name: str, rows: dict, index: bool) -> None:
        if not path.exists():
            return
        prefix = (name + ",").encode()
        with open(path, "rb") as f:
            header = f.readline().decode().strip().split(",")
            col = {h: i for i, h in enumerate(header)}
            hit = False
            for line in f:
                if line.startswith(prefix):
                    hit = True
                    p = line.decode("utf-8", "replace").rstrip("\n").split(",")
                    try:
                        rows[p[col["trade_date"]]] = {"date": p[col["trade_date"]], "o": float(p[col["open"]]),
                                                      "h": float(p[col["high"]]), "l": float(p[col["low"]]),
                                                      "c": float(p[col["close"]])}
                    except (ValueError, IndexError, KeyError):
                        continue
                elif hit and not index:
                    break                      # equity file is sorted by symbol: done

    def _own_rows(self, kind: str, name: str, rows: dict) -> None:
        d = self.root / kind
        if not d.exists():
            return
        prefix = name + ","
        for f in sorted(d.glob("*.csv")):
            for line in f.read_text().splitlines():
                if line.startswith(prefix):
                    p = line.split(",")
                    try:
                        rows[p[1]] = {"date": p[1], "o": float(p[2]), "h": float(p[3]), "l": float(p[4]),
                                      "c": float(p[5])}
                    except (ValueError, IndexError):
                        pass

    def sessions_on_disk(self) -> set[str]:
        s: set[str] = set()
        st = self.seed / "state.json"
        if st.exists():
            import json
            try:
                s |= set(json.loads(st.read_text()).get("sessions", []))
            except ValueError:
                pass
        for kind in ("eq",):
            d = self.root / kind
            if d.exists():
                s |= {f.stem for f in d.glob("*.csv")}
        return s

    # ------------------------------------------------------------------ syncing
    def sync(self, backfill: int = 250, progress: Optional[Callable[[str], None]] = None) -> dict:
        """Download sessions newer than what is on disk (and backfill when there is nothing). Safe to call often."""
        say = progress or (lambda t: None)
        have = self.sessions_on_disk()
        now = ist_now()
        end = now.date() if now.hour * 60 + now.minute >= 18 * 60 + 30 else now.date() - timedelta(days=1)
        if have:
            start = date.fromisoformat(max(have)) + timedelta(days=1)
            want = None
        else:
            start = end - timedelta(days=int(backfill * 1.5) + 10)
            want = backfill
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        days = [d for d in days if d.weekday() < 5]
        if want:
            days = days[::-1]                    # newest first when backfilling
        got = 0
        self.status.update(state="syncing", text="")
        for i, d in enumerate(days):
            if want and got >= want:
                break
            say(f"Downloading NSE data {i + 1}/{len(days)}")
            try:
                raw = self.fetch(BHAV_URL.format(ymd=d.strftime("%Y%m%d")))
            except Exception as e:                    # network down: keep what we have
                self.status.update(state="offline", text=f"NSE download failed: {type(e).__name__}")
                return self.status
            if not raw:
                continue                              # holiday or not published yet
            rows = parse_bhav(raw)
            if not rows:
                continue
            self._write("eq", d, rows)
            try:
                ix = self.fetch(INDEX_URL.format(dmy=d.strftime("%d%m%Y")))
                if ix:
                    self._write("idx", d, parse_index(ix))
            except Exception:
                pass
            got += 1
        with self.lock:
            self._cache.clear()
        last = max(self.sessions_on_disk(), default=None)
        self.status.update(state="ok", last_session=last,
                           text=f"NSE data up to {last}" + (f" (+{got} new)" if got else ""))
        return self.status

    def backfill_older(self, sessions: int = 250, pause_s: float = 0.3,
                       progress: Optional[Callable[[str], None]] = None) -> int:
        """Once: download `sessions` more official sessions before the oldest one on disk (for monthly charts).
        Runs in the background; stops quietly when offline. Returns how many sessions were added."""
        import json
        import time
        mark = self.root / "backfill.json"
        if mark.exists():
            return 0
        have = self.sessions_on_disk()
        if not have:
            return 0
        d = date.fromisoformat(min(have)) - timedelta(days=1)
        got = tried = 0
        while got < sessions and tried < int(sessions * 1.6):
            if d.weekday() < 5:
                tried += 1
                try:
                    raw = self.fetch(BHAV_URL.format(ymd=d.strftime("%Y%m%d")))
                except Exception:
                    return got                       # offline: try again next launch (no mark written)
                rows = parse_bhav(raw) if raw else []
                if rows:
                    self._write("eq", d, rows)
                    try:
                        ix = self.fetch(INDEX_URL.format(dmy=d.strftime("%d%m%Y")))
                        if ix:
                            self._write("idx", d, parse_index(ix))
                    except Exception:
                        pass
                    got += 1
                    if progress and got % 25 == 0:
                        progress(f"older NSE history: {got}/{sessions} sessions")
                time.sleep(pause_s)
            d -= timedelta(days=1)
        self.root.mkdir(parents=True, exist_ok=True)
        mark.write_text(json.dumps({"added": got, "oldest": d.isoformat()}))
        with self.lock:
            self._cache.clear()
        return got

    def _write(self, kind: str, d: date, rows: list[tuple]) -> None:
        p = self.root / kind
        p.mkdir(parents=True, exist_ok=True)
        tmp = p / f".{d.isoformat()}.tmp"
        tmp.write_text("\n".join(",".join([r[0], d.isoformat(), *[repr(x) for x in r[2:6]]]) for r in rows))
        tmp.replace(p / f"{d.isoformat()}.csv")

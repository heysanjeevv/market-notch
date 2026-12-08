"""Optional cross-check against NSE end-of-day data (Bhavcopy CSVs, e.g. from Portfolio Intelligence AI).

Set MARKETNOTCH_NSE_DIR to a folder holding `nse_bhav_symbols.csv` and `latest_session.csv`
(default: ~/PortfolioIntelligenceAI/data/market). Missing files simply turn the check off.
"""
from __future__ import annotations

import csv
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional


def data_dir() -> Path:
    return Path(os.getenv("MARKETNOTCH_NSE_DIR", str(Path.home() / "PortfolioIntelligenceAI/data/market")))


def _key() -> tuple[str, float]:
    """Folder and the session file's modification time: a newly synced file is read again."""
    d = data_dir()
    try:
        mt = (d / "latest_session.csv").stat().st_mtime
    except OSError:
        mt = 0.0
    return str(d), mt


@lru_cache(maxsize=4)
def _load(d: str, mtime: float = 0.0) -> tuple[frozenset, dict, dict]:
    p = Path(d)
    syms: set[str] = set()
    closes: dict[str, tuple[str, float]] = {}
    sessions: dict[str, dict] = {}
    try:
        with open(p / "nse_bhav_symbols.csv", newline="") as f:
            syms = {r["symbol"].strip().upper() for r in csv.DictReader(f) if r.get("symbol")}
    except OSError:
        pass
    try:
        with open(p / "latest_session.csv", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    sym = r["symbol"].strip().upper()
                    closes[sym] = (r["trade_date"], float(r["close"]))
                except (KeyError, ValueError):
                    continue
                try:
                    sessions[sym] = {"date": r["trade_date"], "open": float(r["open"]), "high": float(r["high"]),
                                     "low": float(r["low"]), "close": float(r["close"])}
                    if r.get("prev_close"):
                        sessions[sym]["prev_close"] = float(r["prev_close"])
                except (KeyError, ValueError, TypeError):
                    pass                              # a row without full OHLC: no session levels for it
    except OSError:
        pass
    return frozenset(syms | set(closes)), closes, sessions


@lru_cache(maxsize=2)
def _synced_symbols(path: str, mtime: float) -> frozenset:
    try:
        with open(path) as f:
            return frozenset(ln.split(",", 1)[0].strip().upper() for ln in f if "," in ln)
    except OSError:
        return frozenset()


def symbols() -> set:
    """NSE equity symbols: the seed folder's list plus the newest session Market Notch synced itself (so a new
    user without the seed folder still gets every NSE stock once the first sync has run)."""
    out = set(_load(*_key())[0])
    try:
        files = sorted((store().root / "eq").glob("*.csv"))
        if files:
            out |= _synced_symbols(str(files[-1]), files[-1].stat().st_mtime)
    except Exception:
        pass
    return out


_STORE = None


def store():
    """One shared NSEStore (official NSE files synced by Market Notch itself, see market.py)."""
    global _STORE
    if _STORE is None:
        from ..market import NSEStore
        _STORE = NSEStore()
    return _STORE


def is_index(symbol: Optional[str]) -> bool:
    """NIFTY, BANKNIFTY, FINNIFTY ... (aliases in market.INDEX_ALIASES)."""
    if not symbol:
        return False
    from ..market import INDEX_ALIASES
    return symbol.upper().replace(" ", "") in INDEX_ALIASES


def _store_session(symbol: str) -> Optional[dict]:
    """The latest session in Market Notch's own synced files (indices: also the seed index history)."""
    try:
        st = store()
        if is_index(symbol):
            d = st.daily(symbol)
        else:
            rows: dict = {}
            st._own_rows("eq", symbol.upper(), rows)          # only the small daily files, not the 57 MB seed
            d = [rows[k] for k in sorted(rows)]
    except Exception:
        return None
    if not d:
        return None
    last = d[-1]
    out = {"date": last["date"], "open": last["o"], "high": last["h"], "low": last["l"], "close": last["c"]}
    if len(d) > 1:
        out["prev_close"] = d[-2]["c"]
    return out


def eod_session(symbol: Optional[str]) -> Optional[dict]:
    """The latest NSE session's official open, high, low and close for a stock or index, or None.
    The newer of the seed folder (Portfolio Intelligence AI) and Market Notch's own daily sync is used."""
    if not symbol:
        return None
    a = _load(*_key())[2].get(symbol.upper())
    b = _store_session(symbol)
    if a and b:
        return b if b["date"] > a["date"] else a
    return a or b


def eod_close(symbol: Optional[str]) -> Optional[tuple[str, float]]:
    if not symbol:
        return None
    s = eod_session(symbol)
    if s:
        return s["date"], s["close"]
    return _load(*_key())[1].get(symbol.upper())


@lru_cache(maxsize=2)
def _actions(d: str, mtime: float) -> dict:
    out: dict = {}
    try:
        with open(Path(d) / "corporate_actions.csv", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    out.setdefault(r["symbol"].upper(), []).append(
                        {"ex_date": r["ex_date"], "factor": float(r["factor"]), "kind": r.get("kind") or "split or bonus"})
                except (KeyError, ValueError, AttributeError):
                    continue
    except OSError:
        pass
    return out


def actions(symbol: Optional[str]) -> list[dict]:
    """Splits and bonuses found in the NSE closes (corporate_actions.csv, written by the NSE sync: a one-day jump
    that matches a whole ratio). [{"ex_date", "factor", "kind"}], oldest first; [] when none."""
    if not symbol:
        return []
    d = data_dir()
    try:
        mt = (d / "corporate_actions.csv").stat().st_mtime
    except OSError:
        return []
    return sorted(_actions(str(d), mt).get(symbol.upper(), []), key=lambda a: a["ex_date"])


def cross_check(symbol: Optional[str], chart_close: Optional[float], error_rs: float,
                timeframe_min: Optional[float]) -> dict:
    """Compare the chart's last close with the latest NSE session close. Intraday charts are expected to differ
    while the market is open, so a difference is reported, not treated as an error."""
    ref = eod_close(symbol)
    if ref is None or chart_close is None:
        return {"status": "unavailable", "text": "No NSE end-of-day data for this symbol"}
    day, close = ref
    diff = chart_close - close
    pct = diff / close * 100
    tol = max(2 * error_rs, close * 0.002)
    if abs(diff) <= tol:
        st, txt = "match", f"Matches NSE close {close:,.2f} ({day})"
    else:
        note = (" (normal for intraday candles: NSE's official close is a 30-minute weighted average)"
                if timeframe_min and timeframe_min < 1440 else " (check the symbol, date or price adjustment)")
        st, txt = "differs", f"NSE close {close:,.2f} on {day}: chart {pct:+.2f}%{note}"
    return {"status": st, "text": txt, "nse_close": close, "nse_date": day, "diff_pct": round(pct, 3)}

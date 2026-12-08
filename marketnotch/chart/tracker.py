"""Honest accuracy tracking: log readings, check later what price actually did, report the measured hit rate.

- A reading is logged when the bias changes, or at most every `every_s` seconds per symbol and timeframe.
- After a horizon of 10 candles of its timeframe (60 min if unknown; at least 10 min, at most 3 days), the first
  later reading of the same symbol and timeframe gives the outcome price. Prices are those measured on screen.
- Move threshold = max(2 × reading error, 0.25 × ATR). Bullish is a hit if price rose by more than the threshold,
  a miss if it fell by more, otherwise "flat". Bearish is the mirror. Neutral is a hit if price stayed within the
  threshold. Flats are not counted as hits or misses.
- The hit rate is shown only from 20 decided directional readings up. Below that it says "not measured yet".
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Optional

MIN_N = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY, ts REAL, symbol TEXT, timeframe_min REAL, bias TEXT, confidence INTEGER,
  price REAL, error_rs REAL, atr REAL, horizon_s REAL,
  outcome TEXT, outcome_price REAL, outcome_ts REAL
);
CREATE INDEX IF NOT EXISTS ix_sym ON readings(symbol, timeframe_min, ts);
"""


def horizon_s(tf_min: Optional[float]) -> float:
    m = 10 * tf_min if tf_min else 60
    return max(600.0, min(3 * 86400.0, m * 60))


class Tracker:
    def __init__(self, path: Path, every_s: float = 300):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.every_s = every_s
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.executescript(SCHEMA)

    def log(self, r: dict, now: Optional[float] = None) -> bool:
        if r.get("status") != "ok":
            return False
        now = _when(now, r)
        m = r["meta"]
        sym = m.get("symbol") or "?"
        tf = m.get("timeframe_min")
        b = (r.get("structure") or {}).get("call") or r["bias"]["bias"]
        row = self.db.execute("SELECT ts, bias FROM readings WHERE symbol=? AND timeframe_min IS ? ORDER BY ts DESC LIMIT 1",
                              (sym, tf)).fetchone()
        if row and row[1] == b and now - row[0] < self.every_s:
            return False
        self.db.execute("INSERT INTO readings(ts, symbol, timeframe_min, bias, confidence, price, error_rs, atr, horizon_s)"
                        " VALUES (?,?,?,?,?,?,?,?,?)",
                        (now, sym, tf, b, r["bias"]["confidence"], r["last_close"], r["calibration"]["error_rs"],
                         r.get("atr"), horizon_s(tf)))
        self.db.commit()
        return True

    def observe(self, r: dict, now: Optional[float] = None) -> int:
        """Use a new reading's price as the outcome for older readings whose horizon has passed."""
        if r.get("status") != "ok":
            return 0
        now = _when(now, r)
        m = r["meta"]
        sym, tf, price = m.get("symbol") or "?", m.get("timeframe_min"), r["last_close"]
        rows = self.db.execute("SELECT id, ts, bias, price, error_rs, atr, horizon_s FROM readings WHERE symbol=? "
                               "AND timeframe_min IS ? AND outcome IS NULL AND ts + horizon_s <= ?", (sym, tf, now)).fetchall()
        n = 0
        for rid, ts, bias, p0, err, a, hz in rows:
            if now > ts + 3 * hz:           # too late to be a fair check
                self.db.execute("UPDATE readings SET outcome='expired' WHERE id=?", (rid,))
                continue
            outcome = judge(bias, p0, price, max(2 * (err or 0), 0.25 * (a or 0)))
            self.db.execute("UPDATE readings SET outcome=?, outcome_price=?, outcome_ts=? WHERE id=?",
                            (outcome, price, now, rid))
            n += 1
        self.db.commit()
        return n

    def summary(self, symbol: Optional[str] = None) -> dict:
        q = "SELECT bias, outcome, COUNT(*) FROM readings WHERE outcome IN ('hit','miss','flat')"
        args: tuple = ()
        if symbol:
            q += " AND symbol=?"
            args = (symbol,)
        q += " GROUP BY bias, outcome"
        cnt: dict = {}
        for b, o, c in self.db.execute(q, args):
            cnt.setdefault(b, {})[o] = c
        hits = sum(cnt.get(b, {}).get("hit", 0) for b in ("bullish", "bearish"))
        miss = sum(cnt.get(b, {}).get("miss", 0) for b in ("bullish", "bearish"))
        flat = sum(cnt.get(b, {}).get("flat", 0) for b in ("bullish", "bearish"))
        logged = self.db.execute("SELECT COUNT(*) FROM readings" + (" WHERE symbol=?" if symbol else ""), args).fetchone()[0]
        decided = hits + miss
        out = {"logged": logged, "decided": decided, "hits": hits, "misses": miss, "flat": flat,
               "neutral_hits": cnt.get("neutral", {}).get("hit", 0), "neutral_misses": cnt.get("neutral", {}).get("miss", 0)}
        if decided >= MIN_N:
            out["hit_rate"] = round(hits / decided * 100, 1)
            out["text"] = f"Measured hit rate {out['hit_rate']}% on {decided} directional calls"
        else:
            out["hit_rate"] = None
            out["text"] = f"Not measured yet: {decided} of {MIN_N} checked calls"
        return out


def _when(now: Optional[float], r: dict) -> float:
    if now is not None:
        return now
    t = r.get("time")
    return float(t) if t is not None else time.time()


def judge(bias: str, p0: float, p1: float, thr: float) -> str:
    mv = p1 - p0
    if bias == "bullish":
        return "hit" if mv > thr else "miss" if mv < -thr else "flat"
    if bias == "bearish":
        return "hit" if mv < -thr else "miss" if mv > thr else "flat"
    return "hit" if abs(mv) <= thr else "miss"

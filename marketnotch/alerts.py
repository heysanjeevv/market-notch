"""Price alerts the user sets with one tap in the notch ("alert me at support ₹1,335").

An alert belongs to a symbol (any timeframe). Its direction is set when it is made: below the price then it waits
for price to come down to it, above for price to go up to it. Prices are the chart's own last close as read from
the screen (the same number the notch shows), so an alert can only fire while that chart is on screen.
It fires when two readings in a row are at or past the level, so a single misread cannot set it off; then it is
removed. It also fires from the official NSE end-of-day close when a session that ended after the alert was set
closed at or past the level (check_eod), so it works without the chart on screen. Nothing is ever traded. Kept in
alerts.json (symbol, price, label, times).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

MAX_ALERTS = 30
FAR = 0.30          # a price this far from where the alert was set is another instrument with the same name


def _other_instrument(a: dict, price: float) -> bool:
    """True when price is over 30% from the price the alert was set at: most likely a different chart that was
    given the same symbol (a symbol read from a browser tab), or a split. Such readings never fire an alert."""
    ref = a.get("made_at")
    return bool(ref and price and abs(price / ref - 1) > FAR)


class Alerts:
    def __init__(self, path: Optional[Path] = None):
        self.path = path
        self.items: list[dict] = []
        self._pending: set[int] = set()          # ids that were past their level on the last reading
        if path:
            try:
                self.items = [a for a in json.loads(path.read_text()) if a.get("symbol") and a.get("price")]
            except (OSError, ValueError, TypeError, AttributeError):
                self.items = []

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.items))
        except OSError:
            pass

    def add(self, symbol: str, price: float, last: float, label: str = "", now: Optional[float] = None) -> Optional[dict]:
        """A new alert, or None (no symbol, price equals last, or a duplicate within 0.1%)."""
        if not symbol or not price or not last or price == last:
            return None
        s = symbol.upper()
        if any(a["symbol"] == s and abs(a["price"] / price - 1) < 0.001 for a in self.items):
            return None
        t = now if now is not None else time.time()
        a = {"id": int(t * 1000) % 10 ** 12 + len(self.items), "symbol": s, "price": float(price),
             "dir": "down" if price < last else "up", "label": label, "made": t, "made_at": float(last)}
        self.items = (self.items + [a])[-MAX_ALERTS:]
        self._save()
        return a

    def remove(self, alert_id: int) -> None:
        self.items = [a for a in self.items if a["id"] != alert_id]
        self._pending.discard(alert_id)
        self._save()

    def of(self, symbol: Optional[str]) -> list[dict]:
        s = (symbol or "").upper()
        return [a for a in self.items if a["symbol"] == s]

    def check(self, symbol: Optional[str], last: Optional[float]) -> list[dict]:
        """Alerts of this symbol that fired on this reading (second reading in a row past the level). They are
        removed. Call once per new reading. A price over 30% from where the alert was set is ignored."""
        if not symbol or not last:
            return []
        fired = []
        for a in self.of(symbol):
            if _other_instrument(a, last):
                continue
            past = last <= a["price"] if a["dir"] == "down" else last >= a["price"]
            if not past:
                self._pending.discard(a["id"])
            elif a["id"] in self._pending:
                fired.append(a)
            else:
                self._pending.add(a["id"])
        for a in fired:
            self.remove(a["id"])
        return fired

    def check_eod(self, close_of) -> list[tuple[dict, str, float]]:
        """Alerts whose symbol closed at or past the level in an NSE session that ended after the alert was made.
        close_of(symbol) -> (date "YYYY-MM-DD", close) or None. Returns [(alert, date, close)]; they are removed."""
        from datetime import datetime, timedelta, timezone
        ist = timezone(timedelta(hours=5, minutes=30))
        fired = []
        for a in list(self.items):
            ref = close_of(a["symbol"])
            if not ref:
                continue
            day, close = ref
            if _other_instrument(a, close):
                continue
            made = datetime.fromtimestamp(a["made"], ist)
            # the session's close is final at 15:30 IST; it must be after the alert was set
            try:
                end = datetime.fromisoformat(day).replace(hour=15, minute=30, tzinfo=ist)
            except ValueError:
                continue
            if end <= made:
                continue
            if (close <= a["price"]) if a["dir"] == "down" else (close >= a["price"]):
                fired.append((a, day, close))
        for a, _, _ in fired:
            self.remove(a["id"])
        return fired

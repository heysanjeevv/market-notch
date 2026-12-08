"""NSE trading hours at a glance: open / pre-open / closed and how long until that changes.

Usual equity hours (IST, Monday to Friday): pre-open 09:00–09:15, trading 09:15–15:30. NSE holidays are not
known here, so on a holiday this still shows the usual hours; the text says "usual hours" to be clear about it.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

PRE = time(9, 0)
OPEN = time(9, 15)
CLOSE = time(15, 30)
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _dur(td: timedelta) -> str:
    m = int(td.total_seconds() // 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def clock(now: datetime) -> dict:
    """now: IST time. {"state": "open" | "pre-open" | "closed", "text", "short" (for the closed notch)}."""
    t, wd = now.time(), now.weekday()
    if wd < 5 and OPEN <= t < CLOSE:
        end = datetime.combine(now.date(), CLOSE)
        return {"state": "open", "text": f"NSE open · closes in {_dur(end - now)} (usual hours)",
                "short": f"NSE open · {_dur(end - now)} left"}
    if wd < 5 and PRE <= t < OPEN:
        start = datetime.combine(now.date(), OPEN)
        return {"state": "pre-open", "text": f"NSE pre-open · trading starts in {_dur(start - now)}",
                "short": f"NSE pre-open · {_dur(start - now)}"}
    d = now.date() if (wd < 5 and t < PRE) else now.date() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    start = datetime.combine(d, OPEN)
    when = "today" if d == now.date() else "tomorrow" if d == now.date() + timedelta(days=1) else DAYS[d.weekday()]
    return {"state": "closed", "text": f"NSE closed · opens {when} 09:15, in {_dur(start - now)} (usual hours)",
            "short": f"NSE opens in {_dur(start - now)}"}

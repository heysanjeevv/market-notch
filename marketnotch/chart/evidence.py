"""What the NSE history test measured, so the notch can say how much a level is worth.

Source: tools/backtest_smc.py on 473 Nifty 500 stocks, official NSE daily prices 2025-11-28 .. 2026-12-04,
a 120-candle chart shown every 5 days, outcome over the next 10 candles. "Held" = price came to the level, then
closed at least 0.5 ATR back away from it without closing through it. Baseline = random bands of the same height
and distance (tools/backtest_matched.py); the first baseline, a 0.6 ATR band, flattered thick levels. One year of one market (mostly falling): a guide, not a promise.
Re-run the tool to refresh these numbers.
"""
from __future__ import annotations

TESTED = "NSE Nifty 500, Dec 2025 – Dec 2026"
RANDOM_HELD = 38          # % for a random band 0.6 ATR tall (the old, fixed-size baseline)

# kind -> (grade, % held in the test) as first measured against that fixed baseline. Kept for reference and as a
# fallback when a level's size and distance are not known: see MATCHED below, which replaced these grades.
LEVELS = {
    "Zone5": ("Fair", 50),       # institutional zone with 5+ reactions
    "Zone2": ("Fair", 47),       # institutional zone with 2-4 reactions
    "OB": ("Fair", 44),          # order block from a main break
    "Zone1": ("Fair", 46),       # institutional zone touched once (small sample)
    "OBm": ("Fair", 43),         # minor order block
    "Breaker": ("Fair", 46),     # a broken OB that flipped sides
    "FVG": ("Weak", 36),         # fair value gap
}

# tools/backtest_matched.py: a thick band holds more often just by being thick. Against random bands of the SAME
# height and distance from price, no level type beat random: whole year (held / matched random) institutional
# zones 48.3 / 46.9, order blocks 45.1 / 44.4, breakers 45.6 / 44.4, FVGs 39.4 / 39.2; the small edges changed
# sign between the two halves of the year. So a level's chance of holding is read from its size and distance:
# CHANCE[(height bin, gap bin)] = % of random bands of that size and gap from price that held (n >= 403 a cell).
MATCHED = {"zone": (48.3, 46.9), "ob": (45.1, 44.4), "breaker": (45.6, 44.4), "fvg": (39.4, 39.2)}
H_BINS = (0.2, 0.4, 0.6, 0.9, 1.3, 2.0, 3.0)     # band height in ATR
D_BINS = (0.0, 0.5, 1.0, 2.0, 3.0)               # gap between price and the band's near edge, in ATR
CHANCE = {(0, 0): 27, (0, 1): 28, (0, 2): 32, (0, 3): 30, (1, 0): 35, (1, 1): 33, (1, 2): 36, (1, 3): 35,
          (2, 0): 40, (2, 1): 42, (2, 2): 43, (2, 3): 39, (3, 0): 48, (3, 1): 48, (3, 2): 45, (3, 3): 42,
          (4, 0): 54, (4, 1): 52, (4, 2): 49, (4, 3): 46, (5, 0): 58, (5, 1): 57, (5, 2): 52, (5, 3): 45}
TYPE_NOTE = ("Level names (zone, order block, breaker, FVG) did no better than random bands of the same size in "
             "the test: the % comes from size and distance.")


def _bin(edges, v: float) -> int:
    i = 0
    while i < len(edges) - 2 and v >= edges[i + 1]:
        i += 1
    return i


def chance(z: dict, last: float | None, atr: float | None) -> int | None:
    """% of random bands with this level's height and gap from price that held in the test (sizes and gaps
    beyond the table use its last row / column). None without a price or ATR."""
    if not last or not atr or atr <= 0 or z.get("top") is None or z.get("bottom") is None:
        return None
    h = (z["top"] - z["bottom"]) / atr
    gap = 0.0 if z["bottom"] <= last <= z["top"] else min(abs(last - z["top"]), abs(last - z["bottom"])) / atr
    return CHANCE.get((_bin(H_BINS, h), _bin(D_BINS, gap)))


def word_for(pct: int | None) -> str:
    return ("Fair" if pct is None else "Strong" if pct >= 52 else "Good" if pct >= 45 else "Fair" if pct >= 38
            else "Weak")

# with a support below and a resistance above: how often the nearer one was touched first (n=2,133). Expected
# from distance alone, so it says which level to watch first, not where price goes. The side with more room did
# not predict direction (more room up -> up 41.3% vs 40.7% base).
NEARER_FIRST = 71

# likely range (cone.py), 70% band from the last 120 candles: share of times the close 5 / 10 candles later was
# inside it (n=11,292). 90% band: 90% / 88%.
CONE_LEVEL = 0.7
CONE_WINDOW = 120
CONE_INSIDE = 72
# by the notch's own calm / wild measure (ATR(14) vs its 60-candle median, <= 0.75 / >= 1.3), tools/backtest_squeeze.py:
# calm stretches were followed by smaller moves (no "squeeze" breakout), wild ones by bigger moves, in both halves
CONE_CALM = 82
CONE_WILD = 62

# opening gaps (tools/backtest_gaps.py, n=65,000): (low %, high %) -> (filled the same day %, if not: filled in the
# next 5 sessions %). Filled = price traded back to the previous close.
GAP_FILL = {
    "up": {(0.3, 0.7): (81, 67), (0.7, 1.5): (64, 63), (1.5, 3.0): (40, 49), (3.0, 100.0): (18, 34)},
    "down": {(0.3, 0.7): (73, 63), (0.7, 1.5): (58, 65), (1.5, 3.0): (39, 64), (3.0, 100.0): (26, 44)},
}

# time since price last traded in a level (tools/backtest_freshness.py): stale levels (over 60 candles) held a bit
# less, measured against the fixed baseline; shown as a fact only
STALE_AFTER = 60

# a level more than 2 typical candles away is marked "far" (its chance already counts the distance)
FAR_ATR = 2.0

# rules that described the past but did not beat the baseline over the next 10 candles
NO_EDGE = ("Bullish / bearish structure calls, premium / discount and 20-candle breakouts did not predict the next "
           "10 candles better than chance in the test, and level types did no better than random bands of the same size "
           "and distance. They describe what happened.")


def level_key(z: dict) -> str:
    k = z.get("kind")
    if k == "Zone":
        n = z.get("reactions") or 0
        return "Zone5" if n >= 5 else "Zone2" if n >= 2 else "Zone1"
    if k == "OB":
        return "OBm" if z.get("scope") == "internal" else "OB"
    return k or "FVG"


def grade(z: dict, last: float | None = None, atr: float | None = None) -> tuple[str, int | None]:
    """(word, % held). With price and ATR: from the level's size and distance (CHANCE), the measure that held up.
    Without: the type's raw rate from the first test (LEVELS)."""
    p = chance(z, last, atr)
    if p is not None:
        return word_for(p), p
    return LEVELS.get(level_key(z), ("Fair", None))

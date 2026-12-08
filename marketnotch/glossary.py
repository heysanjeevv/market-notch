"""Plain definitions of the words the notch uses, for people who do not read charts. Static text, no numbers
except the tested hold rates from chart/evidence.py."""
from __future__ import annotations

from .chart.evidence import CHANCE, MATCHED


def terms() -> list[tuple[str, str]]:
    lo, hi = min(CHANCE.values()), max(CHANCE.values())
    zh, zr = MATCHED["zone"]
    return [
        ("Support / resistance", "A price area below (support) or above (resistance) where the market turned before. "
                                 "Price often pauses or turns there again; it can also break through."),
        ("Held X%", f"How often price came to a band like this, then turned away without closing through it, in "
                    f"the NSE test. It depends on the band's size and distance: thin bands held {lo}%, thick bands "
                    f"near price {hi}%. The level's type did not change it."),
        ("Institutional zone", f"A band where price turned several times. It held {zh:.0f}% of the time in the test, "
                               f"but random bands of the same size and distance held {zr:.0f}%: no proven edge."),
        ("Order block (OB)", "The last candle against the move before a strong break. Same as random bands of its "
                             "size in the test."),
        ("Breaker", "An order block that price broke through; traders expect it to flip sides. Same as random bands "
                    "of its size in the test."),
        ("Fair value gap (FVG)", "A gap left by a fast move. Popular, but usually thin, so it holds less often, and "
                                 "no better than a random band of its size."),
        ("BOS / CHoCH", "Break of structure (the trend continues past its last high or low) / change of character "
                        "(the first break the other way). They describe the past; they did not predict the next "
                        "candles in the test."),
        ("Pullback", "A short move against the main trend, inside it."),
        ("Likely range", "Where price has usually been after the next 10 candles, from this chart's own moves. "
                         "It says how far, never which way."),
        ("Trend changes at", "The price where the current up or down trend would be broken: a close beyond the last "
                             "swing low (uptrend) or high (downtrend)."),
    ]

# Market Notch: methodology

Every number comes from fixed rules in Python (`marketnotch/chart/`). AI is never used to read the chart, size
anything or set a level. Text read off the screen (OCR) is treated as untrusted data.

> Rule-based reading of what is on screen. Not investment advice. Nothing is ever traded.

## 1. Reading the chart

| Step | Rule | Code |
|---|---|---|
| Capture | Only the chart window, at Retina resolution (Quartz). Unchanged frames are skipped by fingerprint. A changed frame must be identical twice, 0.3 s apart, before it is read, so a half-drawn frame is never used. | `app/capture.py`, `app/engine.py` |
| Text | Apple Vision OCR on the device (accurate mode, no language correction). Captures at least 2000 px wide (Retina) are read at half size: on real charts the same symbol, timeframe, axis labels and price, about 1.4–3× faster. Smaller captures are read at full size, where half size loses text. | `ocr.recognize_array` |
| Price axis | Numeric labels in a column at the right or left edge are fitted with RANSAC (linear or log scale), so a misread label is outvoted. Each label is snapped to its grid line. At least 3 labels and a residual of at most 3 px count as "calibrated". | `chart/axis.py` |
| Plot area | Between the axis labels plus one label step, tightened to toolbar or time-axis separator lines and to the plot/axis border. | `chart/axis.py`, `chart/pipeline.py` |
| Candles | Up and down colours by hue, refined to the actual palette. Text boxes, thin horizontal lines (solid or dotted price lines) and volume bars are removed. Columns are grouped into candles; body rows are those at least 60% of the widest row. | `chart/extract.py` |
| Zoomed out | When candles touch (no gap between them), groups wider than one candle are split by the chart's own candle width. Solid bars with no visible wick are marked "body not visible": open/close are then the bar's ends and confidence is capped at 50, with a "zoom in" note. | `chart/extract.py` |
| Junk | Blobs much wider than a candle are dropped (buttons, banners). Blobs far from the price path on both sides are dropped (button borders, toolbar icons, dividend markers, toasts). The filter repeats until stable. | `chart/extract.py` |
| Is it a chart? | Enough candles, both colours, consistent width, regular spacing, and neighbouring candles overlapping in price (noise and UI blocks fail this). | `chart_likeness` |
| Prices | Pixel row → price through the axis fit. High = top edge of the first row, low = bottom edge of the last row. Precision is shown as ₹ per pixel. | `to_ohlc` |
| Zoomed out | More than 250 candles on screen, or most bodies not visible: the chart is read like a price line. Neighbouring candles are merged into about 160 bars (open of the first, close of the last, highest high, lowest low), like a higher timeframe, and the SMC structure rules and order blocks run on those bars. FVGs are not reported: a gap between merged bars is not a real fair value gap (a live 15m gold chart showed a bogus FVG of 190 points). Institutional zones keep the candle-by-candle reading. | `pipeline.read_mode`, `merge_bars` |
| Line charts | When no candles are found but the price axis reads well, the coloured line that crosses most of the plot is taken as the price (the run nearest the previous column, the line's centre). It is grouped into about 200 bars. A line has no wicks, so no FVGs and no candlestick patterns are reported. Measured on real NSE closes: within about 6 px (₹2 on ₹1,340). | `extract.find_line` |
| Candle colour | Among the frequent colours of the up (green/teal) or down (red) hue, only colours spread over at least half as many 16-px columns as the most widespread one count, so a logo or button of the same hue inside the plot (an ad) cannot be taken for the candles. Of those, the one farthest from the background is the solid candle colour. | `_refine` |
| Steep runs | On dense charts (candles at most 4 px wide) where most candles have gaps, a run of same-colour candles that touch (each a step higher or lower) is split back into candles instead of being dropped as a wide block. A flat block (same top and bottom in every column) stays whole and is dropped. | `_split_touching` |
| Junk near the plot | Thin pieces between candles (moving-average lines, event markers) and a group cut off at either edge (badges, icons) are dropped: a small group, or one that also sits far above or below where the candles at the cut are (more than 8 candle heights), however many pieces it broke into. | `_drop_slivers`, `_drop_edge_clusters` |
| Last price tag | The platform's own price tag on the axis (a coloured box with the last price) is read and used as the exact last close, but only if it is on the axis side, within 12 px of the measured close, within 1% of its value, and on a saturated colour. Otherwise the measured close stays. | `axis.last_price_tag` |
| Symbol / timeframe | From the chart header ("Name · 15 · NSE"). A header naming an exchange beats toolbar text. Then the window title, then a lone toolbar token ("15m", "1D"). NSE index names map to symbols (Nifty 50 Index → NIFTY). | `axis.read_meta` |

## 2. Market structure

Two levels, as in standard SMC tools:

- **Main (swing) structure:** swings with k = n ÷ 20 candles on each side, between 5 and 15 (n = bars on
  screen). The market-structure call (the notch headline) comes from this level.
- **Minor (internal) structure:** swings with k = 2. Its breaks show pullbacks inside the main trend. They are
  drawn thin and dashed ("minor CHoCH"), and the notch says "pullback", but they do not flip the call.

Definitions for both levels:

- **Swing high:** a candle whose high is strictly above the highs of the k candles before it and at least the highs
  of the k after it. A swing low is the mirror. A swing is confirmed only k candles later.
- **HH / LH:** a swing high above / not above the previous one. **HL / LL:** a swing low above / not above the
  previous one.
- **BOS (break of structure):** a candle **closes** beyond the most recent unbroken swing in the trend's direction.
  The first break also sets the trend.
- **CHoCH (change of character):** the first close beyond the most recent swing **against** the trend. It flips
  the trend.
- A wick beyond a swing without a close is not a break.
- **Structure call (the notch headline):** bullish after a bullish main BOS/CHoCH, bearish after a bearish one.
  Before any main break, the minor structure decides and the notch says "small swings only". Neutral before any
  break.

## 3. Smart Money Concept (SMC)

- **Order block (OB):** the last opposite-colour candle at or before the extreme of the leg that broke structure,
  searched back at most 10 candles. Its zone is that candle's low to high. OBs from main breaks are "Bull OB" /
  "Bear OB"; OBs from minor breaks are labelled "minor".
  - "mitigated" once price trades back into it.
  - "invalidated" once a candle closes beyond its far side.
- **Breaker block:** an invalidated OB flips role. A failed bullish OB becomes a bearish breaker, and the reverse.
  - "retested" once price trades back into it.
  - "invalidated" once a candle closes beyond its other side.
- **Fair value gap (FVG):** three candles A, B, C with low(C) > high(A) (bullish) or high(C) < low(A) (bearish).
  Gaps smaller than max(2.5 px, 0.05 ATR) are ignored. Overlapping same-direction gaps on back-to-back candles
  (one impulse) are merged into one.
  - "partial" once price trades into it.
  - "filled" once price trades through it.
- **Liquidity:** equal highs (EQH) or equal lows (EQL) are two or more swing highs (lows) within
  max(0.15 ATR, 2 px).
  - "swept" when a candle trades beyond the level and closes back inside.
  - "taken" when a candle closes beyond it.
  - The notch draws only the nearest resting pool on each side, plus sweeps among the last 30 candles.
- **Premium / discount:** the dealing range is the leg that made the last main break: for a bullish break, from
  the lowest low between the broken swing and the break (where the move started) to the highest high since; for a
  bearish break the mirror. Before any main break, the latest minor swing high and low. Above its 50% level is
  premium, below is discount.
- **What is drawn:** per direction, the zones nearest to price on their own side (bullish zones at or below price,
  bearish at or above): up to 2 main OBs, 1 minor OB, 1 breaker and 2 FVGs, and only within 30% of the price range
  on screen. Used-up zones (filled, mitigated, invalidated) are not drawn. The last 3 main breaks are drawn bold,
  and minor breaks after the last main break thin and dashed.
- **SMC checklist (a description, never a trade):**
  - Long side (bullish structure):
    1. structure bullish
    2. price in discount
    3. price at a bullish OB, FVG or breaker
    4. sell-side liquidity (EQL) swept
  - Short side: the mirror.
  - The notch shows how many of the 4 hold.

## 4. Patterns

Found with fixed rules on the main swings (`chart/patterns.py`); tolerances are in ATR of the latest bar. A
pattern is "forming" until price closes beyond its trigger line, then "confirmed" (triangles: "broke up" / "broke
down"). Only patterns ending in the latest 40% of the chart are shown.

| Pattern | Rule |
|---|---|
| Double top / bottom | The last two swing highs (lows) within 0.6 ATR, with a swing low (high) at least 2 ATR away between them. Trigger: that middle swing (neckline). |
| Head and shoulders (and inverse) | Three swing highs (lows); the head at least 1 ATR beyond both shoulders, the shoulders within 1.2 ATR of each other. Neckline: through the two swings between them. |
| Triangles and wedges | Lines fitted through the last 3 swing highs and the last 3 swing lows; every point within 0.6 ATR of its line; the lines converge (end gap at most 75% of start gap). Flat = under 0.15 ATR per 10 bars. Ascending: flat highs, rising lows. Descending: falling highs, flat lows. Symmetrical: falling highs, rising lows. Rising wedge: both rising, lows faster. Falling wedge: both falling, highs faster. |
| Candlestick (last candles) | Bullish / bearish engulfing; hammer / shooting star (one wick at least 2× the body, the other at most 15% of the range); doji (body at most 10% of the range); morning / evening star. Only when candle bodies are visible, never on a line chart or a zoomed-out reading. |

A pattern is a description of shape, not a forecast.

## 5. Tested on NSE history: what is worth trusting

`tools/backtest_smc.py` shows a 120-candle chart of each of 473 Nifty 500 stocks every 5 days (official NSE daily
prices, Dec 2025 – Dec 2026; stocks with a split-sized jump skipped), reads it with these exact rules, and checks
the next 10 (and 20) candles. A level "held" when price came to it and then closed at least 0.5 ATR back away
without closing through it. The first baseline was a random band 0.6 ATR tall at 0.3–3 ATR from price.

**Correction (matched baseline, `tools/backtest_matched.py`).** A thick band holds more often just by being thick:
random bands 0.2–0.4 ATR tall held 27–32%, bands 2–3 ATR tall near price 57–58%. Real levels are mostly thick, so
the fixed 0.6 ATR baseline flattered them. Against random bands of the same height and the same gap from price
(each level compared with the random rate of its own height × gap cell, n ≥ 403 per cell), whole year, held /
matched random: institutional zones 48.3% / 46.9%, order blocks 45.1% / 44.4%, breakers 45.6% / 44.4%, FVGs 39.4% /
39.2%. First half: −1.7, −1.0, −1.1, 0.0 points; second half: +1.3, −0.1, +0.8, −0.8. **No level type beat random
bands of its size.** The notch therefore grades a level by its size and distance only (`evidence.CHANCE`: Strong
≥ 52%, Good 45–51%, Fair 38–44%, Weak below 38%), shows "held X% for its size and distance", and says that the type
labels added nothing proven. The rows below compare with the old fixed baseline; read their "vs random" columns
with this in mind (the comparisons within a type, such as fresh vs stale, still stand as measured).

| Rule | Result (10 candles) | Baseline | Verdict |
|---|---|---|---|
| Institutional zone, 5+ reactions | held 50% | 38% (matched: 47%) | no edge once matched for size |
| Institutional zone, 2–4 reactions | 47% | 38% | see the correction above |
| Institutional zone, 1 reaction | 46% (small sample) | 38% | Fair |
| Order block (main / minor) | 44% / 43% | 38% (matched: 44%) | no edge once matched for size |
| Breaker (an order block that was broken and flipped sides) | 46% | 38% (matched: 44%) | no edge once matched for size |
| Level already touched once, second visit (OB / breaker) | 45–47% | 38% | still holds: kept on the ladder |
| More room up than down (or the reverse) → direction | up 41.3% vs 40.7% base | | no edge: not used as a signal |
| Nearer of support / resistance touched first | 71% (n=2,133) | about what distance alone gives | "watch first" only |
| Inside a level → leaves through the top | 41.6% vs 40.7% base | | no edge |
| Reversal candle (engulfing, star, hammer) while price is at a level | held 69% vs 57% without (n≈22,000, every candle) | same candle at a made-up band: 73% vs 58% | the level adds nothing beyond the candle, and part of it is how the test measures: not used as a signal |
| Level touched on heavy volume (1.5× its 20-day average) | held 63.7% vs 61.8% normal, 61.6% light (n≈26,000) | made-up band: 60.0% heavy vs 56.8% normal | heavy volume helps any band about as much: not used. Real levels beat made-up bands by about 5 points at every volume (`tools/backtest_volume.py`) |
| Previous week's / month's high and low as levels | held 35–39% (n≈154,000) | random band 37.5% | no edge: not drawn (`tools/backtest_periods.py`) |
| Time since price last traded in the level | 1–60 candles: zones 47–49%, OBs / breakers 45–46%; over 60: 45% / 42% | 38% | stale levels hold a bit less: the notch says "last touched N candles ago" and notes it over 60 (`tools/backtest_freshness.py`) |
| Distance from price when shown | within 1 ATR: zones 50%, OBs / breakers 47%; 2–3 ATR: 44% / 40% | random 37–38% at every distance | near levels carry most of the edge: a level over 2 typical candles away is marked "far" with its rate (`tools/backtest_distance.py`) |
| Calm stretch ("squeeze") → bigger move next | after calm: 82% inside the 70% range, moves 4.2%; after wild: 62%, moves 6.0% | normal: 70%, 5.0% | the opposite of the squeeze idea, in both halves: calm is followed by calm. The range line says so (`tools/backtest_squeeze.py`) |
| Price rushing toward a level (2+ ATR in 5 candles) → it breaks | held: zones 50.1% fast vs 48.3% slow, OBs / breakers 45.3% vs 45.5% | random band: 42.0% fast vs 37.6% slow (any band bounces more after a big move) | no difference: not used (`tools/backtest_approach.py`) |
| Round-number prices (₹1,300, ₹1,400; or the 50s) as levels | held 37.3% / 36.9% (n≈25,000) | same band moved off the round price, same distance: 37.9% / 38.4% | no edge: not drawn (`tools/backtest_round.py`) |
| Order block inside an institutional zone | 44% vs 41% outside | | small edge |
| Order block with an FVG after it ("valid OB") | 44% vs 43% without | | no difference: not used |
| Fair value gap as support / resistance | 36% | 38% | Weak: drawn, rated lowest |
| Size of the move away from a zone | no difference | | not used |
| Support in an uptrend / resistance in a downtrend | no better than against the trend | | not used |
| Bullish / bearish structure call, next 10 or 20 candles | same as the base rate | | a description, not a forecast |
| Premium / discount, 20-candle breakouts | no edge | | description only |
| Equal highs swept in a main downtrend → fall | 52% vs 49% base (small sample) | | weak, not used |

**Stable within the year** (`tools/backtest_halves.py`): first half / second half: institutional zones 47.1% /
49.5%, order blocks 44.1% / 43.4%, breakers 45.7% / 46.7%, FVGs 37.0% / 34.5%, random bands 39.7% / 36.3%. The
levels beat random in both halves; FVGs did not in either.

One year of one mostly falling market: a guide, not a promise. The grades and percentages the notch shows come
from this table (`chart/evidence.py`); re-run the tool to refresh them.

## 6. The chart in plain words

`chart/plain.py` turns the reading into short sentences for someone who does not read charts:

- **Trend:** uptrend / downtrend / no clear trend (main structure), and whether price is pulling back.
- **Levels:** the tested level price is inside, the nearest support below and resistance above (institutional
  zones, order blocks, breakers; FVGs only when nothing else is near), with the distance in % and the grade and
  hold rate from section 5.
- **What would change the picture:** the latest confirmed main swing low (uptrend) or high (downtrend). A close
  beyond it is a change of character.
- **Word list:** "What do these words mean?" opens plain definitions (`glossary.py`); the hold rates in it come
  from `evidence.py`, so they change when the test is re-run.
- **Price map:** a bar at the top of the card (`chart/gauge.py`): the nearest support (green) and resistance (red)
  bands, the likely range (blue), the trend-change price (a dashed tick, left out when it is more than half the
  bar's span outside it) and a white marker for the last close, all placed by price. Labels that would overlap are
  left out; the lines below repeat every number.
- **Watch first:** when price is between a support and a resistance (not inside a level), the nearer one and both
  distances. In the test the nearer level was touched first 71% of the time (expected from distance alone), and the
  side with more room did not predict direction, so the notch says so and gives no direction.
- **Vs the market** (NSE stocks): from official NSE closes (`strength.py`), the stock's return over 20 sessions vs
  Nifty 50 and its sector index (industry from `index_members.csv`), and where its 60-session return ranks among
  Nifty 500 stocks. A split-sized jump (over 35% in a day) cuts the history there. Tested: the strongest fifth over
  60 sessions beat Nifty over the next 20 sessions 53% of the time vs 50% for the weakest fifth (34 dates, one
  year), so it is shown as a description, not a signal. The data loads once in the background and again when the
  file changes.
- **Opening gap** (NSE stocks): the latest official session's open vs its previous close. From 0.3% up, the notch
  says whether that day traded back to the previous close and how often gaps of that size did on NSE history
  (`tools/backtest_gaps.py`, Nifty 500, n≈65,000), or, if it did not, how often such gaps filled within the next 5
  sessions:

  | Gap | Up: filled same day / later | Down: filled same day / later |
  |---|---|---|
  | 0.3–0.7% | 81% / 67% | 73% / 63% |
  | 0.7–1.5% | 64% / 63% | 58% / 65% |
  | 1.5–3% | 40% / 49% | 39% / 64% |
  | over 3% | 18% / 34% | 26% / 44% |

  A description of how often it happened, not a trade signal.
- **Market mood** (NSE stocks): the last session's Nifty 50 change and breadth (stocks up / down), from the same
  official files as the overview (refreshed at most every 30 minutes).
- **Likely range:** for 1 to 10 more candles, the middle 70% of this chart's own moves over the same number of
  candles (close to close, from the last 120 candles on screen, average drift removed so no direction is assumed),
  put around the last close (`chart/cone.py`). Drawn as a faint fan from the last candle ("Likely range" switch,
  also in Simple view). Calibration (`tools/backtest_cone.py`, 473 NSE stocks): the close 5 and 10 candles later
  was inside the 70% range 72% of the time (n=11,292); a 90% range held 88–90%. Longer windows (200 candles) held
  only 66%, so 120 is used. The notch also says whether the nearest support / resistance is within that usual
  move or would need a bigger one. The 72% is an average of two very different halves of the year (78% and 62%):
  the market's mood matters more than the method. **Calm or wild** (`tools/backtest_squeeze.py`), using the same
  measure as "calmer / wilder than usual" (ATR(14) vs its 60-candle median, at most 0.75 / at least 1.3): after
  calm stretches the close stayed inside 82% (n=1,257) and the average 10-candle move was smaller (4.2% vs 5.0%);
  after wild ones only 62% (n=1,026) with bigger moves (6.0%). Moves were smaller after calm and bigger after wild in
  both halves of the year, so the notch gives the figure for the chart's state. The trader's "squeeze before a
  breakout" did not show up: calm was followed by calm. An NR7 candle (narrowest of 7) changed little (72%).
- **Split or bonus on screen:** when `corporate_actions.csv` (splits and bonuses the NSE sync found as a one-day jump matching a whole ratio) has one for the stock whose ex-date falls inside the period the chart shows (candles × timeframe, 375 trading minutes a day, 7 calendar days per 5 sessions, 10% spare; `pipeline.action_in_view`), the notch says: if the chart is not adjusted, the drop there is not real and levels before it are at the old price.
- **Last NSE session:** on intraday charts (under 1 day) of NSE stocks, the official open/high/low/close of the
  latest session in `latest_session.csv` (NSE Bhavcopy), with the distance from price and whether price is above the
  high, below the low or inside. Left out when the chart's price is more than 15% from that close (another
  instrument with the same name). Drawn as two thin dashed blue lines ("Last session high / low") when they are
  inside the plot.
- **Typical move:** ATR(14) of real candles in price and %, with "wilder / calmer than usual" when it is at least
  1.3× / at most 0.75× its median over the last 60 candles.
- **Since you last looked:** when the notch is opened, a comparison with the same chart (symbol and timeframe) when
  the notch last closed on it: price change, trend change, and a support or resistance that was broken
  (`seen.json`, numbers only).
- **On the chart:** the nearest support and resistance as tags on the right edge ("Support ₹1,335 −0.5% · Fair"),
  and a thin dashed line where the trend would change. Labels are drawn on top of all boxes.
- **Simple view** (a layer chip): draws only the nearest support and resistance as shaded bands with their tags,
  the line where the trend would change, and a candlestick pattern on the last candle. Every other SMC drawing is
  left off, for people who want the levels and nothing else.

## 7. Institutional zones (MSW)

Major horizontal zones where the market turned in a big way. These follow examples drawn by the user: all-time
highs, crash lows, levels with many reactions, and the bases of sharp falls and bounces.

- **Major turning points:** fractal swings with k = max(3, candles ÷ 40), so a zoomed-out daily chart uses only
  the big tops and bottoms. The highest high and the lowest low on screen always count.
- **Grouping:** points within 1 ATR form one zone.
- **Band height:**
  - Ordinary zones: the points' range plus 0.6 ATR, kept between 0.9 and 1.8 ATR. ATR is that of the latest
    candle, so all bands share one height scale.
  - Highest-high and lowest-low zones: 1.2 ATR inward from the extreme.
- **Strength:**

  | Component | Points |
  |---|---|
  | Each major turn | 2 |
  | Each later reaction (a k=3 swing inside the band) | 1 |
  | Biggest move away, in ATR | half of it |
  | Acted as both support and resistance (flipped level) | 2 |

- **Selection:** the highest-high and lowest-low bands always stay. Then the strongest others are added without
  overlapping, up to 8 bands in all. A band starts at its first touch and runs to the right edge.

**What is drawn.** Up to 8 zones are found, but only those that matter now are drawn: a zone price is inside and the
2 nearest above and below price (the notch still counts all of them). Any level (zone, order block, breaker, gap)
more than 2 typical candles from price is drawn quieter and labelled "far", because such levels held little better
than random in the test (section 5).

## 8. Market overview (no chart on screen)

From the official NSE end-of-day files of the latest session (index closing file and equity bhavcopy), fetched at
most every 30 minutes; only that session's files are kept (`overview.py`).

- **Index board:** a tile for each of 21 indices (Nifty 50, Next 50, Midcap 100, Smallcap 100, Nifty 500, Bank,
  Financial Services, PSU Bank, IT, Auto, FMCG, Pharma, Healthcare, Metal, Energy, Oil & Gas, Realty, Infra,
  Commodities, Consumer Durables, Media) plus India VIX: close and % change (NSE's Change(%), or computed from Points
  Change when blank), tinted green / red by the sign. ▲ / ▼ count the index's own members that closed above / below
  their previous close in the bhavcopy, with a thin bar of the split. Members come from NSE's official constituent
  lists (`nsearchives.nseindia.com/content/indices/ind_*list.csv`), fetched again after a week and kept if offline;
  an index without its list shows no ▲ / ▼ rather than a guess. VIX is shown untinted (it rises when fear rises).
- **Sectors:** the 2 best and 2 worst NSE sector indices by % change.
- **Breadth:** equity-series stocks closing above / below / at their previous close. "More rose than fell" when
  advances exceed declines by more than 20%, and the mirror.
- **Movers:** among the 100 stocks with the highest traded value, the 3 biggest gainers and losers.

The files appear in the evening, so during market hours this is the previous session.

**NSE clock.** The closed notch (no chart) and the overview show whether NSE is open, in pre-open or closed and how
long until that changes, from the usual equity hours (Mon–Fri, pre-open 09:00–09:15, trading 09:15–15:30 IST;
`clock.py`). NSE holidays are not known, so on a holiday it still shows the usual hours, and says "usual hours".

**Charts you looked at.** Under the overview, up to 5 symbols the user opened the notch on (newest first, from
`seen.json`: symbol, timeframe, price and the nearest support / resistance at that moment; at most 60 kept), each
with the latest official NSE close (stocks: `latest_session.csv`; Nifty / Bank Nifty: the index file), the change
since then, and whether it closed above the resistance, below the support, or between them. A close more than 25%
from the remembered price is skipped (a split or another instrument). Symbols without NSE data are left out.

## 9. Notifications and events

| Event | Rule | Where shown |
|---|---|---|
| Chart found / lost / switched | A window starts reading as a chart; no chart for 2 checks in a row; symbol, timeframe or window changed. | Notch only |
| Structure flip | The structure call changed and held for 2 readings in a row. | macOS notification |
| Zone entry | Price entered an OB, breaker or institutional zone. Not for FVGs, which held no better than random levels (section 5). Not repeated while it stays in the same zone. | macOS notification |
| Near a level | Price within half a typical candle (0.5 ATR) of a Strong or Good level's near edge (graded by size and distance), not inside it. Once per level. | macOS notification |

macOS notifications are sent at most once per 5 minutes per kind and chart.

**Closed past a level you saw.** Every 10 minutes, each chart in `seen.json` is compared with the latest official
NSE close (stocks). When a session that ended after the user last looked closed above the resistance or below the
support the notch showed then, one notification says so (once per chart and session, one per symbol).

**Your alerts.** In the notch, one tap sets an alert at the near edge of the nearest support or resistance
(`alerts.py`, kept in `alerts.json`). It belongs to the symbol, waits in the direction price must move to reach it,
and fires (a macOS notification, then it is removed) when two fresh readings in a row are at or past the level, so
one misread cannot set it off. Unchanged frames do not count. The price is the chart's last close as read from the
screen. Alerts are also checked every 10 minutes against the official NSE end-of-day close (stocks): when a session
that ended (15:30 IST) after the alert was set closed at or past the level, it fires once, saying it came from the
official close, so an alert works without the chart on screen. Alerts are drawn on the chart as a thin yellow dashed
line with a bell. A price more than 30% from where the alert was set never fires it: that is another instrument given
the same symbol (for example a symbol read from a browser tab) or a split. Nothing is ever traded.

**Wrong symbol guard.** When the chart's price is more than 25% from the symbol's latest official NSE close (NSE
price bands are at most 20%), the symbol read from the screen is taken to belong to something else (a browser tab, a
watchlist row) or the chart is not split-adjusted: the notch says so in orange, and that symbol's NSE data (last
session, gap, strength vs the market) is not used for the chart.

## 10. Accuracy tracking

- **What is logged:** the structure call, on change or every 5 minutes.
- **When it is judged:** 10 candles later (from 10 minutes up to 3 days). A later reading of the same symbol and
  timeframe is used as the outcome.
- **Threshold:** the price change must exceed max(2 × reading error, 0.25 ATR).
  - Bullish: a hit if price rose more than that, a miss if it fell more, otherwise flat (not counted).
  - Bearish: the mirror.
  - Neutral: a hit if price stayed inside it, otherwise a miss.
- **Hit rate:** shown only after 20 checked calls.

## 11. Measured reading accuracy

| Test | Result |
|---|---|
| Synthetic charts (dark/light/classic themes, 1× and 2×, volume, price line) | every candle within 1 px |
| Zoomed-out solid touching bars (500 candles, 2 px each) | all 500 found, high/low within 1.5 px |
| Real TradingView NIFTY 1D (1,122 candles, 2 px each), vs official NSE closes, last 245 sessions | high/low median 0.55 px (₹5.7), p99 1.8 px |
| Native viewer of real NSE ADANIENT data (250 candles) | open/high/low/close median 0.99 px, max 1.82 px; last close ₹2,612.42 vs NSE ₹2,612.90 |

`tools/check_against_nse.py` repeats the NSE comparison on any daily screenshot. Candles the chart has and the
NSE file does not (such as a Muhurat session) are matched by dynamic programming instead of shifting every later
comparison.

## 12. Limits

- **End of day only:** live intraday prices need a broker API, which is not used. The NSE check compares
  end-of-day closes, and NSE's close is a 30-minute weighted average.
- **Zoomed far out:** candle bodies cannot be seen, which is reported, not guessed. Zoom in for exact open/close.
- **Colours:** custom candle colours need to be set (hue rules know green/red, teal/red and blue/red themes).

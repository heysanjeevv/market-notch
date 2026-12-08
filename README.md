# Market Notch

A small macOS app at the screen notch that reads the candlestick chart on your screen every 5 seconds and shows
its market structure (Bullish / Bearish), Smart Money Concept levels and institutional zones. Fixed rules in
Python compute everything. Nothing is ever traded.

> Rule-based reading of what is on screen. Not investment advice. Nothing is ever traded and no order is placed.

## Install (macOS)

Needs a Mac with macOS 13 or newer (Apple silicon or Intel; a notch is not required: without one the pill sits in
the menu bar) and **Python 3.12 or newer** from [python.org](https://www.python.org/downloads/macos/).

1. Download this project: the green **Code** button › **Download ZIP**, then unzip it (or `git clone` it).
2. Open **Terminal**, type `cd ` (with a space), drag the unzipped folder onto the Terminal window and press Return.
3. Run:

```bash
zsh start.sh
```

The first run creates `.venv` and installs `requirements.txt` (about a minute). After that it starts at once.

4. Optional, a Desktop icon: run `zsh install-launcher.sh` once. From then on double-click **Market Notch** on the
   Desktop; it stops any running copy and starts the notch.

To stop it: menu bar icon › Quit.

macOS asks once for **Screen & System Audio Recording** permission (System Settings › Privacy & Security). Market
Notch never records video: it takes one still picture of the chart window every 5 seconds and keeps it only in
memory. macOS uses that one permission for any capture of another app's window, even a single screenshot, so it
cannot be skipped. Drawing on the chart is also asked once, inside the app.

## What it does

- **Finds the chart by itself.** Every visible window is checked, front to back. A window counts as a chart only
  when candles and a readable price axis are both found. It also follows you to other desktops and into
  full-screen apps (TradingView, broker terminals, browsers).
- **Reads the symbol and timeframe** from the chart header or the window title, e.g. "Nifty 50 Index · 1D · NSE"
  becomes NIFTY 1D.
- **Adapts at once.** Change the symbol, the timeframe, or zoom, scroll or resize, and it reads again within about
  a second. The old drawings are hidden until the new reading is ready.
- **In simple words:** the top of the notch says what the chart shows in plain language: the trend, the nearest
  support and resistance with their distance in %, how much each kind of level is worth (tested on NSE history),
  which level price is likely to touch first, the price that would change the trend, how much a
  typical candle moves, and what changed since you last looked.
- **Vs the market:** for NSE stocks, whether the stock is stronger or weaker than Nifty and its sector over 20
  sessions, and how it ranks among Nifty 500 stocks over 60 (official NSE closes).
- **Opening gaps:** for NSE stocks, whether the last session opened with a gap, whether it was filled, and how often
  gaps of that size filled on NSE history.
- **Likely range:** a faint fan from the last candle shows where price has usually been after up to 10 more
  candles (the middle 70% of this chart's own moves). Tested on NSE history: the close ended inside it 72% of the
  time (82% after calm stretches, only 62% after wild ones: calm was followed by smaller moves, not a "squeeze"
  breakout, and the notch says which applies). It says how far, never which way.
- **Price map:** a bar at the top of the notch shows where price is between support and resistance, with the
  likely range and the price where the trend would change, so the picture is clear before reading anything.
- **What do these words mean?** A button in the notch opens one-line plain definitions of every term (support,
  institutional zone, order block, breaker, FVG, BOS / CHoCH, pullback, likely range), each with how much the test
  trusts it.
- **Simple view:** one chip turns off everything except the nearest support and resistance bands, the line where
  the trend would change, and a candle pattern on the last candle.
- **Last session's high and low:** on intraday charts of NSE stocks, the official high, low and close of the
  latest NSE session, as a line in the notch and two thin lines on the chart.
- **Exact last price:** the platform's own price tag on the axis is read and used when it agrees with the measured
  close.
- **Tested, not guessed:** `tools/backtest_smc.py` checks every rule on a year of NSE history. At first institutional
  zones and order blocks seemed to beat random levels, but `tools/backtest_matched.py` showed that came from their
  size: against random bands of the same size and distance, no level type beat random. So the notch grades a level
  by its size and distance (27% for thin bands up to 58% for thick ones near price), and says the type adds nothing
  proven. Trend calls did not predict either, and the notch says so.
- **At a glance:** the closed notch shows the symbol, the trend and the distance to the nearest support and
  resistance ("S −0.3% · R +2.1%"), or "inside Strong level" when price is in one.
- **Notch:** hover to expand; it closes as soon as the mouse leaves. It first shows only the essentials (trend, nearest support and resistance, where the trend changes, one-tap alerts); **More details** opens the rest:
  - **Market structure:** Bullish / Bearish / Neutral, from the last BOS or CHoCH.
  - **Smart Money Concept (SMC):** main and minor structure breaks (BOS / CHoCH), order blocks, breaker blocks,
    fair value gaps, liquidity (equal highs/lows and sweeps), premium/discount of the last main leg, and a 4-point
    SMC checklist. Only the zones nearest to price are drawn.
  - **Institutional Zone (MSW):** major horizontal zones at big turning points, drawn from where they start to the
    right edge.
  - **Patterns:** double top / bottom, head and shoulders, triangles and wedges, and candlestick patterns on the
    last candles, drawn when they apply.
  - Each of these three can be switched on or off.
- **Main and minor structure:** the headline follows the main swings, so a small dip after a big rally shows as a
  "pullback" instead of flipping the call.
- **Zoomed out or line chart:** a shrunk chart is read as a price line of merged bars, and TradingView line charts
  are read too, so the levels stay the big ones.
- **Two ways to see the drawings:**
  - **On chart (⌃⌥O):** a transparent, click-through overlay exactly on the chart window. It stays on the chart
    and moves with it. A ticking price, the crosshair or a stray misread do not disturb it. After a scroll, zoom or
    resize the old drawing stays until the new one is ready (about a second). It hides only when the chart leaves
    the screen, is covered, or you turn it off.
  - **In notch:** the analysed screenshot appears in the notch when you hover. Click it to see it large. Only the
    latest one is kept, in memory. **Save** writes that one picture to `~/Pictures/Market Notch`.
- **Market overview when no chart is open:** the notch shows the last NSE session as a board of 21
  indices plus VIX: each tile is green or red with its % change and close, and ▲ / ▼ how many of that index's own
  stocks closed up / down (from NSE's official constituent lists). Below it: overall breadth (stocks up / down), the strongest and weakest sectors, and the biggest
  movers among the 100 most-traded stocks. Only the official NSE end-of-day files are used.
- **NSE clock:** with no chart open, the notch shows whether NSE is open and how long until it opens or closes
  (usual hours; holidays are not known).
- **Closed past a level you saw:** when a stock you looked at closes (official NSE close) above the resistance or
  below the support the notch showed you, you get one notification, without setting anything.
- **Charts you looked at:** below the overview, the stocks you recently opened the notch on, with the latest NSE
  close, the change since you looked, and whether it closed above the resistance or below the support you saw.
- **One-tap alerts:** tap "🔔 at support" or "🔔 at resistance" in the notch; you get a notification when the chart
  on screen reaches it (two readings in a row, so a misread cannot trigger it), or when an NSE session closes past
  it, even with the chart closed. Tap an alert to remove it.
- **Notifications:** only when the structure flips, price enters a zone, or price comes near a strong or good
  level, at most once per 5 minutes per kind and chart.
  Chart found / lost / changed show only in the notch.
- **Accuracy tracking:** readings are logged and checked 10 candles later. A hit rate is shown only after 20
  checked calls.
- **Explain (⌃⌥E):** optional. Sends the numbers only, never the screenshot, to Claude through the Claude Code CLI
  with your own Claude login. The explanation never changes a number.
- **NSE check:** for NSE symbols, the last close read on screen is compared with the official NSE end-of-day
  close.

## Privacy

Frames are processed in memory and dropped. Nothing is uploaded or saved unless you press Save. OCR runs on the
device with Apple Vision.

## Command line

```bash
.venv/bin/python -m marketnotch windows                    # list windows
.venv/bin/python -m marketnotch read --window TradingView --annotate out.png
.venv/bin/python -m marketnotch image screenshot.png --annotate out.png --json
.venv/bin/python -m marketnotch accuracy
.venv/bin/python tools/check_against_nse.py screenshot.png NIFTY   # measure reading accuracy vs NSE
```

## Tests

```bash
.venv/bin/python -m pytest -q
```

Rules, definitions and measured accuracy: [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

## NSE data

On first start Market Notch downloads the official NSE end-of-day files (Bhavcopy and index closes, public NSE
archive) into `~/Library/Application Support/MarketNotch/nse`: about a year of sessions, once, in the background
(a few minutes). After that only each new session is fetched. Until the first download finishes, NSE checks
(official close, last session high / low, "vs the market") are simply not shown; reading the chart works at once.

## Licence

Free for personal, non-commercial use. See [LICENSE](LICENSE). Made by Markets with Sanjeevv.

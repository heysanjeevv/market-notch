"""Candle extraction, axis calibration and the full pipeline on synthetic chart images with known ground truth."""
import numpy as np
import pytest

from marketnotch.chart import axis, synth
from marketnotch.chart.extract import Colours, chart_likeness, find_candles, hex_rgb
from marketnotch.chart.pipeline import analyze, text_boxes

TRUE = synth.walk(120, 1180, 0.002, 0.01, seed=3)


def max_err_px(r, truth):
    per_px = r["calibration"]["per_px"]
    got = r["candles"]
    assert len(got) == len(truth)
    e = [max(abs(g["open"] - t.open), abs(g["high"] - t.high), abs(g["low"] - t.low), abs(g["close"] - t.close))
         for g, t in zip(got, truth)]
    return max(e) / per_px


# ------------------------------------------------------------------ number parsing and calibration
@pytest.mark.parametrize("txt,val", [("1,182.50", 1182.5), ("24 500.0", 24500.0), ("1,23,456.75", 123456.75),
                                     ("[1,387.86", 1387.86), ("|868", 868.0), ("0.45", 0.45), ("1O0", 100.0)])
def test_parse_number(txt, val):
    assert axis.parse_number(txt) == pytest.approx(val)


@pytest.mark.parametrize("txt", ["15m", "Vol", "1.2M", "06:00", "Dec", "+0.44%", ""])
def test_parse_number_rejects(txt):
    assert axis.parse_number(txt) is None


def _labels(prices, y_of, x0=1300):
    return [{"text": f"{p:,.1f}", "x0": x0, "x1": x0 + 50, "y0": y_of(p) - 6, "y1": y_of(p) + 6, "conf": 1}
            for p in prices]


def test_calibrate_linear_with_a_misread_label():
    y_of = lambda p: 700 - (p - 1000) * 2.0
    items = _labels([1000, 1050, 1100, 1150, 1200, 1250], y_of)
    items[2]["text"] = "1,700.0"                                  # OCR mistake
    cal = axis.calibrate(items, 1400)
    assert cal is not None and not cal.log
    assert cal.n_labels == 5
    assert cal.per_px() == pytest.approx(0.5, rel=1e-3)
    assert cal.price(y_of(1123.4)) == pytest.approx(1123.4, abs=0.01)
    assert cal.axis_side == "right"


def test_calibrate_log_scale():
    import math
    y_of = lambda p: 800 - math.log(p / 100) * 300
    items = _labels([100, 150, 200, 300, 400, 600, 800], y_of)
    cal = axis.calibrate(items, 1400)
    assert cal.log
    assert cal.price(y_of(250)) == pytest.approx(250, rel=1e-3)


def test_calibrate_needs_three_labels():
    y_of = lambda p: 700 - p
    assert axis.calibrate(_labels([100, 200], y_of), 1400) is None


def test_prices_must_rise_upward():
    y_of = lambda p: 100 + p        # inverted axis is not a price axis
    assert axis.calibrate(_labels([100, 200, 300, 400], y_of), 1400) is None


# ------------------------------------------------------------------ symbol and timeframe
def test_meta_from_header_not_from_legend():
    items = [{"text": "RELIANCE • 15• NSE", "x0": 20, "x1": 200, "y0": 10, "y1": 24},
             {"text": "01,393.49 H1,403.88 L1,383.99 C1,387.86", "x0": 220, "x1": 600, "y0": 10, "y1": 24}]
    m = axis.read_meta(list(reversed(items)), 800, known={"RELIANCE"})
    assert m["symbol"] == "RELIANCE" and m["timeframe"] == "15m" and m["nse_listed"]


def test_meta_from_window_title_and_toolbar():
    items = [{"text": "15m", "x0": 480, "x1": 520, "y0": 280, "y1": 300},
             {"text": "1D 5D 1M ЗМ 6M YTD", "x0": 100, "x1": 400, "y0": 1500, "y1": 1520}]
    m = axis.read_meta(items, 1584, title="TCS 2,546.0 ▲ +0.4%", known={"TCS"})
    assert m["symbol"] == "TCS" and m["timeframe_min"] == 15


def test_meta_daily_and_unknown_symbol():
    items = [{"text": "Infosys Limited · 1D · NSE", "x0": 10, "x1": 300, "y0": 40, "y1": 60}]
    m = axis.read_meta(items, 800, title="NSE:INFY", known=set())
    assert m["symbol"] == "INFY" and m["timeframe"] == "1D" and not m["nse_listed"]


# ------------------------------------------------------------------ extraction
@pytest.mark.parametrize("theme", ["dark", "light", "classic"])
@pytest.mark.parametrize("scale", [1, 2])
def test_pipeline_reads_every_candle_within_one_pixel(theme, scale):
    r = synth.render(TRUE, theme=theme, scale=scale)
    out = analyze(r.image, r.ocr, known_symbols={"RELIANCE"})
    assert out["status"] == "ok"
    assert out["n_candles"] == 120
    assert max_err_px(out, TRUE) <= 1.0
    assert out["meta"]["symbol"] == "RELIANCE" and out["meta"]["timeframe"] == "15m"
    assert out["calibration"]["ok"]


def test_volume_bars_and_price_line_are_not_candles():
    r = synth.render(TRUE, theme="dark", volume=True, price_line=True)
    pc = find_candles(r.image, plot=r.plot, text_boxes=r.ocr)
    assert len(pc) == 120
    vol_top = r.plot[3] - 0.16 * (r.plot[3] - r.plot[1])
    # no candle may end on the volume baseline unless its true low is down there
    for p, t in zip(pc, TRUE):
        assert abs(p.bottom - r.price_to_y(t.low)) <= 1.5 or p.bottom < vol_top


def test_thin_candles_when_zoomed_out():
    many = synth.walk(300, 500, 0.0005, 0.01, seed=9)
    r = synth.render(many, theme="dark", width=1400, body_frac=0.6)
    out = analyze(r.image, r.ocr)
    assert out["status"] == "ok"
    assert abs(out["n_candles"] - 300) <= 3
    if out["read_as"]["per_bar"] > 1:               # merged bars: a gap between them is not a real FVG
        assert not out["fvgs"]


def test_custom_colours():
    th = dict(synth.THEMES["dark"])
    synth.THEMES["blue"] = {**th, "up": (41, 98, 255), "down": (255, 152, 0)}
    try:
        r = synth.render(TRUE, theme="blue")
        auto = find_candles(r.image, plot=r.plot, text_boxes=r.ocr)
        assert len(auto) < 60                       # hue rules do not know blue/orange
        cust = find_candles(r.image, plot=r.plot, text_boxes=r.ocr,
                            colours=Colours(hex_rgb("#2962ff"), hex_rgb("#ff9800")))
        assert len(cust) == 120
    finally:
        del synth.THEMES["blue"]


def test_text_boxes_filter_drops_fake_words():
    ocr = [{"text": "1,400.0", "x0": 0, "x1": 50, "y0": 0, "y1": 22, "conf": 1},
           {"text": "1,350.0", "x0": 0, "x1": 50, "y0": 100, "y1": 122, "conf": 1},
           {"text": "-", "x0": 300, "x1": 320, "y0": 300, "y1": 330, "conf": 1},
           {"text": "llahtnllahln", "x0": 0, "x1": 1900, "y0": 1400, "y1": 1500, "conf": 1}]
    kept = [b["text"] for b in text_boxes(ocr)]
    assert kept == ["1,400.0", "1,350.0"]


def test_blank_and_non_chart_images():
    blank = np.full((600, 900, 3), 30, np.uint8)
    assert analyze(blank, [])["status"] == "no_chart"
    rnd = np.random.default_rng(1).integers(0, 255, (600, 900, 3), dtype=np.uint8)
    assert analyze(rnd, [])["status"] == "no_chart"
    # coloured UI blocks (buttons, a green and a red banner) are not a chart
    ui = np.full((600, 900, 3), 255, np.uint8)
    ui[50:90, 100:300] = (8, 153, 129)
    ui[200:240, 400:800] = (242, 54, 69)
    assert analyze(ui, [])["status"] == "no_chart"


def test_candles_without_axis_report_no_axis():
    r = synth.render(TRUE, theme="dark")
    out = analyze(r.image, [])
    assert out["status"] == "no_axis"


def test_chart_likeness_scores():
    r = synth.render(TRUE, theme="light")
    pc = find_candles(r.image, plot=r.plot, text_boxes=r.ocr)
    assert chart_likeness(pc, None) >= 0.8
    assert chart_likeness(pc[:5], None) == 0.0


def test_reading_has_overlay_geometry_in_pixels():
    r = synth.render(TRUE, theme="dark")
    out = analyze(r.image, r.ocr)
    for l in out["levels"]:
        assert l["y"] == pytest.approx(r.price_to_y(l["price"]), abs=1.5)
    for z in out["fvgs"] + out["obs"]:
        assert z["y_top"] == pytest.approx(r.price_to_y(z["top"]), abs=1.5)
    for e in out["events"]:
        assert e["x0"] <= e["x1"]


def test_text_boxes_outside_the_plot_do_not_erase_it():
    # regression: a header box above the plot shifted to negative coordinates used to wipe the plot
    r = synth.render(TRUE, theme="dark")
    header = [{"text": "RELIANCE 15 NSE", "x0": 10, "x1": 300, "y0": 5, "y1": 25, "conf": 1}]
    pc = find_candles(r.image, plot=(r.plot[0], 40, r.plot[2], r.plot[3]), text_boxes=header)
    assert len(pc) == 120


def test_zoomed_out_solid_touching_bars_are_split_into_candles():
    # TradingView zoomed far out: 2-px solid bars (wick as wide as the body), no gap between candles.
    # Neighbouring candles of the same colour used to merge, so candles went missing and everything shifted.
    many = synth.walk(500, 900, 0.0008, 0.012, seed=21)
    r = synth.render(many, theme="light", width=1150, pitch=2, body_frac=1.0, wick=2, volume=False)
    out = analyze(r.image, r.ocr)
    assert out["status"] == "ok"
    assert out["n_candles"] == 500
    per_px = out["calibration"]["per_px"]
    got = out["candles"]
    tail = many[-len(got):]
    hl = max(max(abs(g["high"] - t.high), abs(g["low"] - t.low)) for g, t in zip(got, tail)) / per_px
    assert hl <= 1.5
    assert out["bodies_seen"] < 0.5                       # bodies cannot be seen at this zoom: said, not guessed
    assert out["bias"]["confidence"] <= 50
    assert any("zoom in" in n for n in out["bias"]["notes"])


def test_meta_tradingview_toolbar_does_not_win_over_header():
    items = [{"text": "1m", "x0": 326, "x1": 360, "y0": 29, "y1": 50},
             {"text": "1• TradingRX", "x0": 1544, "x1": 1700, "y0": 24, "y1": 50},
             {"text": "Nifty 50 Index • 1D • NSE - Closed", "x0": 175, "x1": 600, "y0": 104, "y1": 130}]
    m = axis.read_meta(items, 1556, title="", known=set())
    assert m["timeframe"] == "1D" and m["symbol"] == "NIFTY"
    assert axis.index_symbol("Nifty Bank Index") == "BANKNIFTY" and axis.index_symbol("Tata Motors") is None


def test_doji_last_candle_under_the_price_line_keeps_its_close():
    # regression: a 1-px doji body under the dotted last-price line was erased with the line, so close read as high
    from marketnotch.chart.model import Candle
    cs = list(TRUE[:-1])
    p = cs[-1].close
    cs.append(Candle(p, p + 6, p - 4, p + 0.4))
    r = synth.render(cs, theme="dark", scale=2, price_line=True)
    out = analyze(r.image, r.ocr)
    per_px = out["calibration"]["per_px"]
    assert abs(out["last_close"] - cs[-1].close) / per_px <= 1.5

"""The on-chart drawing stays put through small changes and stray readings."""
import numpy as np

from marketnotch.app.steady import BIG_CHANGE, Steady, changed_share, consistent, small_frame


def reading(n=200, slope=-0.5, intercept=1500.0, sym="RELIANCE", wid=7, status="ok", tag=None):
    return {"status": status, "window": {"wid": wid, "w": 1200, "h": 800}, "meta": {"symbol": sym, "timeframe": "1D"},
            "n_candles": n, "plot": [0, 50, 1100, 750], "tag": tag,
            "calibration": {"slope": slope, "intercept": intercept, "log": False}}


def test_small_changes_are_not_a_move_but_scrolling_is():
    rng = np.random.default_rng(1)
    a = rng.integers(0, 255, (800, 1200, 3), dtype=np.uint8)
    plot = [0, 50, 1100, 750]
    base = small_frame(a, plot)
    b = a.copy()
    b[400:403, :, :] = 255                       # a price line moved / crosshair: a few rows
    b[100:140, 900:960, :] = 0                   # a tooltip
    assert changed_share(base, small_frame(b, plot)) < BIG_CHANGE
    c = np.roll(a, 40, axis=1)                   # scrolled sideways
    assert changed_share(base, small_frame(c, plot)) > BIG_CHANGE


def test_consistent_readings():
    assert consistent(reading(), reading(n=201, intercept=1500.5))       # a new candle, same scale
    assert not consistent(reading(), reading(n=150))                     # zoomed
    assert not consistent(reading(), reading(intercept=1520))            # scale shifted by 40 px
    assert not consistent(reading(), reading(sym="TCS"))


def test_stray_reading_does_not_replace_the_drawing():
    s = Steady()
    good = reading(tag="good")
    assert s.offer(good)["tag"] == "good"
    assert s.offer(reading(intercept=1530, tag="stray"))["tag"] == "good"         # one odd read: kept
    assert s.offer(reading(n=201, tag="next"))["tag"] == "next"                     # agrees: updated in place
    s.offer(reading(intercept=1530, tag="new1"))
    assert s.offer(reading(intercept=1530.2, tag="new2"))["tag"] == "new2"          # two agree: real change
    assert s.offer(reading(intercept=1400, tag="moved"), moved=True)["tag"] == "moved"
    assert s.offer(reading(sym="TCS", tag="tcs"))["tag"] == "tcs"                   # another chart: drawn at once


def test_one_failed_reading_keeps_the_drawing_two_clear_it():
    s = Steady()
    s.offer(reading(tag="good"))
    assert s.offer(reading(status="no_chart"))["tag"] == "good"
    assert s.offer(reading(status="no_chart")) is None

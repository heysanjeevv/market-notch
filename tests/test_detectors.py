"""Detectors on synthetic candles with known answers: indicators, structure, FVG, OB, levels, bias."""
import math

import pytest

from marketnotch.chart.bias import score
from marketnotch.chart.indicators import atr, ema, rsi
from marketnotch.chart.model import Candle
from marketnotch.chart.structure import events, last_pair, swings
from marketnotch.chart.zones import fvgs, levels, order_blocks, zone_hit
from tests.helpers import path, zigzag


# ------------------------------------------------------------------ indicators
def test_ema_seeded_with_sma_and_none_before():
    v = [1, 2, 3, 4, 5, 6]
    e = ema(v, 3)
    assert e[:2] == [None, None]
    assert e[2] == pytest.approx(2.0)
    assert e[3] == pytest.approx(4 * 0.5 + 2.0 * 0.5)


def test_ema_not_enough_data_is_all_none():
    assert ema([1, 2], 20) == [None, None]


def test_rsi_extremes_and_bounds():
    up = rsi([float(i) for i in range(30)], 14)
    assert up[-1] == 100.0
    dn = rsi([float(30 - i) for i in range(30)], 14)
    assert dn[-1] == pytest.approx(0.0)
    mixed = rsi([10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10], 14)
    assert 0 <= mixed[-1] <= 100
    assert rsi([1, 2, 3], 14) == [None, None, None]


def test_atr_constant_range():
    c = [Candle(10, 11, 9, 10) for _ in range(20)]
    assert atr(c, 14)[-1] == pytest.approx(2.0)
    assert atr(c[:5], 14)[-1] is None


# ------------------------------------------------------------------ structure
def test_swings_labels_in_uptrend():
    c = zigzag([100, 110, 104, 116, 108, 122, 112], steps=4)
    sw = swings(c, 2)
    highs = [s for s in sw if s.kind == "high"]
    lows = [s for s in sw if s.kind == "low"]
    assert [s.label for s in highs][1:] == ["HH", "HH"]
    assert [s.label for s in lows][1:] == ["HL"] * (len(lows) - 1)
    h, lo = last_pair(sw)
    assert h.label == "HH" and lo.label == "HL"


def test_bos_up_in_uptrend_and_first_break_is_bos():
    c = zigzag([100, 110, 104, 116, 108, 122, 112], steps=4)
    sw = swings(c, 2)
    ev, trend = events(c, sw, 2)
    assert trend == "bull"
    assert ev and all(e.direction == "bull" for e in ev)
    assert ev[0].kind == "BOS"
    assert all(e.kind == "BOS" for e in ev)
    # the break happens on a close above the swing high that was broken
    for e in ev:
        assert c[e.index].close > e.level
        assert c[e.swing_index].high == e.level


def test_choch_when_downtrend_breaks_up():
    c = zigzag([130, 120, 125, 112, 118, 104, 109, 100, 126, 115, 135], steps=4)
    sw = swings(c, 2)
    ev, trend = events(c, sw, 2)
    kinds = [(e.kind, e.direction) for e in ev]
    assert ("BOS", "bear") in kinds
    first_bull = next(k for k in kinds if k[1] == "bull")
    assert first_bull == ("CHoCH", "bull")
    assert trend == "bull"


def test_wick_through_swing_without_close_is_not_a_break():
    base = zigzag([100, 110, 104], steps=4, spread=0.2)
    hi = max(x.high for x in base[:6])
    # next candles poke above the swing high with a wick only, closing below it
    base += [Candle(105, hi + 3, 104, hi - 1), Candle(hi - 1, hi + 2, 103, 104), Candle(104, 105, 103, 104.5)]
    sw = swings(base, 2)
    ev, _ = events(base, sw, 2)
    assert not [e for e in ev if e.direction == "bull"]


def test_latest_k_candles_are_never_swings():
    c = path([100, 101, 102, 103, 104, 110])
    sw = swings(c, 2)
    assert all(s.index < len(c) - 2 for s in sw)


# ------------------------------------------------------------------ FVG
def test_bullish_fvg_detected_with_exact_bounds_and_fills():
    c = [Candle(100, 101, 99, 100.5), Candle(100.5, 106, 100.4, 105.8), Candle(105.8, 108, 103, 107),
         Candle(107, 107.5, 104, 104.5), Candle(104.5, 105, 100.5, 101)]
    z = fvgs(c)
    assert len(z) == 1 and z[0].direction == "bull"
    assert (z[0].bottom, z[0].top) == (101, 103)
    assert z[0].status == "filled" and z[0].filled_index == 4


def test_fvg_partial_fill_and_fresh():
    c = [Candle(100, 101, 99, 100.5), Candle(100.5, 106, 100.4, 105.8), Candle(105.8, 108, 103, 107),
         Candle(107, 107.5, 102, 106)]
    assert fvgs(c)[0].status == "partial"
    assert fvgs(c[:3])[0].status == "fresh"


def test_bearish_fvg_and_min_size_filter():
    c = [Candle(110, 111, 108, 108.5), Candle(108.5, 108.6, 100, 100.5), Candle(100.5, 106, 99, 100)]
    z = fvgs(c)
    assert z[0].direction == "bear" and (z[0].bottom, z[0].top) == (106, 108)
    assert fvgs(c, min_size=2.5) == []


def test_no_fvg_when_wicks_overlap():
    assert fvgs(path([100, 101, 102, 103, 104], spread=1.0)) == []


# ------------------------------------------------------------------ order blocks
def test_bullish_ob_is_last_down_candle_before_the_break():
    c = zigzag([100, 110, 104, 116], steps=4, spread=0.3)
    sw = swings(c, 2)
    ev, _ = events(c, sw, 2)
    obs = order_blocks(c, ev)
    bull = [z for z in obs if z.direction == "bull"]
    assert bull
    k = bull[0].index
    assert c[k].close < c[k].open
    assert bull[0].top == c[k].high and bull[0].bottom == c[k].low
    # it is the last down candle at or before the lowest low of the leg
    leg_low = min(range(ev[0].swing_index, ev[0].index + 1), key=lambda j: c[j].low)
    assert k <= leg_low
    assert all(c[j].close >= c[j].open for j in range(k + 1, leg_low + 1))


def test_ob_mitigated_then_invalidated():
    c = zigzag([100, 110, 104, 116], steps=4, spread=0.3)
    sw = swings(c, 2)
    ev, _ = events(c, sw, 2)
    ob = [z for z in order_blocks(c, ev) if z.direction == "bull"][0]
    touch = Candle(116, 116, ob.top - 0.1, 115)
    assert order_blocks(c + [touch], ev)[0].status == "mitigated"
    through = Candle(115, 115, ob.bottom - 5, ob.bottom - 1)
    assert [z for z in order_blocks(c + [touch, through], ev) if z.index == ob.index][0].status == "invalidated"


def test_zone_hit_prefers_active_ob():
    c = zigzag([100, 110, 104, 116], steps=4, spread=0.3)
    sw = swings(c, 2)
    ev, _ = events(c, sw, 2)
    ob = [z for z in order_blocks(c, ev) if z.direction == "bull"][0]
    mid = (ob.top + ob.bottom) / 2
    assert zone_hit([ob], mid) is ob
    ob.status = "invalidated"
    assert zone_hit([ob], mid) is None


# ------------------------------------------------------------------ levels
def test_levels_cluster_and_side():
    c = zigzag([100, 110, 104, 110.3, 104.2, 109.8, 103.9, 106], steps=4, spread=0.2)
    sw = swings(c, 2)
    lv = levels(sw, last_close=106, tol=1.0)
    res = [l for l in lv if l.kind == "resistance"]
    sup = [l for l in lv if l.kind == "support"]
    assert res and sup
    assert res[0].touches >= 2 and 109.5 < res[0].price < 110.8
    assert sup[0].touches >= 2 and 103.5 < sup[0].price < 104.6


def test_levels_do_not_chain_far_apart_swings():
    from marketnotch.chart.model import Swing
    sw = [Swing(i, 100 + i * 0.9, "high") for i in range(10)]   # each 0.9 apart, tol 1.0
    lv = levels(sw, last_close=50, tol=1.0, per_side=10)
    assert max(l.touches for l in lv) <= 3


# ------------------------------------------------------------------ bias
def _trend(drift, n=80):
    prices = [1000 * (1 + drift) ** i + 6 * math.sin(i * 0.9) for i in range(n)]
    return path(prices, spread=2)


def _bias(c, cal_ok=True):
    sw = swings(c, 2)
    ev, trend = events(c, sw, 2)
    return score(c, sw, ev, trend, cal_ok)


def test_uptrend_is_bullish_with_three_reasons():
    b = _bias(_trend(0.004))
    assert b.bias == "bullish"
    assert b.score >= 20 and 50 <= b.confidence <= 100
    assert len(b.reasons) == 3
    assert any("EMA" in r or "structure" in r or "higher" in r for r in b.reasons)


def test_downtrend_is_bearish():
    b = _bias(_trend(-0.004))
    assert b.bias == "bearish" and b.score <= -20


def test_flat_market_is_neutral():
    prices = [1000 + 4 * math.sin(i * 0.7) for i in range(80)]
    b = _bias(path(prices, spread=1))
    assert b.bias == "neutral"
    assert any("disagree" in r for r in b.reasons)


def test_confidence_caps_for_few_candles_and_bad_axis():
    few = _bias(_trend(0.01, n=25))
    assert few.confidence <= 60 and any("candles" in n for n in few.notes)
    bad = _bias(_trend(0.004), cal_ok=False)
    assert bad.confidence <= 50


def test_score_is_bounded_and_components_sum():
    b = _bias(_trend(0.01))
    assert -100 <= b.score <= 100
    assert sum(b.components.values()) == pytest.approx(b.score, abs=0.6)


def test_no_candles():
    b = score([], [], [], None)
    assert b.bias == "neutral" and b.confidence == 0


# ------------------------------------------------------------------ breaker blocks
from marketnotch.chart.model import Zone
from marketnotch.chart.zones import breakers


def _c(o, h, l, c):
    return Candle(o, h, l, c)


def test_failed_bull_ob_becomes_bear_breaker_and_is_retested():
    c = [_c(100, 101, 99, 100)] * 3 + [_c(100, 100.5, 95, 96),     # 3: the bullish OB candle (95..100.5)
                                       _c(96, 103, 96, 103), _c(103, 106, 102, 105),
                                       _c(105, 105, 93, 94),        # 6: closes below 95 -> OB fails
                                       _c(94, 94.5, 90, 91), _c(91, 97, 91, 96)]   # 8: back up into 95..100.5
    ob = Zone("OB", "bull", top=100.5, bottom=95, index=3, status="invalidated", filled_index=6)
    bb = breakers(c, [ob])
    assert len(bb) == 1
    z = bb[0]
    assert (z.kind, z.direction, z.top, z.bottom, z.start_index) == ("Breaker", "bear", 100.5, 95, 6)
    assert z.status == "mitigated" and z.filled_index == 8
    assert zone_hit(bb, 96.0) is z                     # price retesting the breaker is "inside" it


def test_breaker_invalidated_by_close_beyond_and_live_obs_have_none():
    c = [_c(100, 101, 99, 100)] * 7 + [_c(94, 102, 94, 101.5)]     # 7: closes above the breaker top
    ob = Zone("OB", "bull", top=100.5, bottom=95, index=3, status="invalidated", filled_index=6)
    assert breakers(c, [ob])[0].status == "invalidated"
    fresh = Zone("OB", "bull", top=100.5, bottom=95, index=3)
    assert breakers(c, [fresh]) == []


def test_bear_ob_failing_gives_bull_breaker():
    c = [_c(100, 101, 99, 100)] * 5 + [_c(110, 112, 109, 111), _c(111, 113, 110, 112)]
    ob = Zone("OB", "bear", top=105, bottom=101, index=2, status="invalidated", filled_index=5)
    z = breakers(c, [ob])[0]
    assert z.direction == "bull" and z.status == "fresh"


def test_zone_hit_skips_filled_and_invalidated():
    zs = [Zone("FVG", "bull", 10, 5, 1, status="filled"), Zone("OB", "bull", 10, 5, 2, status="invalidated")]
    assert zone_hit(zs, 7) is None
    zs.append(Zone("OB", "bull", 10, 5, 3, status="mitigated"))
    assert zone_hit(zs, 7).index == 3


# ------------------------------------------------------------------ SMC: liquidity, premium/discount, checklist
from marketnotch.chart.model import Swing
from marketnotch.chart.zones import dealing_range, liquidity
from marketnotch.chart.pipeline import smc_checklist


def test_equal_highs_resting_swept_taken():
    c = [_c(100, 101, 99, 100)] * 12
    sw = [Swing(2, 110.0, "high"), Swing(6, 110.1, "high"), Swing(4, 90.0, "low")]
    q = liquidity(c, sw, tol=0.3)
    assert [(x["kind"], x["status"], x["touches"]) for x in q] == [("EQH", "resting", 2)]
    c2 = c[:9] + [_c(100, 110.6, 99, 109)] + c[10:]                 # wick above, close back below: a sweep
    assert liquidity(c2, sw, tol=0.3)[0]["status"] == "swept"
    c3 = c[:9] + [_c(100, 112, 99, 111)] + c[10:]                   # close above: taken
    assert liquidity(c3, sw, tol=0.3)[0]["status"] == "taken"
    assert liquidity(c, [Swing(2, 110.0, "high"), Swing(6, 112.0, "high")], tol=0.3) == []


def test_dealing_range_and_checklist():
    sw = [Swing(1, 90.0, "low"), Swing(5, 120.0, "high"), Swing(9, 100.0, "low")]
    dr = dealing_range(sw)
    assert dr == {"high": 120.0, "low": 100.0, "eq": 110.0, "start": 5}
    ob = Zone("OB", "bull", 106, 103, 7)
    liq = [{"kind": "EQL", "status": "swept"}]
    full = smc_checklist("bull", 105.0, dr, ob, liq)
    assert full["side"] == "long" and full["met"] == 4
    part = smc_checklist("bull", 115.0, dr, None, [])
    assert part["met"] == 1 and part["items"][1] == ("In discount (below 50%)", False)
    assert smc_checklist(None, 105.0, dr, None, [])["side"] is None
    assert smc_checklist("bear", 115.0, dr, Zone("FVG", "bear", 116, 114, 8), [])["met"] == 3

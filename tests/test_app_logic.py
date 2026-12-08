"""Tracker, Explain payload, overlay shapes, engine events, NSE check, and on-device OCR (macOS only)."""
import json
import sys

import pytest

from marketnotch.chart import draw, nse, synth
from marketnotch.chart import explain as ex
from marketnotch.chart.pipeline import analyze
from marketnotch.chart.tracker import MIN_N, Tracker, horizon_s, judge

TRUE = synth.walk(120, 1180, 0.002, 0.01, seed=3)


@pytest.fixture(scope="module")
def reading():
    r = synth.render(TRUE, theme="dark")
    return analyze(r.image, r.ocr, known_symbols={"RELIANCE"})


def fake(bias="bullish", price=100.0, sym="ABC", tf=15, t=0.0, err=0.1, atr=2.0):
    return {"status": "ok", "time": t, "meta": {"symbol": sym, "timeframe_min": tf},
            "bias": {"bias": bias, "confidence": 70}, "last_close": price, "atr": atr,
            "calibration": {"error_rs": err}}


# ------------------------------------------------------------------ tracker
def test_judge_rules():
    assert judge("bullish", 100, 101, 0.5) == "hit"
    assert judge("bullish", 100, 99, 0.5) == "miss"
    assert judge("bullish", 100, 100.3, 0.5) == "flat"
    assert judge("bearish", 100, 99, 0.5) == "hit"
    assert judge("neutral", 100, 100.3, 0.5) == "hit"
    assert judge("neutral", 100, 102, 0.5) == "miss"


def test_horizon_bounds():
    assert horizon_s(1) == 600
    assert horizon_s(15) == 9000
    assert horizon_s(1440) == 3 * 86400
    assert horizon_s(None) == 3600


def test_tracker_logs_on_change_or_interval_only(tmp_path):
    t = Tracker(tmp_path / "r.db", every_s=300)
    assert t.log(fake(t=0))
    assert not t.log(fake(t=10))                    # same bias, too soon
    assert t.log(fake(bias="bearish", t=20))        # bias changed
    assert t.log(fake(bias="bearish", t=400))       # interval passed
    assert not t.log({"status": "no_chart"})
    assert t.summary()["logged"] == 3


def test_tracker_measures_outcomes_honestly(tmp_path):
    t = Tracker(tmp_path / "r.db", every_s=0)
    hz = horizon_s(15)
    t.log(fake(bias="bullish", price=100, t=0))
    assert t.observe(fake(price=110, t=hz / 2)) == 0          # horizon not reached: nothing judged
    assert t.observe(fake(price=103, t=hz + 1)) == 1
    s = t.summary()
    assert s["hits"] == 1 and s["decided"] == 1
    assert s["hit_rate"] is None and "Not measured yet" in s["text"]


def test_hit_rate_only_after_enough_calls(tmp_path):
    t = Tracker(tmp_path / "r.db", every_s=0)
    hz = horizon_s(15)
    for i in range(MIN_N):
        t0 = i * 10 * hz
        t.log(fake(bias="bullish", price=100, t=t0))
        t.observe(fake(price=105 if i % 4 else 95, t=t0 + hz + 1))
    s = t.summary()
    assert s["decided"] == MIN_N
    assert s["hit_rate"] == pytest.approx(75.0)
    assert "Measured hit rate 75.0%" in s["text"]


def test_late_checks_expire_instead_of_counting(tmp_path):
    t = Tracker(tmp_path / "r.db", every_s=0)
    hz = horizon_s(15)
    t.log(fake(t=0))
    assert t.observe(fake(price=200, t=4 * hz)) == 0
    assert t.summary()["decided"] == 0


def test_other_symbol_does_not_resolve(tmp_path):
    t = Tracker(tmp_path / "r.db", every_s=0)
    t.log(fake(sym="AAA", t=0))
    assert t.observe(fake(sym="BBB", price=500, t=horizon_s(15) + 1)) == 0


# ------------------------------------------------------------------ explain
def test_explain_sends_numbers_only(reading):
    f = ex.facts(reading)
    blob = json.dumps(f)
    assert "candles" not in f and "image" not in blob and "candle_px" not in blob
    assert f["bias"] == reading["bias"]["bias"]
    assert f["last_close"] == reading["last_close"]
    assert isinstance(f["levels"], list)
    p = ex.prompt(reading)
    assert p.startswith("Explain this rule-based chart reading")
    assert len(p) < 6000


def test_explain_without_cli_raises(monkeypatch, reading):
    monkeypatch.setattr(ex, "find_cli", lambda: None)
    with pytest.raises(RuntimeError, match="Claude Code was not found"):
        ex.explain(reading)


def test_explain_command_is_locked_down(monkeypatch, reading):
    seen = {}

    class P:
        stdout = json.dumps({"result": "Plain words.", "is_error": False})
        stderr = ""

    def run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return P()

    monkeypatch.setattr(ex, "find_cli", lambda: "/bin/claude")
    monkeypatch.setattr(ex.subprocess, "run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert ex.explain(reading) == "Plain words."
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "Bash" in cmd[cmd.index("--disallowedTools") + 1]
    assert "ANTHROPIC_API_KEY" not in seen["env"]


def test_explain_refuses_without_reading():
    with pytest.raises(RuntimeError):
        ex.explain({"status": "no_chart"})


# ------------------------------------------------------------------ overlay shapes
def test_shapes_cover_smc_and_institutional_zones(reading):
    sh = draw.shapes(reading, ppt=1)
    kinds = {s["kind"] for s in sh}
    assert {"rect", "line", "text"} <= kinds
    texts = [s["text"] for s in sh if s["kind"] == "text"]
    assert any(t in ("BOS", "CHoCH") for t in texts)
    assert any(t.startswith("Inst. zone") for t in texts)
    assert not any(t.startswith(("S ", "R ")) for t in texts)            # S/R is not part of the notch options
    lv = [s["text"] for s in draw.shapes(reading, ppt=1, layers=["levels", "labels"]) if s["kind"] == "text"]
    assert lv and all(t.startswith(("S ", "R ")) for t in lv)            # still available to the CLI


def test_labels_never_overlap(reading):
    boxes = [s["bg"] for s in draw.shapes(reading, ppt=2) if s["kind"] == "text"]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3]


def test_inactive_zones_are_faded_and_invalidated_hidden(reading):
    r = json.loads(json.dumps(reading, default=str))
    z = dict(r["fvgs"][0]) if r["fvgs"] else None
    if z is None:
        pytest.skip("no FVG in this sample")
    lc = r["last_close"]
    z.update(status="filled", filled_index=None, direction="bull", top=lc * 0.999, bottom=lc * 0.995)
    r["fvgs"] = [z]
    r["obs"] = []
    r["breakers"] = []
    r["inst"] = []
    r["dealing_range"] = None
    assert not [s for s in draw.shapes(r) if s["kind"] == "rect"]      # used-up zones are hidden by default
    rects = [s for s in draw.shapes(r, show_filled=True) if s["kind"] == "rect"]
    assert rects and all(s["dashed"] and s["alpha"] < 0.1 for s in rects)
    z["status"] = "invalidated"
    r["obs"] = [dict(z, kind="OB")]
    r["fvgs"] = []
    assert not [s for s in draw.shapes(r) if s["kind"] == "rect"]


def test_no_shapes_without_reading():
    assert draw.shapes({"status": "no_chart"}) == []


def test_annotate_draws(reading):
    r = synth.render(TRUE, theme="dark")
    im = draw.annotate(r.image, reading)
    assert im.size == (r.image.shape[1], r.image.shape[0])
    assert (abs(r.image.astype(int) - __import__("numpy").asarray(im).astype(int)).sum()) > 0


# ------------------------------------------------------------------ NSE cross-check
def test_nse_check(tmp_path, monkeypatch):
    (tmp_path / "nse_bhav_symbols.csv").write_text("symbol,name\nRELIANCE,Reliance\n")
    (tmp_path / "latest_session.csv").write_text("symbol,trade_date,close\nRELIANCE,2026-12-04,1341.6\n")
    monkeypatch.setenv("MARKETNOTCH_NSE_DIR", str(tmp_path))
    assert "RELIANCE" in nse.symbols()
    assert nse.cross_check("RELIANCE", 1341.8, 0.2, 1440)["status"] == "match"
    d = nse.cross_check("RELIANCE", 1337.0, 0.2, 15)
    assert d["status"] == "differs" and "intraday" in d["text"]
    assert nse.cross_check("NOPE", 10, 0.1, 15)["status"] == "unavailable"


# ------------------------------------------------------------------ engine events (no screen needed)
@pytest.mark.skipif(sys.platform != "darwin", reason="engine imports Quartz")
def test_engine_bias_flip_needs_two_readings(tmp_path, reading):
    from marketnotch.app.engine import Engine
    seen = []
    e = Engine(tmp_path, on_event=lambda k, d: seen.append(k))
    r = json.loads(json.dumps(reading, default=str))
    e._found(r)
    assert seen == ["chart_found"]
    flip = json.loads(json.dumps(r))
    flip["structure"]["call"] = "bearish" if r["structure"]["call"] != "bearish" else "bullish"
    e._found(flip)
    assert "bias_flip" not in seen                 # one reading is not enough
    e._found(flip)
    assert seen.count("bias_flip") == 1
    e._lost("gone")
    assert seen[-1] == "chart_lost"


@pytest.mark.skipif(sys.platform != "darwin", reason="engine imports Quartz")
def test_engine_zone_enter_once(tmp_path, reading):
    from marketnotch.app.engine import Engine
    seen = []
    e = Engine(tmp_path, on_event=lambda k, d: seen.append(k))
    r = json.loads(json.dumps(reading, default=str))
    r["in_zone"] = "Bull OB ₹100–₹110"
    r["in_zone_zone"] = {"kind": "OB", "direction": "bull", "top": 110.0, "bottom": 100.0}
    e._found(r)                                    # first reading: covered by "chart found", no zone event
    assert "zone_enter" not in seen
    e._lost("gone")
    e._found(r)
    assert "zone_enter" not in seen                # found again: still the first reading of this chart
    r2 = json.loads(json.dumps(r))
    r2["in_zone_zone"] = None
    e._found(r2)
    e._found(r)                                    # left the zone and entered it again
    assert seen.count("zone_enter") == 1
    r3 = json.loads(json.dumps(r))
    r3["in_zone_zone"] = {"kind": "OB", "direction": "bull", "top": 111.0, "bottom": 100.5}
    e._found(r3)                                   # edges moved a little after a resize: same zone
    assert seen.count("zone_enter") == 1
    r4 = json.loads(json.dumps(r))
    r4["in_zone_zone"] = {"kind": "FVG", "direction": "bear", "top": 130.0, "bottom": 120.0}
    e._found(r4)                                   # FVGs held no better than random: no notification
    assert seen.count("zone_enter") == 1


# ------------------------------------------------------------------ Apple Vision OCR on a synthetic chart
def _vision():
    try:
        from marketnotch.app import ocr
        return ocr
    except Exception:
        return None


@pytest.mark.skipif(sys.platform != "darwin" or _vision() is None, reason="needs macOS Vision")
@pytest.mark.parametrize("theme,scale", [("dark", 2), ("light", 1)])
def test_vision_ocr_end_to_end(theme, scale):
    ocr = _vision()
    r = synth.render(TRUE, theme=theme, scale=scale)
    items = ocr.recognize(ocr.from_array(r.image))
    out = analyze(r.image, items, known_symbols={"RELIANCE"})
    assert out["status"] == "ok" and out["n_candles"] == 120
    assert out["meta"]["symbol"] == "RELIANCE" and out["meta"]["timeframe"] == "15m"
    per_px = out["calibration"]["per_px"]
    err = max(abs(g["close"] - t.close) for g, t in zip(out["candles"], TRUE)) / per_px
    assert err <= 1.5


@pytest.mark.skipif(sys.platform != "darwin", reason="engine imports Quartz")
def test_switching_charts_starts_fresh(tmp_path, reading):
    from marketnotch.app.engine import Engine
    seen = []
    e = Engine(tmp_path, on_event=lambda k, d: seen.append(k))
    r = json.loads(json.dumps(reading, default=str))
    r["window"] = {"wid": 7}
    r["meta"]["symbol"], r["meta"]["timeframe"] = "RELIANCE", "15m"
    e._found(r)
    other = json.loads(json.dumps(r))
    other["meta"]["symbol"] = "TCS"
    other["bias"]["bias"] = "bearish" if r["bias"]["bias"] != "bearish" else "bullish"
    other["in_zone_zone"] = {"kind": "OB", "direction": "bull", "top": 2.0, "bottom": 1.0}
    e._found(other)
    assert seen == ["chart_found", "chart_changed"]       # no bias flip, no zone event for the new chart
    assert other["changed_from"] == "RELIANCE 15m"
    e._found(other)
    assert "bias_flip" not in seen and "zone_enter" not in seen
    tf = json.loads(json.dumps(other))
    tf["meta"]["timeframe"] = "1h"
    e._found(tf)
    assert seen[-1] == "chart_changed"


@pytest.mark.skipif(sys.platform != "darwin", reason="engine imports Quartz")
def test_one_unread_header_is_not_a_switch():
    from marketnotch.app.engine import Engine
    a = {"window": {"wid": 1}, "meta": {"symbol": "TCS", "timeframe": "15m"}}
    b = {"window": {"wid": 1}, "meta": {"symbol": None, "timeframe": "15m"}}
    assert not Engine.switched(a, b)
    assert Engine.switched(a, {"window": {"wid": 2}, "meta": a["meta"]})


# ------------------------------------------------------------------ notch snapshot
def test_snapshot_keeps_only_the_latest_in_memory(tmp_path, reading):
    from marketnotch.chart.snapshot import Snapshot, safe_name
    r = synth.render(TRUE, theme="dark")
    s = Snapshot()
    s.update(r.image, reading)
    first = s.png
    assert first and s.png.startswith(b"\x89PNG") and not list(tmp_path.iterdir())
    s.update(r.image[:, ::-1].copy(), reading)
    assert s.png != first                                   # replaced, not kept
    p = s.save(tmp_path)
    assert p.exists() and list(tmp_path.iterdir()) == [p]   # only what the user saves is written
    s.update(r.image, {"status": "no_chart"})
    assert s.png                                            # a failed reading does not wipe the last good picture
    assert safe_name("../../etc/passwd") == "etcpasswd" and safe_name(None) == "chart"
    s.clear()
    assert s.save(tmp_path) is None


def test_layers_choose_what_is_drawn(reading):
    from marketnotch.chart.draw import DEFAULT_LAYERS, LAYERS
    assert list(LAYERS) == ["smc", "msw", "pat", "range", "simple", "labels"]
    assert DEFAULT_LAYERS == ["smc", "msw", "pat", "range"]

    def texts(layers):
        return [s["text"] for s in draw.shapes(reading, ppt=1, layers=None if layers is None else list(layers) + ["labels"]) if s["kind"] == "text"]
    smc = texts(["smc"])
    assert any(t in ("BOS", "CHoCH") for t in smc) and not any(t.startswith("Inst. zone") for t in smc)
    msw = texts(["msw"])
    assert msw and all(t.startswith(("Inst. zone", "Support ", "Resistance ")) for t in msw)   # zones + ladder
    assert not any(t in ("HH", "HL", "LH", "LL") for t in texts(None))     # swing labels removed from the notch
    assert draw.shapes(reading, layers=[]) == []
    assert not [s for s in draw.shapes(reading, layers=["smc", "msw"]) if s["kind"] == "polyline"]   # no EMA lines
    simple = texts(["simple"])                     # Simple view: only levels, the trend line and a candle pattern
    assert not any(t in ("BOS", "CHoCH") or t.startswith(("Inst. zone", "OB", "FVG")) for t in simple)
    assert all(t.startswith(("Support ", "Resistance ", "Uptrend ends", "Downtrend ends")) or "minor" not in t
               for t in simple)


@pytest.mark.skipif(sys.platform != "darwin", reason="needs AppKit")
def test_ui_has_the_methods_that_open_and_close_the_notch():
    # regression: an edit once deleted the header of App._resize, so the notch could open but never close
    import inspect
    from marketnotch.app import ui
    for name in ("hover", "_resize", "_check_mouse", "refresh", "_pill_rect"):
        assert callable(getattr(ui.App, name, None)), name
    assert list(inspect.signature(ui.App._resize).parameters) == ["self", "expanded"]
    assert "expanded" not in inspect.signature(ui.App._check_mouse).parameters

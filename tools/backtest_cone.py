"""How often did the close 5 / 10 candles later end inside the likely range (chart/cone.py)?

    .venv/bin/python tools/backtest_cone.py

Same NSE data and stock filter as backtest_smc.py. A well-calibrated 70% range holds about 70% of the time.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_smc import load  # noqa: E402
from marketnotch.chart.cone import cone  # noqa: E402
data = load(500)
for W in (120, 200):
    for level in (0.7, 0.9):
        n = {5: 0, 10: 0}; k = {5: 0, 10: 0}; touched = 0; nt = 0
        for sym, cs in data.items():
            for t in range(W, len(cs) - 10, 5):
                win = [c.close for c in cs[t - W:t]]
                cn = cone(win, 10, level)
                if not cn: continue
                for h in (5, 10):
                    b = cn[h - 1]; x = cs[t + h - 1].close
                    n[h] += 1; k[h] += b["lo"] <= x <= b["hi"]
        print(f"window {W} level {level:.0%}: inside after 5 = {100*k[5]/n[5]:.1f}%  after 10 = {100*k[10]/n[10]:.1f}%  (n={n[5]})")

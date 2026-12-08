"""Write a self-contained HTML candlestick chart of real NSE end-of-day data, plus a ground-truth JSON.

    .venv/bin/python tools/make_demo_chart.py RELIANCE [--n 120] [--theme dark|light] [--out demo/]

Open the HTML in any browser, run Market Notch on it, then compare with `tools/check_demo.py`.
The page draws crisp candles at the device pixel ratio, a right price axis, a header and volume bars.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from marketnotch.chart import nse

HTML = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>__SYM__ · 1D · NSE (Market Notch demo chart)</title>
<style>html,body{margin:0;height:100%;background:__BG__;overflow:hidden;font:12px -apple-system,Helvetica,Arial}
canvas{display:block;width:100vw;height:100vh}</style></head><body><canvas id="c"></canvas><script>
const D=__DATA__, T=__THEME__;
const cv=document.getElementById('c'), x=cv.getContext('2d');
function draw(){const r=devicePixelRatio||1,W=innerWidth,H=innerHeight;cv.width=W*r;cv.height=H*r;x.setTransform(r,0,0,r,0,0);
x.fillStyle=T.bg;x.fillRect(0,0,W,H);const ax=70,top=48,bot=30,px1=W-ax,py0=top,py1=H-bot;
let lo=Math.min(...D.map(d=>d.l)),hi=Math.max(...D.map(d=>d.h));const pad=(hi-lo)*.08;lo-=pad;hi+=pad;
const y=p=>py0+(hi-p)/(hi-lo)*(py1-py0);const n=D.length,pitch=(px1-20)/n,bw=Math.max(1,Math.round(pitch*.7));
const raw=(hi-lo)/8,mag=Math.pow(10,Math.floor(Math.log10(raw)));let st=[1,2,2.5,5,10].map(m=>m*mag).find(s=>s>=raw);
x.font='12px -apple-system,Helvetica,Arial';x.textBaseline='middle';
for(let v=Math.ceil(lo/st)*st;v<=hi;v+=st){const yy=Math.round(y(v)*r)/r;x.fillStyle=T.grid;x.fillRect(0,yy,px1,1/r);
x.fillStyle=T.text;x.fillText(v.toLocaleString('en-IN',{minimumFractionDigits:1,maximumFractionDigits:1}),px1+8,y(v));}
x.strokeStyle=T.grid;x.beginPath();x.moveTo(px1+.5,0);x.lineTo(px1+.5,H);x.stroke();
const vmax=Math.max(...D.map(d=>d.v));
D.forEach((d,i)=>{const cx=10+i*pitch+pitch/2,up=d.c>=d.o;x.fillStyle=up?T.upv:T.dnv;const vh=d.v/vmax*(py1-py0)*.18;
x.fillRect(Math.round(cx-bw/2),py1-vh,bw,vh);});
D.forEach((d,i)=>{const cx=10+i*pitch+pitch/2,up=d.c>=d.o;x.fillStyle=up?T.up:T.dn;
x.fillRect(Math.round(cx)-0.5,y(d.h),1,Math.max(1,y(d.l)-y(d.h)));
const yt=y(Math.max(d.o,d.c)),yb=y(Math.min(d.o,d.c));x.fillRect(Math.round(cx-bw/2),yt,bw,Math.max(1,yb-yt));});
const L=D[n-1],ly=Math.round(y(L.c))+.5;x.strokeStyle=L.c>=L.o?T.up:T.dn;x.setLineDash([2,4]);x.beginPath();x.moveTo(0,ly);x.lineTo(px1,ly);x.stroke();x.setLineDash([]);
x.fillStyle=L.c>=L.o?T.up:T.dn;x.fillRect(px1+1,ly-9,ax,18);x.fillStyle='#fff';x.fillText(L.c.toLocaleString('en-IN',{minimumFractionDigits:2}),px1+8,ly);
x.font='600 14px -apple-system,Helvetica,Arial';x.fillStyle=T.text;x.fillText('__SYM__ · 1D · NSE',12,22);
window.__truth={pitch,bw,lo,hi,py0,py1,px1,xs:D.map((d,i)=>10+i*pitch+pitch/2)};}
addEventListener('resize',draw);draw();</script></body></html>"""

THEMES = {
    "dark": {"bg": "#131722", "grid": "#2a2e39", "text": "#b2b5be", "up": "#089981", "dn": "#f23645",
             "upv": "rgba(8,153,129,.5)", "dnv": "rgba(242,54,69,.5)"},
    "light": {"bg": "#ffffff", "grid": "#f0f3fa", "text": "#131722", "up": "#089981", "dn": "#f23645",
              "upv": "rgba(8,153,129,.5)", "dnv": "rgba(242,54,69,.5)"},
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("--n", type=int, default=120)
    p.add_argument("--theme", default="dark", choices=THEMES)
    p.add_argument("--out", default="demo")
    a = p.parse_args()
    rows = []
    with open(nse.data_dir() / "nse_eod_prices.csv", newline="") as f:
        for r in csv.DictReader(f):
            if r["symbol"] == a.symbol.upper():
                rows.append(r)
    rows = sorted(rows, key=lambda r: r["trade_date"])[-a.n:]
    if not rows:
        raise SystemExit(f"No NSE EOD rows for {a.symbol} in {nse.data_dir()}")
    data = [{"d": r["trade_date"], "o": float(r["open"]), "h": float(r["high"]), "l": float(r["low"]),
             "c": float(r["close"]), "v": float(r["volume"] or 0)} for r in rows]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    html = (HTML.replace("__DATA__", json.dumps(data)).replace("__THEME__", json.dumps(THEMES[a.theme]))
            .replace("__SYM__", a.symbol.upper()).replace("__BG__", THEMES[a.theme]["bg"]))
    hp = out / f"{a.symbol.upper()}-{a.theme}.html"
    hp.write_text(html)
    (out / f"{a.symbol.upper()}-truth.json").write_text(json.dumps(data))
    print(hp.resolve())


if __name__ == "__main__":
    main()

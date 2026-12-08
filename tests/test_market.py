"""NSE end-of-day store: parsing official files, seeding, syncing (fake network), resampling."""
import io
import zipfile
from datetime import date, timedelta

from marketnotch import market as mk

BHAV = ("TradDt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol\n"
        "{d},RELIANCE,EQ,100,110,95,105,1000\n{d},RELIANCE,N1,1,1,1,1,1\n{d},TCS,EQ,200,210,190,205,500\n")
IDX = ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\n"
       "Nifty 50,{d},25000,25100,24900,25050\n")


def _zip(txt):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", txt)
    return b.getvalue()


def test_parsers():
    rows = mk.parse_bhav(_zip(BHAV.format(d="2026-12-04")))
    assert [r[0] for r in rows] == ["RELIANCE", "TCS"]               # non-equity series dropped
    assert rows[0][2:6] == (100.0, 110.0, 95.0, 105.0)
    ix = mk.parse_index(IDX.format(d="04-12-2026").encode())
    assert ix[0][:2] == ("Nifty 50", "2026-12-04")


def test_resample_week_and_month():
    d0 = date(2026, 11, 2)                                            # a Monday
    daily = [{"date": (d0 + timedelta(days=i)).isoformat(), "o": 10 + i, "h": 20 + i, "l": 5 + i, "c": 11 + i}
             for i in range(30) if (d0 + timedelta(days=i)).weekday() < 5]
    w = mk.resample(daily, "W")
    assert len(w) == 5 and w[0]["o"] == 10 and w[0]["c"] == 15 and w[0]["h"] == 24 and w[0]["l"] == 5
    m = mk.resample(daily, "M")
    assert len(m) == 2 and m[1]["date"] == "2026-12-01"


def test_seed_then_sync_from_fake_network(tmp_path, monkeypatch):
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "nse_eod_prices.csv").write_text(
        "symbol,trade_date,open,high,low,close\nAAA,2026-12-01,1,2,0.5,1.5\nRELIANCE,2026-12-01,90,99,89,98\n"
        "RELIANCE,2026-12-02,98,101,97,100\nTCS,2026-12-01,5,6,4,5\n")
    (seed / "state.json").write_text('{"sessions": ["2026-12-01", "2026-12-02"]}')
    (seed / "nse_indices.csv").write_text("index,trade_date,open,high,low,close\nNifty 50,2026-12-02,1,2,1,2\n")
    asked = []

    def fetch(url):
        asked.append(url)
        if "20261203" in url:
            return _zip(BHAV.format(d="2026-12-03"))
        if "03122026" in url:
            return IDX.format(d="03-12-2026").encode()
        return None                                                    # holiday / not yet published

    from datetime import datetime, timezone
    monkeypatch.setattr(mk, "ist_now", lambda: datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    s = mk.NSEStore(root=tmp_path / "own", seed=seed, fetch=fetch)
    assert [r["date"] for r in s.daily("RELIANCE")] == ["2026-12-01", "2026-12-02"]
    st = s.sync()
    assert st["state"] == "ok" and st["last_session"] == "2026-12-03"
    assert all("nseindia.com" in u for u in asked)
    assert [r["c"] for r in s.daily("RELIANCE")] == [98, 100, 105]
    assert [r["c"] for r in s.daily("NIFTY")] == [2, 25050]
    assert s.daily("NOPE") == []


def test_sync_offline_keeps_data(tmp_path):
    def down(url):
        raise OSError("no network")
    s = mk.NSEStore(root=tmp_path / "own", seed=tmp_path / "none", fetch=down)
    assert s.sync(backfill=3)["state"] == "offline"
    assert s.daily("RELIANCE") == []


def test_backfill_older_once(tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "state.json").write_text('{"sessions": ["2026-12-03", "2026-12-04"]}')
    asked = []

    def fetch(url):
        asked.append(url)
        if "BhavCopy" in url:
            ymd = url.split("_0_0_0_")[1][:8]
            d = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
            return _zip(BHAV.format(d=d))
        return None
    s = mk.NSEStore(root=tmp_path / "own", seed=seed, fetch=fetch)
    assert s.backfill_older(sessions=3, pause_s=0) == 3
    assert len(s.daily("RELIANCE")) == 3 and s.daily("RELIANCE")[-1]["date"] == "2026-12-02"
    n = len(asked)
    assert s.backfill_older(sessions=3, pause_s=0) == 0 and len(asked) == n      # only once

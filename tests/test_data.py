import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from ema_backtester import data, db
from .helpers import FakeFetcher, pattern_rows, yahoo_frame

LATE = dt.datetime(2026, 12, 19, 18, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def count(conn, sym):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM candles WHERE symbol=%s", (sym,))
        return cur.fetchone()[0]


def status(conn, sym):
    with db.dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM symbols WHERE symbol=%s", (sym,))
        return cur.fetchone()


def test_read_symbols_file_dedupes_and_ignores_comments(tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("# my list\nbse\nMCX  # note\n\nBSE\n  polycab \n")
    assert data.read_symbols_file(str(f)) == ["BSE", "MCX", "POLYCAB"]


def test_symbol_map(tmp_path):
    f = tmp_path / "m.csv"
    f.write_text("# c\nGVT&D,GVT&D.NS\nTI,TI.BO\n")
    assert data.load_symbol_map(str(f)) == {"GVT&D": "GVT&D.NS", "TI": "TI.BO"}
    assert data.load_symbol_map(str(tmp_path / "none.csv")) == {}


def test_clean_drops_bad_rows():
    df = yahoo_frame([(10, 11, 9, 10), (10, 11, 9, 10), (10, 8, 9, 10), (0, 1, 0, 0), (10, 11, 9, 10)])
    df.iloc[1, df.columns.get_loc("close")] = float("nan")
    out = data.clean(df)
    assert len(out) == 2     # NaN row, high<low row and zero-price row removed


def test_drop_incomplete_rules():
    ist = ZoneInfo("Asia/Kolkata")
    df = yahoo_frame([(10, 11, 9, 10)] * 3, start="2026-12-16")     # Wed 16, Thu 17, Fri 18
    assert len(data.drop_incomplete(df, dt.datetime(2026, 12, 18, 12, 0, tzinfo=ist))) == 2   # Friday midday
    assert len(data.drop_incomplete(df, dt.datetime(2026, 12, 18, 16, 0, tzinfo=ist))) == 3   # after the close
    assert len(data.drop_incomplete(df, dt.datetime(2026, 12, 19, 10, 0, tzinfo=ist))) == 3   # Saturday


def test_full_load_then_incremental_adds_only_new_rows(conn):
    rows = pattern_rows()
    full = yahoo_frame(rows)
    data.register_symbols(conn, ["AAA"])
    f = FakeFetcher({"AAA.NS": full.iloc[:60]})
    r = data.update_all(conn, fetcher=f, now=LATE)
    assert r[0]["status"] == "ok" and r[0]["full_refresh"] and count(conn, "AAA") == 60
    assert f.calls == [("AAA.NS", None)]
    v1 = db.data_version(conn)

    f.table["AAA.NS"] = full                      # 5 more bars appear
    r = data.update_all(conn, fetcher=f, now=LATE)
    assert r[0]["rows"] == len(full) - 60 and not r[0]["full_refresh"]
    assert count(conn, "AAA") == len(full)         # no duplicates from the overlap
    assert f.calls[1][1] == (full.index[59] - dt.timedelta(days=10)).date().isoformat()
    s = status(conn, "AAA")
    assert s["status"] == "ok" and s["n_rows"] == len(full) and s["last_date"] == full.index[-1].date()
    assert db.data_version(conn) != v1


def test_unchanged_update_is_a_noop_for_version(conn):
    full = yahoo_frame(pattern_rows())
    data.register_symbols(conn, ["AAA"])
    f = FakeFetcher({"AAA.NS": full})
    data.update_all(conn, fetcher=f, now=LATE)
    v = db.data_version(conn)
    r = data.update_all(conn, fetcher=f, now=LATE)
    assert r[0]["rows"] == 0 and db.data_version(conn) == v


def test_corporate_action_triggers_full_refresh(conn):
    full = yahoo_frame(pattern_rows())
    data.register_symbols(conn, ["AAA"])
    f = FakeFetcher({"AAA.NS": full.iloc[:60]})
    data.update_all(conn, fetcher=f, now=LATE)
    revised = full.copy()
    revised["adj_close"] = revised["close"] * 0.5        # e.g. a 2:1 split revises history
    f.table["AAA.NS"] = revised
    r = data.update_all(conn, fetcher=f, now=LATE)
    assert r[0]["full_refresh"] is True
    assert f.calls[-1] == ("AAA.NS", None)                # whole history was re-downloaded
    assert count(conn, "AAA") == len(full)
    frames = data.load_frames(conn)
    assert frames["AAA"]["Close"].iloc[0] == pytest.approx(50.0)     # old rows rescaled too


def test_failed_symbol_is_recorded_and_others_still_load(conn):
    full = yahoo_frame(pattern_rows())
    data.register_symbols(conn, ["AAA", "BAD", "EMPTY"])
    f = FakeFetcher({"AAA.NS": full, "BAD.NS": data.DataError("Yahoo returned no data for this ticker"),
                     "EMPTY.NS": full.iloc[0:0]})
    res = {r["symbol"]: r for r in data.update_all(conn, fetcher=f, now=LATE)}
    assert res["AAA"]["status"] == "ok" and res["BAD"]["status"] == "error" and res["EMPTY"]["status"] == "error"
    assert status(conn, "BAD")["status"] == "error" and "no data" in status(conn, "BAD")["error"]
    assert status(conn, "AAA")["status"] == "ok"
    assert count(conn, "BAD") == 0


def test_error_after_good_load_keeps_old_data_status(conn):
    full = yahoo_frame(pattern_rows())
    data.register_symbols(conn, ["AAA"])
    f = FakeFetcher({"AAA.NS": full})
    data.update_all(conn, fetcher=f, now=LATE)
    f.table["AAA.NS"] = data.DataError("network down")
    data.update_all(conn, fetcher=f, now=LATE)
    s = status(conn, "AAA")
    assert s["status"] == "ok" and "network down" in s["error"] and count(conn, "AAA") == len(full)


def test_load_frames_applies_adjustment_factor_but_not_to_volume(conn):
    df = yahoo_frame([(100, 110, 90, 105)] * 3, adj_factor=0.5, volume=777)
    data.register_symbols(conn, ["AAA"])
    data.update_all(conn, fetcher=FakeFetcher({"AAA.NS": df}), now=LATE)
    a = data.load_frames(conn)["AAA"].iloc[0]
    assert (a.Open, a.High, a.Low, a.Close, a.Volume) == (50, 55, 45, 52.5, 777)


def test_incomplete_today_not_stored(conn):
    ist = ZoneInfo("Asia/Kolkata")
    df = yahoo_frame([(10, 11, 9, 10)] * 3, start="2026-12-16")
    data.register_symbols(conn, ["AAA"])
    data.update_all(conn, fetcher=FakeFetcher({"AAA.NS": df}), now=dt.datetime(2026, 12, 18, 12, 0, tzinfo=ist))
    assert count(conn, "AAA") == 2

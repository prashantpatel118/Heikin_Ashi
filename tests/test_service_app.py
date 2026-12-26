import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from ema_backtester import data, db
from ema_backtester.app import create_app
from ema_backtester.service import Service
from .helpers import FakeFetcher, pattern_rows, yahoo_frame

LATE = dt.datetime(2026, 12, 19, 18, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
PARAMS = {"candle": "regular", "warmup": 20, "stop_type": "none", "require_green": False}   # the original baseline
NEW = {"candle": "regular", "warmup": 20}                                                    # real defaults: 2.5% stop, green entry


@pytest.fixture()
def loaded(conn, dsn):
    """Three symbols: one with the engineered pattern, one flat, one that fails to download,
    plus one too short to test."""
    rows = pattern_rows()
    flat = [(100, 101, 99, 100)] * 80
    data.register_symbols(conn, ["PATT", "FLAT", "BAD", "SHORT"])
    f = FakeFetcher({"PATT.NS": yahoo_frame(rows), "FLAT.NS": yahoo_frame(flat),
                     "BAD.NS": data.DataError("Yahoo returned no data for this ticker"),
                     "SHORT.NS": yahoo_frame(flat[:15])})
    data.update_all(conn, fetcher=f, now=LATE)
    return Service(dsn), f, conn


def test_backtest_end_to_end_matches_hand_calculation(loaded):
    svc, _, _ = loaded
    r = svc.run_backtest(PARAMS)
    assert r["symbols_tested"] == 2
    t = r["trades"][0]
    idx = yahoo_frame(pattern_rows()).index
    assert t["symbol"] == "PATT" and t["id"] == 1
    assert t["entry_signal_date"] == idx[35].strftime("%Y-%m-%d")
    assert t["entry_date"] == idx[36].strftime("%Y-%m-%d") and t["entry_raw"] == 106
    assert t["exit_date"] == idx[40].strftime("%Y-%m-%d") and t["exit_raw"] == 100
    assert t["exit_reason"] == "red_streak" and t["trigger_dates"] == [d.strftime("%Y-%m-%d") for d in idx[37:40]]
    assert t["qty"] == 471 and t["entry_price"] == 106.15 and t["exit_price"] == 99.9
    assert t["gross"] == -2826.0
    assert r["summary"]["trades"] >= 1 and r["summary"]["net_pnl"] < 0


def test_missing_symbols_are_listed_with_reasons(loaded):
    svc, _, _ = loaded
    r = svc.run_backtest(PARAMS)
    miss = {m["symbol"]: m["reason"] for m in r["missing"]}
    assert "no data" in miss["BAD"].lower() and "only 15 bars" in miss["SHORT"]
    assert set(miss) == {"BAD", "SHORT"}


def test_cache_memory_then_database_then_invalidation(loaded, dsn):
    svc, f, conn = loaded
    a = svc.run_backtest(PARAMS)
    assert a["cached"] is False
    b = svc.run_backtest(PARAMS)
    assert b is a or b["run_id"] == a["run_id"]
    fresh = Service(dsn)                                  # empty memory -> must come from Postgres
    c = fresh.run_backtest(PARAMS)
    assert c["cached"] is True and c["run_id"] == a["run_id"] and c["trades"] == a["trades"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM trades WHERE run_id=%s", (a["run_id"],))
        assert cur.fetchone()[0] == len(a["trades"])
    # a data change creates a new data version -> a new run, no stale result
    more = yahoo_frame(pattern_rows() + [(100, 101, 99, 100)] * 3)
    f.table["PATT.NS"] = more
    data.update_all(conn, fetcher=f, now=LATE)
    d = svc.run_backtest(PARAMS)
    assert d["cached"] is False and d["run_id"] != a["run_id"]
    # different settings -> different run
    e = svc.run_backtest({**PARAMS, "fill_mode": "same_close"})
    assert e["run_id"] not in (a["run_id"], d["run_id"])
    assert e["trades"][0]["entry_date"] == e["trades"][0]["entry_signal_date"]


def test_force_recomputes(loaded):
    svc, _, _ = loaded
    a = svc.run_backtest(PARAMS)
    b = svc.run_backtest(PARAMS, force=True)
    assert b["cached"] is False and b["trades"] == a["trades"]


def test_compare_returns_four_variants(loaded):
    svc, _, _ = loaded
    rows = svc.compare(PARAMS)
    assert [(r["candle"], r["fill_mode"]) for r in rows] == [
        ("HA", "next_open"), ("HA", "same_close"), ("regular", "next_open"), ("regular", "same_close")]
    assert len({r["run_id"] for r in rows}) == 4


def test_chart_payload_contains_trade_window_and_ema(loaded):
    svc, _, _ = loaded
    r = svc.run_backtest(PARAMS)
    c = svc.chart(r["run_id"], 1)
    times = [b["time"] for b in c["regular"]]
    t = c["trade"]
    for d in (t["entry_signal_date"], t["entry_date"], t["exit_date"], *t["trigger_dates"]):
        assert d in times
    assert len(c["ha"]) == len(c["regular"]) == len(c["ema"]) and c["ema_len"] == 20
    with pytest.raises(KeyError):
        svc.chart(r["run_id"], 9999)
    with pytest.raises(KeyError):
        svc.chart(123456, 1)


def test_date_range_param_limits_trades(loaded):
    svc, _, _ = loaded
    idx = yahoo_frame(pattern_rows()).index
    r = svc.run_backtest({**PARAMS, "start_date": idx[50].strftime("%Y-%m-%d")})
    assert r["trades"] == [] or all(t["entry_signal_date"] >= idx[50].strftime("%Y-%m-%d") for t in r["trades"])


# ---------------------------------------------------------------- Flask API
@pytest.fixture()
def client(loaded, dsn):
    app = create_app(dsn)
    app.config["TESTING"] = True
    return app.test_client()


def test_api_meta(client):
    m = client.get("/api/meta").get_json()
    assert m["n_ok"] == 3 and m["n_error"] == 1 and m["defaults"]["ema_len"] == 20
    assert m["spec"]["candle"]["choices"] == ["HA", "regular"] and m["last_data_date"]


def test_api_run_and_chart(client):
    r = client.post("/api/run", json={"params": PARAMS})
    assert r.status_code == 200
    j = r.get_json()
    assert j["summary"]["trades"] >= 1 and j["trades"][0]["id"] == 1
    assert client.get(f"/api/chart/{j['run_id']}/1").get_json()["trade"]["symbol"] == "PATT"
    assert client.get(f"/api/chart/{j['run_id']}/999").status_code == 404


def test_api_validation_errors_are_plain_400s(client):
    r = client.post("/api/run", json={"params": {"ema_len": 1}})
    assert r.status_code == 400 and "ema_len must be at least 2" in r.get_json()["error"]
    r = client.post("/api/run", json={"params": {"candle": "banana"}})
    assert r.status_code == 400 and "candle must be one of" in r.get_json()["error"]
    r = client.post("/api/run", json={"params": {"start_date": "2026-13-45"}})
    assert r.status_code == 400
    r = client.post("/api/run", json={"params": {"start_date": "2026-05-01", "end_date": "2026-01-01"}})
    assert r.status_code == 400 and "on or before" in r.get_json()["error"]


def test_api_compare(client):
    j = client.post("/api/compare", json={"params": PARAMS}).get_json()
    assert len(j["rows"]) == 4


def test_api_index_serves_html(client):
    r = client.get("/")
    assert r.status_code == 200 and b"<html" in r.data.lower()


def test_api_update_runs_in_background(client, monkeypatch):
    import time
    ff = FakeFetcher({"PATT.NS": yahoo_frame(pattern_rows()), "FLAT.NS": yahoo_frame([(100, 101, 99, 100)] * 80),
                      "BAD.NS": data.DataError("still bad"), "SHORT.NS": yahoo_frame([(100, 101, 99, 100)] * 15)})
    monkeypatch.setattr(data, "fetch_yahoo", ff)
    assert client.post("/api/update").get_json()["started"] is True
    for _ in range(100):
        s = client.get("/api/update/status").get_json()
        if not s["running"] and s["finished"]:
            break
        time.sleep(0.05)
    assert s["running"] is False and s["total"] == 4 and any(e["symbol"] == "BAD" for e in s["errors"])
    assert "Updated 3 of 4" in s["message"]


def test_empty_database_gives_empty_run_not_a_crash(conn, dsn):
    svc = Service(dsn)
    r = svc.run_backtest({})
    assert r["trades"] == [] and r["summary"]["trades"] == 0 and r["date_range"] is None


def test_new_defaults_stop_loss_exits_the_pattern_trade(loaded):
    """Entry 106 -> stop 103.35. Bar 37 low 104 holds; bar 38 low 102 touches it."""
    svc, _, _ = loaded
    t = svc.run_backtest(NEW)["trades"][0]
    idx = yahoo_frame(pattern_rows()).index
    assert t["entry_date"] == idx[36].strftime("%Y-%m-%d") and t["entry_raw"] == 106
    assert t["stop"] == 103.35 and t["exit_reason"] == "stop_loss"
    assert t["exit_date"] == idx[38].strftime("%Y-%m-%d") and t["exit_raw"] == 103.35
    assert t["exit_price"] == 103.2                      # 103.35 x 0.999 = 103.24665, rounded down to the tick
    assert t["gross"] == round((103.35 - 106) * 471, 2)  # -1248.15
    assert t["trigger_dates"] == []


def test_stop_comparison_rows(loaded):
    svc, _, _ = loaded
    rows = svc.compare_stops(NEW)
    assert [r["stop_pct"] for r in rows] == [None, 1.5, 2.5, 4.0, 6.0, 8.0]
    assert rows[0]["stopped"] == 0 and rows[2]["stopped"] >= 1
    assert len({r["run_id"] for r in rows}) == 6


def test_api_compare_stop_mode(client):
    j = client.post("/api/compare", json={"params": NEW, "mode": "stop"}).get_json()
    assert len(j["rows"]) == 6 and j["rows"][0]["stop_pct"] is None


def test_run_result_has_xirr_block_and_profit_loss_totals(loaded):
    svc, _, _ = loaded
    r = svc.run_backtest({**PARAMS})
    s, x = r["summary"], r["xirr"]
    assert x["has_data"] and x["flows"] == 2 * s["trades"]
    assert x["net_closed"] == pytest.approx(s["net_pnl"], abs=0.05)
    assert x["peak_capital"] > 0 and x["by_year"] and x["capital_curve"]
    assert s["profit_total"] + s["loss_total"] == pytest.approx(s["net_pnl"], abs=0.05)
    assert s["gross_profit_total"] + s["gross_loss_total"] == pytest.approx(s["gross_pnl"], abs=0.05)
    # gross - slippage - charges = net, as the page shows it
    assert s["gross_pnl"] - s["slippage"] - s["charges"] == pytest.approx(s["net_pnl"], abs=0.05)
    assert svc.run_backtest({**PARAMS, "start_date": "2030-01-01"})["xirr"] == {"has_data": False}


def test_strict_json_converts_nan_to_null():
    from ema_backtester.app import _clean
    assert _clean({"a": float("nan"), "b": [1.0, float("inf")], "c": 2}) == {"a": None, "b": [1.0, None], "c": 2}


def test_saved_results_from_an_older_format_are_not_reused(loaded, dsn):
    """After an upgrade, a result cached by the previous version (no xirr / profit totals) must be recomputed."""
    import json
    from ema_backtester import config, db
    svc, _, conn = loaded
    p = config.validate_params(PARAMS)
    old_version = db.data_version(conn)                       # the key format the previous version used
    with conn.cursor() as cur:
        cur.execute("INSERT INTO runs (params, params_hash, data_version, summary, extra) VALUES (%s,%s,%s,%s,%s)",
                    (json.dumps(p), config.params_hash(p), old_version, "{}", "{}"))
    conn.commit()
    r = svc.run_backtest(PARAMS)
    assert r["cached"] is False and r["xirr"]["has_data"] and "profit_total" in r["summary"]
    assert svc.run_backtest(PARAMS)["run_id"] == r["run_id"]


def test_sell_rule_comparison_rows(loaded):
    svc, _, _ = loaded
    rows = svc.compare_sells(NEW)
    assert len(rows) == 7 and rows[0]["profit_exit"] is False and rows[1]["profit_reds"] == 5 and rows[1]["below_pct"] == 5.0
    assert rows[-1]["below_pct"] == 0.0 and len({r["run_id"] for r in rows}) == 7
    assert all("xirr" in r and "profit_total" in r and "loss_total" in r for r in rows)


def test_api_compare_sell_mode(client):
    j = client.post("/api/compare", json={"params": NEW, "mode": "sell"}).get_json()
    assert len(j["rows"]) == 7 and j["rows"][0]["label"].startswith("Original")


def test_new_sell_settings_validate_and_default(client):
    from ema_backtester import config
    d = config.DEFAULTS
    assert d["profit_exit"] is True and d["profit_reds"] == 5 and d["profit_below_ema_pct"] == 5.0
    assert client.post("/api/run", json={"params": {**NEW, "profit_reds": 1}}).status_code == 400
    assert client.post("/api/run", json={"params": {**NEW, "profit_below_ema_pct": -1}}).status_code == 400
    ok = client.post("/api/run", json={"params": {**NEW, "profit_exit": False}}).get_json()
    assert ok["params"]["profit_exit"] is False

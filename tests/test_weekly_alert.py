import datetime as dt
import os
import sys

import pandas as pd
import pytest

from .helpers import make_df

ROOT = os.path.dirname(os.path.dirname(__file__))
FLAT = [(100, 101, 99, 100)] * 60            # 60 flat weeks


def weeks(rows):
    """One weekly candle per row: five identical weekdays, so each resampled week equals its row exactly."""
    return make_df([r for r in rows for _ in range(5)])


def load_alert(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "x"); monkeypatch.setenv("CHAT_ID", "y"); monkeypatch.delenv("FORCE", raising=False)
    monkeypatch.syspath_prepend(ROOT)
    sys.modules.pop("weekly_alert", None)
    import weekly_alert
    monkeypatch.setitem(weekly_alert.PARAMS, "candle", "regular")          # hand-made data: plain candle colours
    monkeypatch.setattr(weekly_alert.nm, "fetch_nse_names", lambda *a, **k: {})      # never touch the network in tests
    monkeypatch.setattr(weekly_alert.nm, "yahoo_name", lambda sym: "")
    return weekly_alert


def run_alert(monkeypatch, tmp_path, frames, holdings=None, today_offset=1, stop=None, names=None, watch=None, last_from=None):
    da = load_alert(monkeypatch)
    if stop:
        monkeypatch.setattr(da, "STOP_PCT", stop)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("\n".join(watch if watch is not None else [k[:-3] for k in frames]) + "\n")
    if holdings is not None:
        (tmp_path / "holdings.txt").write_text(holdings)
    if names:
        (tmp_path / "company_names.csv").write_text("symbol,name\n" + "\n".join(f"{k},{v}" for k, v in names.items()) + "\n")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    last = max(frames[k].index[-1] for k in (last_from or frames)).date()          # the newest candle the alert will look at
    monkeypatch.setattr(da, "today_ist", lambda: last + dt.timedelta(days=today_offset))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    return "\n".join(sent), da


SELL3 = FLAT + [(101, 102, 100, 103), (103, 104, 100, 101), (101, 102, 98, 99), (99, 100, 96, 97)]   # 3 reds in a row, close 97


def test_defaults_are_weekly_original_rules_with_profit_aware_sell(monkeypatch):
    da = load_alert(monkeypatch)
    assert da.TIMEFRAME == "weekly" and da.BT["warmup"] == 40 and da.STOP_PCT is None
    assert da.PARAMS["ema_len"] == 20 and da.PARAMS["red_count"] == 3 and da.PARAMS["require_green"] is True
    assert da.BT["profit_exit"] is True and da.BT["profit_reds"] == 5 and da.BT["profit_below_ema_pct"] == 5.0


def test_weekly_buy_green_close_above_the_ema(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]                  # green week closing above the EMA
    frames = {"BUYME.NS": weeks(buy), "QUIET.NS": weeks(FLAT), "SHORT.NS": weeks(FLAT[:10])}
    msg, _ = run_alert(monkeypatch, tmp_path, frames)
    assert "Weekly signals v2" in msg and "Week ending:" in msg
    buy_part = msg.split("=== SELL")[0]
    assert "week closed above the 20 EMA on a green candle (1)" in buy_part and "BUYME" in buy_part
    assert "Buy at the next week's open (Monday)" in buy_part and "stop about" not in buy_part
    assert "QUIET" not in msg and "No data for: SHORT" in msg


def test_cross_on_a_red_week_is_reported_but_not_a_buy(monkeypatch, tmp_path):
    rows = FLAT + [(90, 91, 89, 90)] * 5 + [(112, 113, 104, 105)]              # closes above the EMA but below its open
    msg, _ = run_alert(monkeypatch, tmp_path, {"REDX.NS": weeks(rows)})
    assert "REDX" not in msg.split("BUY:")[1].split("\n\n")[0]                    # the BUY list itself is empty
    assert "Crossed above the EMA on a red candle, skipped: REDX" in msg


def test_three_reds_without_a_buy_price_is_a_check(monkeypatch, tmp_path):
    msg, _ = run_alert(monkeypatch, tmp_path, {"SELLME.NS": weeks(SELL3)}, holdings="SELLME\n")
    assert "=== SELL: stocks you hold (0) ===\nnone" in msg
    check = msg.split("=== CHECK your buy price (1) ===")[1]
    assert "SELLME" in check and "3 reds: sell if you are at a loss; if in profit wait for 5 reds or a close 5% below the EMA" in check


def test_three_reds_at_a_loss_is_a_sell(monkeypatch, tmp_path):
    msg, _ = run_alert(monkeypatch, tmp_path, {"LOSS.NS": weeks(SELL3)}, holdings="LOSS,105\n")
    assert "3 reds and at a loss (close 97.00, your buy 105.00)" in msg.split("=== SELL: stocks you hold (1) ===")[1]
    assert "HOLD" not in msg and "CHECK your buy price" not in msg


def test_three_reds_in_profit_is_a_wait(monkeypatch, tmp_path):
    msg, _ = run_alert(monkeypatch, tmp_path, {"WIN.NS": weeks(SELL3)}, holdings="WIN,90\n")
    assert "=== SELL: stocks you hold (0) ===\nnone" in msg
    assert "3 reds, in profit (+7.8%): holding until 5 reds or a close 5% below the EMA" in msg.split("=== HOLD: in profit, waiting (1) ===")[1]


def test_five_reds_sell_in_profit_or_not(monkeypatch, tmp_path):
    five = FLAT + [(101, 102, 100, 103), (103, 104, 100, 102), (102, 103, 99, 101.5), (101.5, 102, 99, 101), (101, 101.5, 99.5, 100.5), (100.5, 101, 99.5, 100)]
    msg, _ = run_alert(monkeypatch, tmp_path, {"FIVE.NS": weeks(five)}, holdings="FIVE,90\n")
    assert "5 reds in a row, in profit: the wait is over" in msg.split("=== SELL: stocks you hold (1) ===")[1]
    msg2, _ = run_alert(monkeypatch, tmp_path, {"FIVE.NS": weeks(five)}, holdings="FIVE\n")
    assert "5 reds in a row" in msg2.split("=== SELL: stocks you hold (1) ===")[1] and "CHECK your buy price" not in msg2


def test_far_below_the_ema_sells_even_in_profit(monkeypatch, tmp_path):
    drop = FLAT + [(101, 102, 100, 103), (103, 103, 98, 99), (99, 99.5, 95, 96), (96, 96.5, 92, 93)]
    msg, _ = run_alert(monkeypatch, tmp_path, {"DROP.NS": weeks(drop)}, holdings="DROP,80\n")
    assert "more than 5% below the EMA" in msg.split("=== SELL: stocks you hold (1) ===")[1]


def test_holdings_list_limits_the_sell_section(monkeypatch, tmp_path):
    msg, _ = run_alert(monkeypatch, tmp_path, {"SELLA.NS": weeks(SELL3), "SELLB.NS": weeks(SELL3)}, holdings="SELLA\n")
    assert "SELLA" in msg and "SELLB" not in msg


def test_stale_candle_sends_nothing_unless_forced(monkeypatch, tmp_path, capsys):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    msg, da = run_alert(monkeypatch, tmp_path, {"BUYME.NS": weeks(buy)}, today_offset=20)
    assert msg == "" and "nothing new" in capsys.readouterr().out
    monkeypatch.setenv("FORCE", "1")
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    assert sent and "BUYME" in sent[0]


def test_stop_section_only_when_a_stop_is_configured(monkeypatch, tmp_path):
    held = FLAT + [(100, 100.5, 96, 98)]                                       # this week's low 96
    frames = {"HELD.NS": weeks(held), "SAFE.NS": weeks(FLAT + [(100, 101, 98, 100)])}
    msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings="HELD,100\nSAFE,100\n", stop=2.5)
    assert "STOP-LOSS touched this week (1)" in msg and "HELD  entry 100.00  stop 97.50  week low 96.00" in msg
    assert "SAFE" not in msg.split("STOP-LOSS")[1]
    msg2, _ = run_alert(monkeypatch, tmp_path, frames, holdings="HELD,100\nSAFE,100\n")                  # default: no stop
    assert "STOP-LOSS" not in msg2


def test_download_failure_is_reported(monkeypatch, tmp_path):
    da = load_alert(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("AAA\n")
    def boom(*a, **k): raise RuntimeError("network down")
    monkeypatch.setattr(da.yf, "download", boom)
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    with pytest.raises(SystemExit):
        da.main()
    assert "network down" in sent[0] and "Weekly alert failed" in sent[0]


def test_sell_advice_branches_directly(monkeypatch):
    da = load_alert(monkeypatch)
    r = lambda s, close, ema: {"streak": s, "close": close, "ema": ema, "three_red": s == 3, "red_from": dt.datetime(2026, 1, 5)}
    adv = da.sell_advice
    assert adv(r(2, 90, 100), 100) is None
    assert adv(r(3, 100, 100), 100)[0] == "SELL"                                # break-even counts as not in profit
    assert adv(r(4, 110, 112), 100)[0] == "WAIT" and adv(r(5, 110, 112), 100)[0] == "SELL"
    assert adv(r(3, 90, 100), 80)[0] == "SELL"                                  # 90 is below 95 (5% under the EMA)
    assert adv(r(3, 101, 100), None)[0] == "CHECK" and adv(r(6, 101, 100), None)[0] == "SELL"
    monkeypatch.setitem(da.BT, "profit_exit", False)                            # original rule: sell at exactly the 3rd red
    assert adv(r(3, 110, 112), 100)[0] == "SELL" and adv(r(4, 110, 112), 100) is None


# ---------------------------------------------------------------- sell alerts only for stocks you hold
def test_no_holdings_means_no_sell_alerts_but_buys_still_come(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    frames = {"BUYME.NS": weeks(buy), "SELLME.NS": weeks(SELL3)}
    for holdings in (None, ""):                                                  # no file at all, and an empty file
        msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings=holdings)
        assert "BUYME" in msg.split("Sell alerts are off")[0]
        assert "Sell alerts are off: holdings.txt is missing or empty" in msg
        assert "SELLME" not in msg and "=== SELL" not in msg and "CHECK your buy price" not in msg and "HOLD:" not in msg
        if holdings is None and (tmp_path / "holdings.txt").exists():
            (tmp_path / "holdings.txt").unlink()


def test_only_the_stocks_you_hold_get_sell_alerts(monkeypatch, tmp_path):
    frames = {"HELD.NS": weeks(SELL3), "OTHER.NS": weeks(SELL3), "QUIET.NS": weeks(FLAT)}
    msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings="HELD,105\n")
    assert "HELD" in msg.split("=== SELL: stocks you hold (1) ===")[1] and "OTHER" not in msg and "QUIET" not in msg


def test_a_holding_outside_the_watchlist_is_still_checked_for_sell(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    frames = {"WATCH.NS": weeks(FLAT), "HELDONLY.NS": weeks(SELL3), "NOTHELD.NS": weeks(buy)}
    msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings="HELDONLY,105\n", watch=["WATCH"], last_from=["WATCH.NS", "HELDONLY.NS"])
    assert "3 reds and at a loss" in msg.split("=== SELL: stocks you hold (1) ===")[1] and "HELDONLY" in msg
    assert "NOTHELD" not in msg                                                  # not in the watchlist: no BUY for it


def test_buy_for_a_stock_you_already_hold_is_marked(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    msg, _ = run_alert(monkeypatch, tmp_path, {"BUYME.NS": weeks(buy)}, holdings="BUYME,100\n")
    assert "[you already hold this]" in msg.split("=== SELL")[0]


# ---------------------------------------------------------------- real company names
def test_company_names_replace_symbols_everywhere(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    redx = FLAT + [(90, 91, 89, 90)] * 5 + [(112, 113, 104, 105)]
    frames = {"AADHARHFC.NS": weeks(buy), "REDX.NS": weeks(redx), "LOSSY.NS": weeks(SELL3)}
    names = {"AADHARHFC": "Aadhar Housing Finance", "REDX": "Red Cross Industries", "LOSSY": "Lossy Metals"}
    msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings="LOSSY,105\n", names=names)
    assert "Aadhar Housing Finance  Close" in msg and "AADHARHFC" not in msg
    assert "Lossy Metals  Close" in msg and "LOSSY" not in msg
    assert "skipped: Red Cross Industries" in msg and "REDX" not in msg


def test_show_symbol_option(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    da = load_alert(monkeypatch)
    monkeypatch.setattr(da, "SHOW_SYMBOL", True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("AADHARHFC\n")
    (tmp_path / "company_names.csv").write_text("symbol,name\nAADHARHFC,Aadhar Housing Finance\n")
    frames = {"AADHARHFC.NS": weeks(buy)}
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    monkeypatch.setattr(da, "today_ist", lambda: frames["AADHARHFC.NS"].index[-1].date() + dt.timedelta(days=1))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    assert "Aadhar Housing Finance (AADHARHFC)  Close" in sent[0]


def test_names_missing_from_the_file_come_from_nses_list_and_unknown_ones_stay_symbols(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    frames = {"FROMNSE.NS": weeks(buy), "NONAME.NS": weeks(buy)}
    da = load_alert(monkeypatch)
    monkeypatch.setattr(da.nm, "fetch_nse_names", lambda *a, **k: {"FROMNSE": "From Nse Industries"})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("FROMNSE\nNONAME\n")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    monkeypatch.setattr(da, "today_ist", lambda: frames["FROMNSE.NS"].index[-1].date() + dt.timedelta(days=1))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    assert "From Nse Industries  Close" in sent[0] and "NONAME  Close" in sent[0]


def test_holdings_can_be_typed_as_company_names(monkeypatch, tmp_path):
    names = {"LOSSY": "Lossy Metals", "OTHER": "Other Co"}
    frames = {"LOSSY.NS": weeks(SELL3), "OTHER.NS": weeks(SELL3)}
    msg, _ = run_alert(monkeypatch, tmp_path, frames, holdings="Lossy Metals Ltd.,105\n", names=names, watch=["OTHER"])
    sell = msg.split("=== SELL: stocks you hold (1) ===")[1]
    assert "Lossy Metals  Close" in sell and "3 reds and at a loss (close 97.00, your buy 105.00)" in sell and "Other Co" not in sell


def test_unrecognised_holding_is_reported(monkeypatch, tmp_path):
    msg, _ = run_alert(monkeypatch, tmp_path, {"AAA.NS": weeks(FLAT)}, holdings="Nonsense Corp,10\n", watch=["AAA"])
    assert "holdings.txt: no price data for NONSENSE CORP" in msg and "not recognised" in msg


def test_yahoo_is_asked_only_for_stocks_that_appear_in_the_message(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    frames = {"BUYME.NS": weeks(buy), "Q1.NS": weeks(FLAT), "Q2.NS": weeks(FLAT), "Q3.NS": weeks(FLAT)}
    da = load_alert(monkeypatch)
    asked = []
    monkeypatch.setattr(da.nm, "yahoo_name", lambda sym: asked.append(sym) or {"BUYME": "Buy Me Industries"}.get(sym, ""))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("BUYME\nQ1\nQ2\nQ3\n")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    monkeypatch.setattr(da, "today_ist", lambda: frames["BUYME.NS"].index[-1].date() + dt.timedelta(days=1))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    assert asked == ["BUYME"]                                                    # three quiet stocks cost no lookups
    assert "Buy Me Industries  Close" in sent[0]


def test_yahoo_lookups_are_capped_and_failures_keep_the_symbol(monkeypatch, tmp_path):
    buy = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    frames = {f"S{i}.NS": weeks(buy) for i in range(5)}
    da = load_alert(monkeypatch)
    monkeypatch.setattr(da, "MAX_YAHOO_LOOKUPS", 2)
    asked = []
    monkeypatch.setattr(da.nm, "yahoo_name", lambda sym: asked.append(sym) or "")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("\n".join(f"S{i}" for i in range(5)) + "\n")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    monkeypatch.setattr(da, "today_ist", lambda: frames["S0.NS"].index[-1].date() + dt.timedelta(days=1))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    assert len(asked) == 2 and all(f"S{i}  Close" in sent[0] for i in range(5))


def test_a_week_with_a_market_holiday_on_friday_still_gets_its_saturday_alert(monkeypatch, tmp_path):
    """Data ends on Thursday (Friday was a holiday). On Saturday the week is over, so its signals must be sent."""
    buy = FLAT + [(90, 91, 89, 90)] * 5
    last_week = [(95, 106, 94, 105)] * 4                                           # Mon-Thu only: a green cross week
    daily = pd.concat([weeks(buy), make_df(last_week, start=(weeks(buy).index[-1] + pd.offsets.BDay(1)).strftime("%Y-%m-%d"))])
    da = load_alert(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("HOLIDAY\n")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat({"HOLIDAY.NS": daily}, axis=1))
    thursday = daily.index[-1].date()
    assert daily.index[-1].weekday() == 3
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    monkeypatch.setattr(da, "today_ist", lambda: thursday + dt.timedelta(days=2))       # Saturday
    da.main()
    assert sent and "HOLIDAY  Close 105.00" in sent[0]
    sent.clear()
    monkeypatch.setattr(da, "today_ist", lambda: thursday)                              # a Thursday run: the week is not over
    da.main()
    assert not sent or "HOLIDAY  Close 105.00" not in sent[0]

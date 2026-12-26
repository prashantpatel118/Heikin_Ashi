import os
import sys

import pandas as pd
import pytest

from .helpers import make_df

ROOT = os.path.dirname(os.path.dirname(__file__))
FLAT = [(100, 101, 99, 100)] * 70


def load_alert(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "x"); monkeypatch.setenv("CHAT_ID", "y")
    monkeypatch.syspath_prepend(ROOT)
    sys.modules.pop("daily_alert", None)
    import daily_alert
    return daily_alert


def run_alert(monkeypatch, tmp_path, frames, holdings=None):
    da = load_alert(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("\n".join(k[:-3] for k in frames) + "\n")
    if holdings:
        (tmp_path / "holdings.txt").write_text(holdings)
    monkeypatch.setitem(da.PARAMS, "candle", "regular")
    monkeypatch.setattr(da.yf, "download", lambda *a, **k: pd.concat(frames, axis=1))
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    da.main()
    return "\n".join(sent)


def test_buy_sell_sections_and_stop_reference(monkeypatch, tmp_path):
    buy_rows = FLAT + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]                      # green cross on the last bar
    sell_rows = FLAT + [(101, 102, 100, 103), (103, 104, 100, 101), (101, 102, 98, 99), (99, 100, 96, 97)]
    frames = {"BUYME.NS": make_df(buy_rows), "SELLME.NS": make_df(sell_rows), "QUIET.NS": make_df(FLAT),
              "SHORT.NS": make_df(FLAT[:20])}
    msg = run_alert(monkeypatch, tmp_path, frames)
    assert "Daily signals v4" in msg and "on a green candle" in msg
    buy_part, sell_part = msg.split("=== SELL")
    assert "BUYME" in buy_part and "SELLME" not in buy_part and "Enter at the next open" in buy_part
    assert "stop about 102.35 (2.5% below your fill)" in buy_part      # 105 x 0.975 = 102.375 -> tick 102.35
    assert "SELLME" in sell_part.split("No data for")[0] and "BUYME" not in sell_part
    check_part = msg.split("=== CHECK your buy price")[1]                          # 3 reds, buy price unknown -> a check, not a sell
    assert "SELLME" in check_part and "3 reds: sell if you are at a loss; if in profit wait for 5 reds or a close 5% below the EMA" in check_part
    assert "QUIET" not in msg and "No data for: SHORT" in msg


def test_cross_on_red_candle_is_reported_but_not_a_buy(monkeypatch, tmp_path):
    rows = FLAT + [(90, 91, 89, 90)] * 5 + [(112, 113, 104, 105)]       # crosses up but closes below its open
    msg = run_alert(monkeypatch, tmp_path, {"REDX.NS": make_df(rows)})
    buy_part = msg.split("=== SELL")[0]
    assert "REDX" not in buy_part.split("BUY:")[1]
    assert "Crossed above the EMA on a red candle, skipped: REDX" in msg


def test_stop_loss_alert_for_holdings_with_entry_price(monkeypatch, tmp_path):
    rows = FLAT + [(100, 101, 99, 100)] * 3 + [(99, 99.5, 96, 98)]       # last day's low 96 <= 100 x 0.975 = 97.5
    frames = {"HELD.NS": make_df(rows), "SAFE.NS": make_df(FLAT + [(100, 101, 98, 100)] * 4)}
    msg = run_alert(monkeypatch, tmp_path, frames, holdings="HELD,100\nSAFE,100\n")
    assert "STOP-LOSS touched today (1)" in msg
    stop_part = msg.split("STOP-LOSS touched today")[1]
    assert "HELD  entry 100.00  stop 97.50  day low 96.00" in stop_part and "SAFE" not in stop_part


def test_holdings_without_price_still_filter_sells_and_do_not_crash(monkeypatch, tmp_path):
    sell_rows = FLAT + [(101, 102, 100, 103), (103, 104, 100, 101), (101, 102, 98, 99), (99, 100, 96, 97)]
    frames = {"SELLA.NS": make_df(sell_rows), "SELLB.NS": make_df(sell_rows)}
    msg = run_alert(monkeypatch, tmp_path, frames, holdings="SELLA\n")
    assert "SELLA" in msg and "SELLB" not in msg and "STOP-LOSS" not in msg


def test_live_alert_reports_download_failure(monkeypatch, tmp_path):
    da = load_alert(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_stocks.txt").write_text("AAA\n")
    def boom(*a, **k): raise RuntimeError("network down")
    monkeypatch.setattr(da.yf, "download", boom)
    sent = []
    monkeypatch.setattr(da.requests, "post", lambda url, data=None, timeout=None: sent.append(data["text"]))
    with pytest.raises(SystemExit):
        da.main()
    assert "network down" in sent[0]


SELL3 = FLAT + [(101, 102, 100, 103), (103, 104, 100, 101), (101, 102, 98, 99), (99, 100, 96, 97)]     # 3 reds in a row, close 97


def test_three_reds_with_a_buy_price_at_a_loss_is_a_sell(monkeypatch, tmp_path):
    msg = run_alert(monkeypatch, tmp_path, {"LOSS.NS": make_df(SELL3)}, holdings="LOSS,105\n")
    sell_part = msg.split("=== SELL (1) ===")[1]
    assert "LOSS" in sell_part and "3 reds and at a loss (close 97.00, your buy 105.00)" in sell_part
    assert "CHECK your buy price" not in msg and "HOLD" not in msg


def test_three_reds_in_profit_is_a_wait_not_a_sell(monkeypatch, tmp_path):
    msg = run_alert(monkeypatch, tmp_path, {"WIN.NS": make_df(SELL3)}, holdings="WIN,90\n")
    assert "=== SELL (0) ===\nnone" in msg
    wait_part = msg.split("=== HOLD: in profit, waiting (1) ===")[1]
    assert "WIN" in wait_part and "3 reds, in profit (+7.8%): holding until 5 reds or a close 5% below the EMA" in wait_part


def test_five_reds_sell_whether_or_not_you_are_in_profit(monkeypatch, tmp_path):
    five = FLAT + [(101, 102, 100, 103), (103, 104, 100, 102), (102, 103, 99, 101.5), (101.5, 102, 99, 101), (101, 101.5, 99.5, 100.5), (100.5, 101, 99.5, 100)]
    msg = run_alert(monkeypatch, tmp_path, {"FIVE.NS": make_df(five)}, holdings="FIVE,90\n")
    assert "FIVE" in msg.split("=== SELL (1) ===")[1] and "5 reds in a row, in profit: the wait is over" in msg
    msg2 = run_alert(monkeypatch, tmp_path, {"FIVE.NS": make_df(five)})                       # no buy price known
    assert "5 reds in a row" in msg2.split("=== SELL (1) ===")[1] and "CHECK your buy price" not in msg2


def test_three_reds_far_below_the_ema_sell_even_in_profit(monkeypatch, tmp_path):
    drop = FLAT + [(101, 102, 100, 103), (103, 103, 98, 99), (99, 99.5, 95, 96), (96, 96.5, 92, 93)]        # close 93, EMA about 99.5
    msg = run_alert(monkeypatch, tmp_path, {"DROP.NS": make_df(drop)}, holdings="DROP,80\n")
    assert "DROP" in msg.split("=== SELL (1) ===")[1] and "more than 5% below the EMA" in msg


def test_sell_advice_branches_directly(monkeypatch):
    da = load_alert(monkeypatch)
    import datetime as _dt
    r = lambda s, close, ema: {"streak": s, "close": close, "ema": ema, "three_red": s == 3, "red_from": _dt.datetime(2026, 1, 5)}
    adv = da.sell_advice
    assert adv(r(2, 90, 100), 100) is None                                        # fewer than 3 reds: nothing
    assert adv(r(3, 100, 100), 100)[0] == "SELL"                                  # equal to the buy price counts as not in profit
    assert adv(r(4, 110, 112), 100)[0] == "WAIT"
    assert adv(r(5, 110, 112), 100)[0] == "SELL"
    assert adv(r(3, 90, 100), 80)[0] == "SELL"                                    # 90 < 95: far below the EMA
    assert adv(r(3, 101, 100), None)[0] == "CHECK"
    assert adv(r(6, 101, 100), None)[0] == "SELL"
    monkeypatch.setitem(da.BT, "profit_exit", False)                              # the original rule: sell at exactly the 3rd red
    assert adv(r(3, 110, 112), 100)[0] == "SELL" and adv(r(4, 110, 112), 100) is None

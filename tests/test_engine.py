import pytest

from ema_backtester import engine
from ema_backtester.signals import compute_signals
from .helpers import make_df, manual_sig, P, flat_df


def run(df, buy=(), sell=(), **kw):
    p = P(**kw)
    return engine.simulate("TEST", df, manual_sig(df, buy, sell), p)


def ramp(n=12):
    """Bars: open = 100+i, close = 100.5+i."""
    return make_df([(100 + i, 102 + i, 99 + i, 100.5 + i) for i in range(n)])


def test_next_open_fill_is_the_bar_after_the_signal():
    df = ramp()
    trades, pending, _ = run(df, buy=[2], sell=[5])
    t = trades[0]
    assert t["entry_date"] == df.index[3].strftime("%Y-%m-%d") and t["entry_raw"] == df.Open.iloc[3]
    assert t["exit_date"] == df.index[6].strftime("%Y-%m-%d") and t["exit_raw"] == df.Open.iloc[6]
    assert t["exit_reason"] == "red_streak" and t["status"] == "closed" and t["bars_held"] == 3
    assert t["entry_signal_date"] == df.index[2].strftime("%Y-%m-%d")
    assert t["trigger_dates"] == [d.strftime("%Y-%m-%d") for d in df.index[3:6]]
    assert pending == []


def test_same_close_fill():
    df = ramp()
    t = run(df, buy=[2], sell=[5], fill_mode="same_close")[0][0]
    assert t["entry_raw"] == df.Close.iloc[2] and t["exit_raw"] == df.Close.iloc[5]
    assert t["entry_date"] == df.index[2].strftime("%Y-%m-%d")


def test_signal_on_last_bar_is_pending_not_filled():
    df = ramp()
    trades, pending, _ = run(df, buy=[len(df) - 1])
    assert trades == [] and pending[0]["side"] == "BUY"


def test_exit_signal_on_last_bar_leaves_position_open_and_pending():
    df = ramp()
    trades, pending, _ = run(df, buy=[2], sell=[len(df) - 1])
    assert trades[0]["status"] == "open" and pending[0]["side"] == "SELL"


def test_open_position_marked_to_last_close():
    df = ramp()
    t = run(df, buy=[2])[0][0]
    assert t["status"] == "open" and t["exit_reason"] == "open"
    assert t["exit_raw"] == df.Close.iloc[-1] and t["exit_date"] == df.index[-1].strftime("%Y-%m-%d")
    assert t["whipsaw"] is False


def test_buy_while_in_position_and_sell_while_flat_are_ignored():
    df = ramp()
    trades, _, _ = run(df, buy=[2, 4], sell=[1])
    assert len(trades) == 1 and trades[0]["entry_date"] == df.index[3].strftime("%Y-%m-%d")


def test_same_bar_exit_and_buy_default_ignores_buy():
    df = ramp(16)
    trades, _, _ = run(df, buy=[2, 8], sell=[8])
    assert len(trades) == 1 and trades[0]["exit_date"] == df.index[9].strftime("%Y-%m-%d")


def test_same_bar_exit_and_buy_reentry_when_toggle_off():
    df = ramp(16)
    trades, _, _ = run(df, buy=[2, 8], sell=[8], ignore_buy_on_exit_bar=False)
    assert len(trades) == 2
    assert trades[0]["exit_date"] == trades[1]["entry_date"] == df.index[9].strftime("%Y-%m-%d")
    assert [t["trade_no"] for t in trades] == [1, 2]


def test_quantity_from_amount_and_gross_net_identity():
    df = ramp()
    t = run(df, buy=[2], sell=[5], amount=50000)[0][0]
    bf = t["entry_price"]
    assert t["qty"] == int(50000 // bf)
    assert t["gross"] == pytest.approx((t["exit_raw"] - t["entry_raw"]) * t["qty"], abs=0.01)
    expect_net = t["gross"] - t["slippage"] - t["charges"]["total"]
    assert t["net"] == pytest.approx(expect_net, abs=0.02)
    assert t["net"] == pytest.approx((t["exit_price"] - t["entry_price"]) * t["qty"] - t["charges"]["total"], abs=0.01)


def test_fixed_quantity_sizing():
    df = ramp()
    assert run(df, buy=[2], sell=[5], sizing="qty", qty=7)[0][0]["qty"] == 7


def test_amount_too_small_is_skipped_not_traded():
    df = ramp()
    trades, _, skipped = run(df, buy=[2], sell=[5], amount=50)
    assert trades == [] and skipped and "too small" in skipped[0]["reason"]


def test_stop_intrabar_fills_at_stop_price():
    rows = [(100, 101, 99, 100)] * 4
    rows += [(106, 107, 105, 106),            # entry bar (signal bar 3 -> fills open of bar 4)
             (105, 106, 100, 104),            # low 100 <= stop 100.7 -> stop fill
             (104, 105, 103, 104)]
    df = make_df(rows)
    t = run(df, buy=[3], stop_type="pct", stop_pct=5)[0][0]
    assert t["exit_reason"] == "stop_loss" and t["stop"] == 100.7
    assert t["exit_raw"] == 100.7 and t["exit_date"] == df.index[5].strftime("%Y-%m-%d")


def test_stop_gap_down_fills_at_open_not_stop():
    rows = [(100, 101, 99, 100)] * 4
    rows += [(106, 107, 105, 106), (98, 99, 97, 98), (98, 99, 97, 98)]
    df = make_df(rows)
    t = run(df, buy=[3], stop_type="pct", stop_pct=5)[0][0]
    assert t["exit_reason"] == "stop_loss" and t["exit_raw"] == 98


def test_stop_can_trigger_on_entry_bar_for_next_open():
    rows = [(100, 101, 99, 100)] * 4 + [(106, 107, 99, 100), (100, 101, 99, 100)]
    df = make_df(rows)
    t = run(df, buy=[3], stop_type="pct", stop_pct=5)[0][0]
    assert t["entry_date"] == t["exit_date"] and t["exit_reason"] == "stop_loss"
    assert t["net"] < 0 and t["whipsaw"] is True


def test_stop_not_checked_on_same_close_entry_bar():
    rows = [(100, 101, 99, 100)] * 3 + [(106, 107, 50, 106), (106, 107, 105, 106)]
    df = make_df(rows)
    trades, _, _ = run(df, buy=[3], fill_mode="same_close", stop_type="pct", stop_pct=5)
    assert trades[0]["exit_reason"] == "open"        # the wick on the entry bar happened BEFORE the close fill


def test_atr_stop():
    rows = [(100, 101, 99, 100)] * 4 + [(106, 107, 105, 106), (105, 106, 90, 100), (100, 101, 99, 100)]
    df = make_df(rows)
    sig = manual_sig(df, buy_idx=[3], atr=2.0)
    t = engine.simulate("T", df, sig, P(stop_type="atr", stop_atr=2.0))[0][0]
    assert t["stop"] == 102.0 and t["exit_raw"] == 102.0     # 106 - 2*2


def test_whipsaw_flag_and_loss():
    rows = [(100, 101, 99, 100)] * 3 + [(110, 111, 109, 110), (110, 111, 99, 100), (100, 101, 90, 95), (95, 96, 90, 92)]
    df = make_df(rows)
    t = run(df, buy=[2], sell=[4])[0][0]
    assert t["net"] < 0 and t["bars_held"] == 2 and t["whipsaw"] is True


def test_trade_numbers_increment_per_symbol():
    df = ramp(20)
    trades, _, _ = run(df, buy=[1, 9], sell=[5, 13])
    assert [t["trade_no"] for t in trades] == [1, 2]


def test_backtest_symbol_date_range_masks_signals():
    rows = [(100, 101, 99, 100)] * 10 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)] + [(106, 108, 105, 107)] * 4
    df = make_df(rows)
    p = P(candle="regular", warmup=0)
    assert len(engine.backtest_symbol("T", df, p)[0]) == 1
    late = df.index[17].strftime("%Y-%m-%d")
    assert engine.backtest_symbol("T", df, P(candle="regular", warmup=0, start_date=late))[0] == []
    early_end = df.index[14].strftime("%Y-%m-%d")
    assert engine.backtest_symbol("T", df, P(candle="regular", warmup=0, end_date=early_end))[0] == []


def test_end_to_end_real_indicators_regular_candles():
    rows = [(100, 101, 99, 100)] * 10 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105), (106, 108, 105, 107)]
    rows += [(107, 108, 104, 105), (105, 106, 102, 103), (103, 104, 100, 101)] + [(100, 101, 99, 100)] * 4
    df = make_df(rows)
    trades, pending, _ = engine.backtest_symbol("T", df, P(candle="regular", warmup=0))
    t = trades[0]
    assert t["entry_signal_date"] == df.index[15].strftime("%Y-%m-%d")
    assert t["entry_raw"] == 106 and t["exit_raw"] == 100 and t["exit_reason"] == "red_streak"
    assert t["trigger_dates"] == [d.strftime("%Y-%m-%d") for d in df.index[17:20]]


def test_signal_cache_gives_identical_results_and_respects_changes():
    from .helpers import random_df
    df = random_df(400, 3)
    p = P(candle="regular", warmup=20)
    a = engine.backtest_symbol("X", df, p)
    assert engine.backtest_symbol("X", df, p) == a                         # second call is served from the cache
    assert engine.backtest_symbol("X", df, P(candle="regular", warmup=20, red_count=2)) != a   # signal setting -> new key
    assert engine.backtest_symbol("X", df, P(candle="regular", warmup=20, stop_type="pct", stop_pct=1.0)) != a
    df2 = df.copy(); df2.iloc[-1, df2.columns.get_loc("Close")] += 5      # different prices -> different fingerprint
    s2 = engine._signals_cached("X", df2, p)
    assert s2 is not engine._signals_cached("X", df, p)
    assert engine.backtest_symbol("X", df, p) == a


# ---------------------------------------------------------------- profit-aware sell rule
def flat_path(prices):
    """One flat candle per price, so a bar's open and close are the same number."""
    return make_df([(x, x, x, x) for x in prices])


def dyn(prices, streak, ema=None, buy=(1,), **kw):
    df = flat_path(prices)
    sig = manual_sig(df, buy_idx=buy)
    sig["streak"] = [float(x) for x in streak]
    sig["ema"] = ema if ema is not None else [100.0] * len(prices)
    return df, engine.simulate("T", df, sig, P(profit_exit=True, red_count=3, profit_reds=5, profit_below_ema_pct=5.0, **kw))


def D(df, i):
    return df.index[i].strftime("%Y-%m-%d")


def test_loss_at_the_third_red_sells_next_open():
    df, (tr, pend, _) = dyn([100, 100, 100, 98, 97, 96, 95, 95, 95], [0, 0, 0, 1, 2, 3, 4, 0, 0])
    t = tr[0]
    assert t["entry_raw"] == 100 and t["exit_reason"] == "red_streak" and t["exit_raw"] == 95
    assert t["exit_date"] == D(df, 6) and t["exit_signal_date"] == D(df, 5)
    assert t["trigger_dates"] == [D(df, 3), D(df, 4), D(df, 5)]


def test_profit_at_third_red_waits_for_the_fifth_red():
    df, (tr, _, _) = dyn([100, 100, 100, 110, 109, 108, 107, 106, 105, 105], [0, 0, 0, 1, 2, 3, 4, 5, 0, 0])
    t = tr[0]
    assert t["exit_reason"] == "red_streak_profit" and t["exit_signal_date"] == D(df, 7)
    assert t["exit_date"] == D(df, 8) and t["exit_raw"] == 105 and t["net"] > 0
    assert t["trigger_dates"] == [D(df, k) for k in range(3, 8)]               # all five red candles


def test_profit_exits_early_when_close_is_five_percent_below_the_ema():
    # EMA drifts up; entry at 100. Bar 5 (3rd red): 120 is not below 125 x 0.95 = 118.75 -> hold. Bar 6: 117 < 126 x 0.95 = 119.7 -> sell.
    df, (tr, _, _) = dyn([100, 100, 100, 130, 125, 120, 117, 116, 116],
                         [0, 0, 0, 1, 2, 3, 4, 5, 0], ema=[100, 100, 100, 110, 120, 125, 126, 126, 126])
    t = tr[0]
    assert t["exit_reason"] == "below_ema" and t["exit_signal_date"] == D(df, 6) and t["exit_raw"] == 116
    assert len(t["trigger_dates"]) == 4


def test_below_ema_condition_can_be_switched_off():
    df, (tr, _, _) = dyn([100, 100, 100, 130, 125, 120, 117, 116, 116, 116],
                         [0, 0, 0, 1, 2, 3, 4, 5, 0, 0], ema=[100, 100, 100, 110, 120, 125, 126, 126, 126, 126],
                         )
    assert tr[0]["exit_reason"] == "below_ema"
    df2 = flat_path([100, 100, 100, 130, 125, 120, 117, 116, 116, 116])
    sig = manual_sig(df2, buy_idx=[1]); sig["streak"] = [0.0, 0, 0, 1, 2, 3, 4, 5, 0, 0]; sig["ema"] = [100, 100, 100, 110, 120, 125, 126, 126, 126, 126]
    t = engine.simulate("T", df2, sig, P(profit_exit=True, profit_reds=5, profit_below_ema_pct=0))[0][0]
    assert t["exit_reason"] == "red_streak_profit" and t["exit_signal_date"] == D(df2, 7)


def test_profit_that_turns_into_loss_during_the_streak_sells_at_once():
    df, (tr, _, _) = dyn([100, 100, 100, 105, 103, 101, 99, 98, 98], [0, 0, 0, 1, 2, 3, 4, 5, 0])
    t = tr[0]
    assert t["exit_reason"] == "red_streak" and t["exit_signal_date"] == D(df, 6) and t["exit_raw"] == 98
    assert len(t["trigger_dates"]) == 4


def test_a_green_candle_resets_the_wait():
    prices = [100, 100, 100, 110, 109, 108, 112, 111, 110, 99, 99, 99]
    streak = [0, 0, 0, 1, 2, 3, 0, 1, 2, 3, 0, 0]
    df, (tr, _, _) = dyn(prices, streak)
    t = tr[0]
    assert t["exit_signal_date"] == D(df, 9) and t["exit_reason"] == "red_streak"       # new streak of 3, now at a loss
    assert t["exit_date"] == D(df, 10)


def test_break_even_counts_as_not_in_profit():
    df, (tr, _, _) = dyn([100, 100, 100, 101, 100.5, 100, 100, 100], [0, 0, 0, 1, 2, 3, 0, 0])
    assert tr[0]["exit_reason"] == "red_streak" and tr[0]["exit_signal_date"] == D(df, 5)


def test_profit_exit_off_is_the_original_third_red_rule():
    df = flat_path([100, 100, 100, 110, 109, 108, 107, 106, 105, 105])
    sig = manual_sig(df, buy_idx=[1], sell_idx=[5])
    sig["streak"] = [0.0, 0, 0, 1, 2, 3, 4, 5, 0, 0]; sig["ema"] = [100.0] * 10
    t = engine.simulate("T", df, sig, P(profit_exit=False))[0][0]
    assert t["exit_reason"] == "red_streak" and t["exit_signal_date"] == D(df, 5) and t["exit_raw"] == 107


def test_profit_wait_in_same_close_mode_fills_at_the_closing_price():
    df, (tr, _, _) = dyn([100, 100, 100, 110, 109, 108, 107, 106, 105, 105], [0, 0, 0, 1, 2, 3, 4, 5, 0, 0], fill_mode="same_close")
    t = tr[0]
    assert t["entry_raw"] == 100 and t["exit_reason"] == "red_streak_profit"
    assert t["exit_date"] == D(df, 7) and t["exit_raw"] == 106


def test_open_trade_still_waiting_stays_open_and_last_bar_exit_is_pending():
    df, (tr, pend, _) = dyn([100, 100, 100, 110, 109, 108, 107], [0, 0, 0, 1, 2, 3, 4])      # holds, in profit, never reaches 5
    assert tr[0]["status"] == "open" and pend == []
    df2, (tr2, pend2, _) = dyn([100, 100, 100, 110, 109, 108, 107, 106], [0, 0, 0, 1, 2, 3, 4, 5])
    assert tr2[0]["status"] == "open" and pend2 and pend2[0]["side"] == "SELL"


def test_end_to_end_with_real_indicators_profit_wait():
    """Regular candles, EMA 3. A green cross, then five straight red candles that never take the trade below its entry."""
    rows = [(100, 100.5, 99.5, 100)] * 6 + [(100, 106, 99.5, 105), (105, 112, 104.5, 111)]            # cross up on bar 6
    rows += [(111, 111.2, 108, 109), (109, 109.2, 107, 108), (108, 108.2, 106.5, 107), (107, 107.2, 106, 106.5), (106.5, 106.7, 105.5, 106)]
    rows += [(106, 106.5, 105.5, 106)] * 3
    df = make_df(rows)
    p = P(candle="regular", ema_len=3, warmup=0, require_green=True, profit_exit=True)
    t = engine.backtest_symbol("T", df, p)[0][0]
    assert t["entry_signal_date"] == D(df, 6) and t["entry_raw"] == 105                   # the next bar's open
    assert t["exit_reason"] == "red_streak_profit" and t["exit_signal_date"] == D(df, 12)
    assert t["exit_date"] == D(df, 13) and t["exit_raw"] == 106 and len(t["trigger_dates"]) == 5
    off = engine.backtest_symbol("T", df, {**p, "profit_exit": False})[0][0]
    assert off["exit_reason"] == "red_streak" and off["exit_signal_date"] == D(df, 10) and off["exit_raw"] == 107

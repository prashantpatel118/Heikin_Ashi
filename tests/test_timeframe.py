import pandas as pd
import pytest

from ema_backtester import engine
from ema_backtester.timeframe import resample_bars, DEFAULT_WARMUP
from .helpers import P, manual_sig


def frame(rows, start):
    idx = pd.bdate_range(start=start, periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close", "Volume"], index=idx, dtype=float)


def test_weekly_resample_hand_values_and_labels():
    # Mon 2026-01-05 .. Fri 2026-01-16: two complete weeks
    rows = [(10, 11, 9, 10.5, 100), (10.5, 12, 10, 11, 100), (11, 13, 10.5, 12, 100), (12, 12.5, 11, 11.5, 100), (11.5, 12, 11, 11.8, 100),
            (12, 14, 11.9, 13, 200), (13, 15, 12.5, 14, 200), (14, 14.5, 13, 13.5, 200), (13.5, 14, 12, 12.5, 200), (12.5, 13, 12, 12.9, 200)]
    w = resample_bars(frame(rows, "2026-01-05"), "weekly")
    assert len(w) == 2
    w1, w2 = w.iloc[0], w.iloc[1]
    assert (w1.Open, w1.High, w1.Low, w1.Close, w1.Volume) == (10, 13, 9, 11.8, 500)
    assert (w2.Open, w2.High, w2.Low, w2.Close, w2.Volume) == (12, 15, 11.9, 12.9, 1000)
    assert w.index[0] == pd.Timestamp("2026-01-09") and w["OpenDate"].iloc[0] == pd.Timestamp("2026-01-05")
    assert w.index[1] == pd.Timestamp("2026-01-16") and w["OpenDate"].iloc[1] == pd.Timestamp("2026-01-12")


def test_incomplete_final_week_is_dropped_and_complete_one_kept():
    rows = [(10, 11, 9, 10, 1)] * 8                 # Mon 5th .. Wed 14th: second week still forming
    assert len(resample_bars(frame(rows, "2026-01-05"), "weekly")) == 1
    assert len(resample_bars(frame(rows, "2026-01-05"), "weekly", drop_incomplete=False)) == 2
    rows = [(10, 11, 9, 10, 1)] * 10                # ends on Friday 16th
    assert len(resample_bars(frame(rows, "2026-01-05"), "weekly")) == 2


def test_monthly_resample_and_incomplete_month():
    idx = pd.bdate_range("2026-01-01", "2026-03-10")
    df = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 10.0}, index=idx)
    m = resample_bars(df, "monthly")
    assert [d.strftime("%Y-%m-%d") for d in m.index] == ["2026-01-30", "2026-02-27"]      # March is still forming
    assert m["OpenDate"].iloc[0] == pd.Timestamp("2026-01-01") and m["OpenDate"].iloc[1] == pd.Timestamp("2026-02-02")
    idx2 = pd.bdate_range("2026-01-01", "2026-03-31")
    full = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 10.0}, index=idx2)
    assert resample_bars(full, "monthly").index[-1] == pd.Timestamp("2026-03-31")      # month complete -> kept


def test_daily_is_unchanged_and_bad_timeframe_rejected():
    df = frame([(1, 2, 0.5, 1.5, 1)] * 5, "2026-01-05")
    assert resample_bars(df, "daily") is df
    with pytest.raises(ValueError):
        resample_bars(df, "yearly")


def test_weekly_fill_dates_next_open_is_monday():
    rows = [(100 + i, 102 + i, 99 + i, 100.5 + i, 1) for i in range(30)]      # 6 weeks of data
    w = resample_bars(frame(rows, "2026-01-05"), "weekly")
    assert len(w) == 6
    sig = manual_sig(w, buy_idx=[1], sell_idx=[3])
    t = engine.simulate("T", w, sig, P(timeframe="weekly"))[0][0]
    assert t["entry_signal_date"] == w.index[1].strftime("%Y-%m-%d")                 # Friday of week 2
    assert t["entry_date"] == w["OpenDate"].iloc[2].strftime("%Y-%m-%d")             # Monday of week 3
    assert t["entry_raw"] == w.Open.iloc[2]
    assert t["exit_date"] == w["OpenDate"].iloc[4].strftime("%Y-%m-%d")              # Monday after the red-streak week
    assert t["entry_bar"] == w.index[2].strftime("%Y-%m-%d") and t["exit_bar"] == w.index[4].strftime("%Y-%m-%d")
    assert t["holding_days"] == (w["OpenDate"].iloc[4] - w["OpenDate"].iloc[2]).days == 14
    assert t["bars_held"] == 2


def test_weekly_same_close_uses_bar_label_dates():
    rows = [(100 + i, 102 + i, 99 + i, 100.5 + i, 1) for i in range(30)]
    w = resample_bars(frame(rows, "2026-01-05"), "weekly")
    sig = manual_sig(w, buy_idx=[1], sell_idx=[3])
    t = engine.simulate("T", w, sig, P(fill_mode="same_close"))[0][0]
    assert t["entry_date"] == w.index[1].strftime("%Y-%m-%d") and t["exit_date"] == w.index[3].strftime("%Y-%m-%d")


def test_default_warmups():
    assert DEFAULT_WARMUP == {"daily": 60, "weekly": 40, "monthly": 24}


def test_run_universe_weekly_counts_short_symbols():
    rows = [(100 + (i % 7), 103 + (i % 7), 98 + (i % 7), 100.5 + (i % 5), 1000) for i in range(700)]
    long_df = frame(rows, "2023-01-02")
    short_df = frame(rows[:60], "2023-01-02")
    p = P(timeframe="weekly", warmup=40)
    out = engine.run_universe({"LONG": long_df, "SHORT": short_df}, p)
    assert out["tested"] == ["LONG"] and out["short"][0][0] == "SHORT" and out["need"] == 50


def test_week_with_a_friday_holiday_is_complete_once_the_week_is_over():
    # Mon 21 - Thu 24 Dec 2026 traded, Fri 25 Dec was a holiday: the data ends on Thursday.
    rows = [(10, 11, 9, 10, 1)] * 5 + [(10, 11, 9, 10, 1)] * 4                     # week 1 full, week 2 Mon-Thu
    df = frame(rows, "2026-12-14")
    assert df.index[-1] == pd.Timestamp("2026-12-24")
    assert len(resample_bars(df, "weekly")) == 1                                   # backtests: conservative, still dropped
    assert len(resample_bars(df, "weekly", as_of="2026-12-24")) == 1               # Thursday: the week is not over
    assert len(resample_bars(df, "weekly", as_of="2026-12-25")) == 1               # Friday: not over until it ends
    w = resample_bars(df, "weekly", as_of="2026-12-26")                           # Saturday: over
    assert len(w) == 2 and w.index[-1] == pd.Timestamp("2026-12-24") and w["OpenDate"].iloc[-1] == pd.Timestamp("2026-12-21")


def test_month_is_complete_after_it_ends_even_if_the_last_days_are_missing():
    idx = pd.bdate_range("2026-11-02", "2026-11-26")                               # data stops before month end
    df = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 10.0}, index=idx)
    assert len(resample_bars(df, "monthly")) == 0
    assert len(resample_bars(df, "monthly", as_of="2026-11-30")) == 0              # still the last day of November
    assert len(resample_bars(df, "monthly", as_of="2026-12-01")) == 1

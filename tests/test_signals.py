import numpy as np
import pandas as pd
import pytest

from ema_backtester import signals as S
from .helpers import make_df, random_df, flat_df


def test_ema_hand_values():
    e = S.ema(pd.Series([10.0, 12.0, 14.0]), 3)      # alpha = 0.5
    assert list(e) == [10.0, 11.0, 12.5]


def test_heikin_ashi_hand_values():
    df = make_df([(10, 12, 9, 11), (11, 13, 10, 12)])
    ha = S.heikin_ashi(df)
    assert ha["Close"].iloc[0] == pytest.approx(10.5)       # (10+12+9+11)/4
    assert ha["Open"].iloc[0] == pytest.approx(10.5)        # (10+11)/2
    assert ha["Close"].iloc[1] == pytest.approx(11.5)       # (11+13+10+12)/4
    assert ha["Open"].iloc[1] == pytest.approx(10.5)        # (10.5+10.5)/2
    assert ha["High"].iloc[1] == pytest.approx(13)          # max(high, ha_open, ha_close)
    assert ha["Low"].iloc[1] == pytest.approx(10)


def test_nth_red_fires_once_and_not_on_4th():
    red = pd.Series([False, True, True, True, True, False, True, True, True])
    out = S.nth_red(red, 3)
    assert list(out) == [False, False, False, True, False, False, False, False, True]


def test_nth_red_needs_n_candles_of_history():
    red = pd.Series([True, True, True])      # nothing before the streak -> bar 0 not red is unknown
    out = S.nth_red(red, 3)
    # red[t-N] does not exist; treated as "not red" so the streak counts
    assert list(out) == [False, False, True]


def test_doji_is_not_red():
    df = make_df([(100, 101, 99, 100)] * 5)
    assert not S.red_flags(df, "regular").any()


def test_cross_up_fires_once_and_warmup_blocks():
    rows = [(100, 101, 99, 100)] * 10 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)] + [(106, 108, 105, 107)] * 4
    df = make_df(rows)
    s = S.compute_signals(df, {"ema_len": 20, "warmup": 0, "candle": "regular"})
    assert s["buy"].sum() == 1 and bool(s["buy"].iloc[15])
    s2 = S.compute_signals(df, {"ema_len": 20, "warmup": 16, "candle": "regular"})
    assert s2["buy"].sum() == 0           # the cross happened inside the warm-up


def test_cross_requires_prev_close_at_or_below_ema():
    # close equal to EMA on the previous bar counts as "at or below"
    df = make_df([(100, 100, 100, 100)] * 5 + [(100, 103, 100, 103)])
    s = S.compute_signals(df, {"ema_len": 5, "warmup": 0, "candle": "regular"})
    assert bool(s["buy"].iloc[5])


def test_volume_filter():
    # needs 20 prior bars to average, so use a longer flat stretch first
    rows = [(100, 101, 99, 100)] * 25 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105, 1_000_000)]
    df = make_df(rows)
    base = S.compute_signals(df, {"warmup": 0, "candle": "regular"})
    assert base["buy"].iloc[30]
    on = S.compute_signals(df, {"warmup": 0, "candle": "regular", "use_volume": True, "vol_mult": 1.5})
    assert not on["buy"].iloc[30]                          # volume ratio is 1.0x
    df2 = df.copy(); df2.iloc[30, df2.columns.get_loc("Volume")] = 3_000_000
    on2 = S.compute_signals(df2, {"warmup": 0, "candle": "regular", "use_volume": True, "vol_mult": 1.5})
    assert on2["buy"].iloc[30]
    # with fewer than 20 prior bars the average is undefined, so the filter blocks the signal
    short = make_df([(100, 101, 99, 100)] * 10 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105, 3_000_000)])
    assert not S.compute_signals(short, {"warmup": 0, "candle": "regular", "use_volume": True})["buy"].iloc[15]


def test_trend_filter():
    rows = [(100, 101, 99, 100)] * 10 + [(90, 91, 89, 90)] * 5 + [(95, 106, 94, 105)]
    df = make_df(rows)
    s = S.compute_signals(df, {"warmup": 0, "candle": "regular", "use_trend": True, "trend_len": 5})
    assert not s["buy"].iloc[15] or s["trend"].iloc[15] < df["Close"].iloc[15]


def test_rsi_bounds_and_flat():
    r = S.rsi(random_df()["Close"])
    assert r.dropna().between(0, 100).all()
    assert (S.rsi(flat_df(40)["Close"]).dropna() == 50.0).all()


def test_latest_signals_none_when_short():
    assert S.latest_signals(flat_df(30)) is None


# ---- parity with the logic the live alert used before it shared this signal module
def _legacy(df, candle, ema_len=20, n=3):
    ema = df.Close.ewm(span=ema_len, adjust=False).mean()
    crossed = df.Close.iloc[-1] > ema.iloc[-1] and df.Close.iloc[-2] <= ema.iloc[-2]
    if candle == "regular":
        red = (df.Close < df.Open).tolist()
    else:
        hc = ((df.Open + df.High + df.Low + df.Close) / 4).tolist()
        ho = [(df.Open.iloc[0] + df.Close.iloc[0]) / 2]
        for i in range(1, len(df)):
            ho.append((ho[-1] + hc[i - 1]) / 2)
        red = [hc[i] < ho[i] for i in range(len(df))]
    three = all(red[-n:]) and not red[-n - 1]
    return bool(crossed), bool(three)


@pytest.mark.parametrize("candle", ["HA", "regular"])
def test_parity_with_legacy_live_logic(candle):
    mismatches = 0
    checked = 0
    for seed in range(6):
        df = random_df(320, seed)
        for end in range(70, 320, 3):
            w = df.iloc[:end]
            got = S.latest_signals(w, {"candle": candle, "warmup": 0, "require_green": False})
            want = _legacy(w, candle)
            checked += 1
            if (got["crossed_up"], got["three_red"]) != want:
                mismatches += 1
    assert checked > 400 and mismatches == 0


def test_green_flags_heikin_ashi_hand_values():
    df = make_df([(10, 12, 9, 11), (11, 13, 10, 12), (12, 12.5, 8, 8.5)])
    g = S.green_flags(df, "HA")
    assert list(g) == [False, True, False]     # bar0: HA close 10.5 == HA open 10.5 (doji, not green)


def test_require_green_blocks_a_cross_on_a_red_candle():
    base = [(100, 101, 99, 100)] * 25 + [(90, 91, 89, 90)] * 5
    red_cross = make_df(base + [(112, 113, 104, 105)])        # opens high, closes up through the EMA but below its open
    green_cross = make_df(base + [(95, 106, 94, 105)])
    on = {"warmup": 0, "candle": "regular", "require_green": True}
    off = {"warmup": 0, "candle": "regular", "require_green": False}
    assert not S.compute_signals(red_cross, on)["buy"].iloc[30]
    assert S.compute_signals(red_cross, off)["buy"].iloc[30]
    assert S.compute_signals(green_cross, on)["buy"].iloc[30]
    # the raw cross is still reported so the alert can say "crossed on a red candle, skipped"
    assert S.compute_signals(red_cross, on)["cross_up"].iloc[30]


def test_require_green_is_on_by_default():
    assert S.SIGNAL_DEFAULTS["require_green"] is True


def test_red_streak_counts_hand_values():
    red = pd.Series([False, True, True, True, False, True, True, False, False, True])
    assert list(S.red_streak(red)) == [0, 1, 2, 3, 0, 1, 2, 0, 0, 1]


def test_streak_column_in_signals_matches_nth_red():
    df = random_df(300, 5)
    s = S.compute_signals(df, {"warmup": 0})
    assert set(s.index[s["streak"] == 3]) == set(s.index[s["sell"]])          # the original sell fires exactly when the streak is 3

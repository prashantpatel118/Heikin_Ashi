"""Daily bars -> weekly / monthly bars. Pure pandas.

Bar labelling (so every signal and fill is unambiguous):
  * The bar's INDEX is its last trading day (the day it closes). Signals belong to that label.
  * A column `OpenDate` holds the first trading day of the bar. A fill at the NEXT bar's open
    happens on that bar's OpenDate (e.g. Monday for weekly bars).
  * Weeks end on Friday. Months are calendar months.
  * The final bar is dropped while still forming: a weekly bar needs data up to its Friday,
    a monthly bar up to the last business day of the month. For a live run pass `as_of` (today's
    date): the bar is then also complete once as_of is past the end of its period, so a week whose
    Friday is a market holiday (last trading day Thursday) counts as complete from Saturday.
    Without `as_of` (backtests) such a final bar is conservatively dropped.
"""
import pandas as pd

TIMEFRAMES = ("daily", "weekly", "monthly")
DEFAULT_WARMUP = {"daily": 60, "weekly": 40, "monthly": 24}


def _period_complete(last_date, period, tf, as_of=None):
    calendar_end = period.end_time.normalize()
    if as_of is not None and pd.Timestamp(as_of).normalize() > calendar_end:
        return True                                   # the period is over, whatever the market calendar did
    end = calendar_end if tf == "weekly" else pd.offsets.BMonthEnd().rollback(calendar_end)
    return last_date.normalize() >= end


def resample_bars(df, tf, drop_incomplete=True, as_of=None):
    if tf == "daily" or len(df) == 0:
        return df
    if tf not in TIMEFRAMES:
        raise ValueError(f"unknown timeframe {tf!r}")
    key = df.index.to_period("W-FRI" if tf == "weekly" else "M")
    g = df.groupby(key, sort=True)
    out = pd.DataFrame({
        "Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
        "Close": g["Close"].last(), "Volume": g["Volume"].sum(),
    })
    days = pd.Series(df.index, index=df.index)
    last_days = days.groupby(key).last()
    first_days = days.groupby(key).first()
    if drop_incomplete and not _period_complete(df.index[-1], out.index[-1], tf, as_of):
        out, last_days, first_days = out.iloc[:-1], last_days.iloc[:-1], first_days.iloc[:-1]
    out.index = pd.DatetimeIndex(last_days.values)
    out["OpenDate"] = pd.DatetimeIndex(first_days.values)
    return out
